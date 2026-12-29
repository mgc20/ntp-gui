"""Umzugsdatei: das verschlüsselte Format. Nur Verpackung – was hineingehört, entscheidet umzug.py.

    Kopf 48 B = Kennung, mit Nullen auf 32 B | 16 B Zufall
    Strom     = openssl enc -aes-256-ctr (beginnt mit „Salted__“ und 8 B Zufall)
    MAC 32 B  = HMAC-SHA256 über Kopf und Strom

Inhalt einer Umzugsdatei: „>IIQ“ Längen | umzug.json | NTS-Kasten (oder leer) | sicherung.tar.gz. Der NTS-Kasten ist
selbst so verpackt, mit eigener Kennung und eigenem Code.

Regeln:
* Beim Öffnen läuft openssl erst, wenn Kennung, Länge und MAC der ganzen Datei stimmen.
* Beim Schreiben folgt der MAC nur, wenn die Quelle vollständig war. Sonst wäre eine halbe Datei gültig.
* Passwort, Code und Schlüssel stehen nie in Prozessliste, Umgebung, Datei oder Fehlertext.
* Nur die Standardbibliothek und keine Module der App: auch der root-Teil im Container nutzt diese Datei.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import io
import os
import secrets
import struct
import subprocess
import threading
from collections.abc import Iterable, Iterator
from typing import Any, BinaryIO

MOVE_PREFIX = b"NTPGUI-UMZUG"
MOVE_MAGIC = MOVE_PREFIX + b"\x01"
NTS_MAGIC = b"NTPGUI-NTS\x01"

MAGIC_LEN = 32
SALT_LEN = 16
HEAD = MAGIC_LEN + SALT_LEN
STREAM_HEAD = 16           # „Salted__“ und 8 B Zufall von openssl
MAC = 32
LENGTHS = struct.Struct(">IIQ")
CHUNK = 256 * 1024

MAX_META = 4 * 1024 * 1024
MAX_NTS = 64 * 1024

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # 32 Zeichen ohne I, O, 0 und 1
SECRET_LEN = 20                                   # 100 Bit

SCRYPT = {"n": 1 << 15, "r": 8, "p": 1, "maxmem": 40 << 20, "dklen": 32}
_KDF_LOCK = threading.Lock()   # eine Ableitung braucht 32 MiB: nie zwei zugleich

OPENSSL = "openssl"
_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C", "OPENSSL_CONF": "/dev/null"}

# Fälle für die Oberfläche: foreign (keine Umzugsdatei), backup (normale Sicherung), newer (neueres Format),
# secret (Form des Passworts), wrong (Passwort oder Inhalt passt nicht), size, tool (openssl), source (Quelle).
TEXTS = {
    "foreign": "Das ist keine Umzugsdatei von ntp-gui.",
    "backup": "Das ist eine Sicherung, keine Umzugsdatei.",
    "newer": "Die Datei kommt aus einer neueren Version. Aktualisiere zuerst dieses Gerät.",
    "secret": "Das Passwort hat 20 Zeichen, nur Buchstaben und Ziffern.",
    "wrong": "Das Passwort passt nicht, oder die Datei ist beschädigt. Nichts wurde geändert.",
    "size": "Die Datei ist zu groß.",
    "tool": "Verschlüsseln ging nicht. Das Protokoll nennt den Grund.",
    "source": "Die Datei ließ sich nicht fertig schreiben.",
}


class BoxError(ValueError):
    """Verständlicher Grund. code: siehe TEXTS."""

    def __init__(self, code: str, text: str | None = None) -> None:
        super().__init__(text or TEXTS[code])
        self.code = code


# ---------------------------------------------------------------------------
# Passwort und Schlüssel
# ---------------------------------------------------------------------------

def new_secret() -> str:
    """Passwort oder Code: 20 Zeichen, 100 Bit Zufall."""
    return "".join(secrets.choice(ALPHABET) for _ in range(SECRET_LEN))


def grouped(secret: str) -> str:
    """Zum Abschreiben: Fünfergruppen mit Strich."""
    return "-".join(secret[i:i + 5] for i in range(0, len(secret), 5))


def clean_secret(value: Any) -> str:
    """Eingabe ohne Leerzeichen und Striche, groß. Wirft BoxError("secret"), nie mit dem Wert im Text."""
    text = value if isinstance(value, str) and len(value) <= 200 else ""
    text = "".join(ch for ch in text if ch not in "-‐‑‒–—" and not ch.isspace()).upper()
    if len(text) != SECRET_LEN or any(ch not in ALPHABET for ch in text):
        raise BoxError("secret")
    return text


def _head(magic: bytes) -> bytes:
    return magic.ljust(MAGIC_LEN, b"\0") + secrets.token_bytes(SALT_LEN)


def _keys(secret: str, head: bytes) -> tuple[bytes, bytes]:
    """(Schlüssel für openssl, Schlüssel für den MAC)."""
    with _KDF_LOCK:
        base = hashlib.scrypt(secret.encode("ascii"), salt=head[MAGIC_LEN:HEAD], **SCRYPT)
    magic = head[:MAGIC_LEN]
    return (hmac.new(base, b"enc" + magic, "sha256").digest(), hmac.new(base, b"mac" + magic, "sha256").digest())


def _openssl(decrypt: bool, key: bytes) -> subprocess.Popen:
    """openssl starten. Der Schlüssel geht nur durch eine Pipe, nie in Argumente oder Umgebung."""
    read_end, write_end = os.pipe()
    try:
        os.write(write_end, key.hex().encode("ascii") + b"\n")   # passt in den Puffer der Pipe
        os.close(write_end)
        write_end = -1
        return subprocess.Popen(
            [OPENSSL, "enc", *(["-d"] if decrypt else []), "-aes-256-ctr", "-pbkdf2", "-iter", "1", "-md", "sha256",
             "-pass", f"fd:{read_end}"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=(read_end,), env=_ENV)
    except OSError:
        raise BoxError("tool") from None
    finally:
        os.close(read_end)
        if write_end >= 0:
            os.close(write_end)


class _Pump:
    """openssl mit einem Thread, der die Quelle hineinschreibt. close() beendet beides in jedem Fall."""

    def __init__(self, decrypt: bool, key: bytes, chunks: Iterable[bytes]) -> None:
        self.error: BaseException | None = None
        self.proc = _openssl(decrypt, key)
        self.thread = threading.Thread(target=self._feed, args=(chunks,), daemon=True, name="umzug-strom")
        try:
            self.thread.start()
        except BaseException:    # kein Thread mehr frei: close() ruft dann niemand auf
            self.proc.kill()
            self.proc.wait()
            self.proc.stdin.close()
            self.proc.stdout.close()
            raise

    def _feed(self, chunks: Iterable[bytes]) -> None:
        try:
            for chunk in chunks:
                self.proc.stdin.write(chunk)
        except BaseException as exc:  # noqa: BLE001 – geht an finish(), dort bricht der Vorgang ab
            self.error = exc
        with contextlib.suppress(OSError):
            self.proc.stdin.close()

    def finish(self) -> None:
        """Nach dem Ende der Ausgabe: War die Quelle vollständig und openssl zufrieden? Sonst BoxError."""
        self.thread.join()
        code = self.proc.wait()
        if self.error is not None:
            raise BoxError("source") from self.error
        if code:
            raise BoxError("tool")

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.thread.join(timeout=10)
        self.proc.stdout.close()


# ---------------------------------------------------------------------------
# Schreiben
# ---------------------------------------------------------------------------

def sealed_size(content: int) -> int:
    return HEAD + STREAM_HEAD + content + MAC


def seal(secret: str, magic: bytes, chunks: Iterable[bytes]) -> Iterator[bytes]:
    """Verpackt den Strom. Scheitert die Quelle, endet der Generator mit BoxError und ohne MAC."""
    secret = clean_secret(secret)
    head = _head(magic)
    enc, mac_key = _keys(secret, head)
    mac = hmac.new(mac_key, head, "sha256")
    pump = _Pump(False, enc, chunks)
    try:
        yield head
        while chunk := pump.proc.stdout.read(CHUNK):
            mac.update(chunk)
            yield chunk
        pump.finish()
    finally:
        pump.close()
    yield mac.digest()


def _file_chunks(stream: BinaryIO, length: int) -> Iterator[bytes]:
    left = length
    while left:
        chunk = stream.read(min(CHUNK, left))
        if not chunk:
            raise EOFError("Quelle zu kurz")
        left -= len(chunk)
        yield chunk


def seal_move(password: str, meta: bytes, nts: bytes, backup: BinaryIO, backup_len: int) -> tuple[int, Iterator[bytes]]:
    """(Länge der Datei, Teile zum Senden)."""
    if not 0 < len(meta) <= MAX_META or len(nts) > MAX_NTS or backup_len <= 0:
        raise BoxError("size")
    clean_secret(password)

    def content() -> Iterator[bytes]:
        yield LENGTHS.pack(len(meta), len(nts), backup_len)
        yield meta
        if nts:
            yield nts
        yield from _file_chunks(backup, backup_len)

    return sealed_size(LENGTHS.size + len(meta) + len(nts) + backup_len), seal(password, MOVE_MAGIC, content())


# ---------------------------------------------------------------------------
# Öffnen
# ---------------------------------------------------------------------------

def check_head(head: bytes, magic: bytes = MOVE_MAGIC) -> None:
    """Kennung am Anfang der Datei. Wirft BoxError mit dem Grund (Sicherung, fremde Datei, neueres Format)."""
    if len(head) >= MAGIC_LEN and head[:MAGIC_LEN] == magic.ljust(MAGIC_LEN, b"\0"):
        return
    if head[:2] == b"\x1f\x8b":
        raise BoxError("backup")
    prefix = magic[:-1]
    if head.startswith(prefix) and len(head) > len(prefix) and head[len(prefix)] > magic[-1]:
        raise BoxError("newer")
    raise BoxError("foreign")


def _verify(secret: str, magic: bytes, stream: BinaryIO, size: int) -> bytes:
    """Prüft Kennung, Länge und MAC des Ganzen. Gibt den Schlüssel für openssl zurück."""
    secret = clean_secret(secret)
    head = stream.read(HEAD)
    check_head(head, magic)
    if size <= sealed_size(0):
        raise BoxError("wrong")
    enc, mac_key = _keys(secret, head)
    mac = hmac.new(mac_key, head, "sha256")
    try:
        for chunk in _file_chunks(stream, size - HEAD - MAC):
            mac.update(chunk)
    except EOFError:
        raise BoxError("wrong") from None
    if not hmac.compare_digest(mac.digest(), stream.read(MAC + 1)):
        raise BoxError("wrong")
    return enc


class _Exact(io.RawIOBase):
    """Lesestrom über den Rest des Inhalts, höchstens left Bytes."""

    def __init__(self, stream: BinaryIO, left: int) -> None:
        self._stream, self.left = stream, left

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        chunk = self._stream.read(min(len(buffer), self.left))
        buffer[:len(chunk)] = chunk
        self.left -= len(chunk)
        return len(chunk)


class Opened:
    """Geprüfte, offene Umzugsdatei: meta, nts und backup (Strom mit backup_len Bytes)."""

    def __init__(self, pump: _Pump, content: int) -> None:
        out = pump.proc.stdout
        lengths = out.read(LENGTHS.size)
        if len(lengths) != LENGTHS.size:
            raise BoxError("wrong")
        meta_len, nts_len, self.backup_len = LENGTHS.unpack(lengths)
        if not 0 < meta_len <= MAX_META or nts_len > MAX_NTS or self.backup_len <= 0 \
                or LENGTHS.size + meta_len + nts_len + self.backup_len != content:
            raise BoxError("wrong")
        self.meta, self.nts = out.read(meta_len), out.read(nts_len)
        if len(self.meta) != meta_len or len(self.nts) != nts_len:
            raise BoxError("wrong")
        self.backup = io.BufferedReader(_Exact(out, self.backup_len), CHUNK)


@contextlib.contextmanager
def open_move(password: str, path: str) -> Iterator[Opened]:
    """Öffnet eine Umzugsdatei. Vor dem ersten Byte ist die ganze Datei geprüft."""
    with open(path, "rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        enc = _verify(password, MOVE_MAGIC, stream, size)
        stream.seek(HEAD)
        pump = _Pump(True, enc, _file_chunks(stream, size - HEAD - MAC))
        try:
            yield Opened(pump, size - sealed_size(0))
        finally:
            pump.close()


# ---------------------------------------------------------------------------
# Kleiner Kasten im Speicher (NTS-Stelle)
# ---------------------------------------------------------------------------

def seal_small(code: str, magic: bytes, data: bytes) -> bytes:
    box = b"".join(seal(code, magic, [data]))
    if len(box) > MAX_NTS:
        raise BoxError("size")
    return box


def check_small(code: str, magic: bytes, box: bytes) -> None:
    """Passt der Code zum Kasten? Prüft nur den MAC und entschlüsselt nichts. Wirft BoxError."""
    if len(box) > MAX_NTS:
        raise BoxError("size")
    _verify(code, magic, io.BytesIO(box), len(box))


def open_small(code: str, magic: bytes, box: bytes) -> bytes:
    if len(box) > MAX_NTS:
        raise BoxError("size")
    enc = _verify(code, magic, io.BytesIO(box), len(box))
    pump = _Pump(True, enc, [box[HEAD:-MAC]])
    try:
        data = pump.proc.stdout.read(MAX_NTS + 1)
        pump.finish()
    finally:
        pump.close()
    return data
