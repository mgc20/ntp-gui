"""Umzug der eigenen NTS-Zertifizierungsstelle auf ein neues Gerät (1.22).

Läuft als root im Supervisor (docker/entrypoint.sh). Gegenstück im Dashboard: umzug.py, Abschnitt „Schnittstelle zur
NTS-Stelle“. Das Dashboard bekommt die Stelle nur als versiegelten Kasten (umzugbox.NTS_MAGIC).

  aus    altes Gerät: Stelle versiegeln -> RUN_DIR/nts-umzug.json. Der Code dazu geht nur auf stdout. Der Supervisor
         lenkt stdout am Mitschnitt vorbei direkt ins Container-Log, denn den Mitschnitt liest das Dashboard.
  ein    neues Gerät: Code und Kasten über RUN_DIR/nts-umzug.sock annehmen, prüfen und als Stelle einsetzen.
         Exit-Code 0 = übernommen, 4 = nichts geändert. Ohne eigene Stelle oder Volume endet es sofort, ohne zu warten.

Eine Stelle wird nur angenommen, wenn sie genau wie eine selbst erzeugte auf einen einzigen Namen begrenzt ist. Sonst
könnte ein übernommenes Dashboard eine Stelle ohne Grenzen einsetzen, der dann alle Geräte vertrauen.

Code und Schlüssel stehen nie in Argumenten, Umgebung, Zwischendatei, Ereignis oder Fehlertext.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import pwd
import socket
import struct
import sys
import time
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ntsca  # noqa: E402
import umzugbox  # noqa: E402

FILE, SOCKET = "nts-umzug.json", "nts-umzug.sock"   # wie in umzug.py
WAIT_SECONDS = 10.0          # so lange darf die Übergabe dauern: Der Supervisor wartet darauf
CONNECT_SECONDS = 3.0        # so lange auf die Verbindung: Das Dashboard fragt gleich nach der Anforderung an
LINE_MAX = 64 * 1024
KEY_IDS = (b"\x55\x1d\x0e", b"\x55\x1d\x23")   # subjectKeyIdentifier, authorityKeyIdentifier: je Stelle verschieden


def _app_user() -> str:
    return os.environ.get("APP_USER") or "ntpgui"


# --- Prüfung der Stelle --------------------------------------------------------------

def _items(data: bytes) -> list[tuple[int, bytes, bytes]]:
    """DER in Elemente zerlegen: (Kennung, Inhalt, ganzes Element). Wirft Failed, wenn die Längen nicht aufgehen."""
    out, pos = [], 0
    while pos < len(data):
        head = data[pos:pos + 2]
        if len(head) < 2:
            raise ntsca.Failed("Zertifikat nicht lesbar")
        size, start = head[1], pos + 2
        if size & 0x80:
            count = size & 0x7F
            size, start = int.from_bytes(data[start:start + count], "big"), start + count
            if not 1 <= count <= 3:
                raise ntsca.Failed("Zertifikat nicht lesbar")
        if start + size > len(data):
            raise ntsca.Failed("Zertifikat nicht lesbar")
        out.append((head[0], data[start:start + size], data[pos:start + size]))
        pos = start + size
    return out


def _extensions(cert: bytes) -> list[bytes]:
    """Alle Erweiterungen als DER, ohne die Schlüsselkennungen."""
    try:
        parts = _items(_items(_items(ntsca.der(cert))[0][1])[0][1])
        rows = [row for tag, body, _raw in parts if tag == 0xA3 for row in _items(_items(body)[0][1])]
        return sorted(raw for _tag, body, raw in rows if _items(body)[0][1] not in KEY_IDS)
    except (IndexError, ValueError):
        raise ntsca.Failed("Zertifikat nicht lesbar") from None


def limited_to(cert: bytes, name: str) -> bool:
    """Hat das Zertifikat genau die Rechte und Grenzen einer selbst erzeugten Stelle für diesen Namen? Verglichen
    wird mit einem frisch ausgestellten Muster, Byte für Byte: Jede weitere oder fehlende Erweiterung fällt auf."""
    now = time.time()
    return _extensions(cert) == _extensions(ntsca._issue("Muster", ntsca.new_key(), name, now, now + ntsca.DAY))


def _valid_name(name: Any) -> bool:
    return isinstance(name, str) and bool(ntsca._ip(name) or ntsca._NAME_RE.fullmatch(name))


def _checked(pem: bytes, names: list[Any], now: float) -> tuple[bytes, bytes, dict, str]:
    """(Zertifikat, Schlüssel, Felder, Name) einer brauchbaren Stelle, sonst Failed."""
    pair = ntsca._pair(pem)
    if pair is None:
        raise ntsca.Failed("Schlüssel und Zertifikat der Stelle passen nicht zusammen")
    if pair[2]["not_after"] <= now:
        raise ntsca.Failed("die Stelle ist abgelaufen")
    for name in dict.fromkeys(name for name in names if _valid_name(name)):
        if limited_to(pair[0], name):
            return (*pair, name)
    raise ntsca.Failed("die Stelle ist nicht auf genau einen Namen begrenzt")


# --- Altes Gerät ---------------------------------------------------------------------

def _new_number() -> str:
    """Vier Zeichen, damit Datei und Code zusammenfinden. Immer eine andere als zuletzt: Daran erkennt das Dashboard
    den neuen Kasten."""
    old = None
    with contextlib.suppress(OSError, ValueError, AttributeError):
        with open(os.path.join(ntsca.run_dir(), FILE), encoding="utf-8") as handle:
            old = json.loads(handle.read(2 * umzugbox.MAX_NTS)).get("number")
    while (number := os.urandom(2).hex().upper()) == old:
        pass
    return number


def pack(now: float | None = None) -> None:
    now = time.time() if now is None else now
    cfg = ntsca._own_config()
    if cfg is None:
        raise ntsca.Failed("hier gibt es keine eigene Stelle")
    try:
        fd = ntsca.open_dir()
    except FileNotFoundError:
        raise ntsca.Failed("hier gibt es keine eigene Stelle") from None
    try:
        pem = ntsca.read_file(fd, ntsca.CA_FILE)
        leaf = ntsca._pair(ntsca.read_file(fd, ntsca.SERVER_FILE))
    finally:
        os.close(fd)
    # Nach einem Namenswechsel gilt die Stelle noch für den Namen im Server-Zertifikat.
    names = [cfg.get("nts_server_name"), *((leaf[2].get("alt_names") or []) if leaf else [])]
    cert, key, info, name = _checked(pem or b"", names, now)
    code, number = umzugbox.new_secret(), _new_number()
    data = json.dumps({"v": 1, "name": name, "ca": (key + cert).decode("ascii")}).encode("ascii")
    box = umzugbox.seal_small(code, umzugbox.NTS_MAGIC, data)
    # Zuerst der Code: Käme er nicht im Container-Log an, gäbe es einen Kasten, den niemand öffnen kann.
    print(f"[nts] Umzugscode {number}: {umzugbox.grouped(code)}", flush=True)
    row = {"number": number, "name": name, "not_after": info["not_after"], "box": base64.b64encode(box).decode("ascii")}
    ntsca._publish(FILE, json.dumps(row).encode(), 0o640, _app_user())
    ntsca._event("info", "NTS-Zertifizierungsstelle für den Umzug eingepackt")


# --- Neues Gerät ---------------------------------------------------------------------

def _allowed_uids() -> set[int]:
    """root und das Dashboard."""
    uids = {ntsca.OWNER}
    with contextlib.suppress(KeyError):
        uids.add(pwd.getpwnam(_app_user()).pw_uid)
    return uids


def _listen(path: str) -> socket.socket:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        old = os.umask(0o177)
        try:
            listener.bind(path)
        finally:
            os.umask(old)
        if os.geteuid() == 0:
            with contextlib.suppress(KeyError):
                os.chown(path, 0, pwd.getpwnam(_app_user()).pw_gid)
        os.chmod(path, 0o660)
        listener.listen(1)
        return listener
    except BaseException:
        listener.close()
        raise


def _accept(listener: socket.socket, until: float) -> socket.socket:
    """Eine Verbindung vom Dashboard. Andere Benutzer werden abgewiesen und verbrauchen den Versuch nicht."""
    while (left := until - time.monotonic()) > 0:
        listener.settimeout(left)
        try:
            conn, _peer = listener.accept()
        except TimeoutError:
            break
        _pid, uid, _gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid in _allowed_uids():
            return conn
        conn.close()
        ntsca.log("WARNUNG: Übergabe der Stelle von einem anderen Benutzer abgewiesen.")
    raise ntsca.Failed("keine Verbindung vom Dashboard")


def _read_line(conn: socket.socket, until: float) -> bytes:
    data = b""
    while not data.endswith(b"\n"):
        left = until - time.monotonic()
        if left <= 0:
            raise ntsca.Failed("Übergabe dauerte zu lange")
        conn.settimeout(left)
        try:
            chunk = conn.recv(LINE_MAX + 1 - len(data))
        except TimeoutError:
            raise ntsca.Failed("Übergabe dauerte zu lange") from None
        data += chunk
        if not chunk or len(data) > LINE_MAX:
            raise ntsca.Failed("Übergabe unvollständig oder zu groß")
    return data


def _opened(line: bytes) -> tuple[bytes, Any]:
    """(PEM der Stelle, Name) aus der Zeile des Dashboards."""
    try:
        row = json.loads(line)
        code, box = row["code"], base64.b64decode(row["box"], validate=True)
    except (ValueError, KeyError, TypeError):
        raise ntsca.Failed("Übergabe nicht lesbar") from None
    try:
        inner = json.loads(umzugbox.open_small(code, umzugbox.NTS_MAGIC, box))
        return inner["ca"].encode("ascii"), inner["name"]
    except umzugbox.BoxError as exc:
        raise ntsca.Failed("openssl fehlt oder antwortet nicht" if exc.code == "tool"
                           else "Code und Kasten passen nicht zusammen") from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ntsca.Failed("Inhalt des Kastens nicht lesbar") from None


def _possible() -> None:
    if ntsca._own_config() is None:
        raise ntsca.Failed("hier gilt keine eigene Stelle")
    if not ntsca.settings.volume_mounted(os.path.dirname(ntsca.settings.nts_ca_dir().rstrip("/"))):
        raise ntsca.Failed("ohne Volume ginge die Stelle beim nächsten Update verloren")


def _take_over(line: bytes, now: float) -> None:
    _possible()
    pem, name = _opened(line)
    cert, key, _info, _name = _checked(pem, [name], now)
    # Ohne server.pem: Das stellt ntsca.ensure aus, sobald die Uhr stimmt. Die alten Cookie-Schlüssel fallen weg.
    ntsca._swap_in(lambda: {ntsca.CA_FILE: key + cert, ntsca.DROP_FILE: b""})


def _after(now: float) -> None:
    """Zustand und öffentliche Datei der neuen Stelle. Ab hier ist sie übernommen, ein Fehler ändert das nicht mehr."""
    ntsca._event("warn", "NTS-Zertifizierungsstelle übernommen")
    try:
        run = ntsca.Run(now=now)
        run.issued = [row for row in run.issued if row.get("replace")]   # die Bremse galt der vorigen Stelle
        run.reload()
        run.save("creating")
    except Exception as exc:  # noqa: BLE001
        ntsca.log(f"WARNUNG: Zustand der übernommenen Stelle nicht gemerkt ({type(exc).__name__}).")


def receive(now: float | None = None) -> None:
    now = time.time() if now is None else now
    _possible()
    path = os.path.join(ntsca.run_dir(), SOCKET)
    until = time.monotonic() + WAIT_SECONDS
    listener = _listen(path)
    try:
        conn = _accept(listener, min(until, time.monotonic() + CONNECT_SECONDS))
    finally:
        listener.close()
        with contextlib.suppress(OSError):
            os.unlink(path)
    with conn:
        ok = False
        try:
            _take_over(_read_line(conn, until), now)
            ok = True
            _after(now)
        finally:
            with contextlib.suppress(OSError):
                conn.settimeout(2)
                conn.sendall(json.dumps({"ok": ok}).encode() + b"\n")


def main(argv: list[str]) -> int:
    if argv not in (["aus"], ["ein"]):
        print("Aufruf: ntsumzug.py aus | ein", file=sys.stderr)
        return 2
    try:
        pack() if argv == ["aus"] else receive()
        return 0
    except Exception as exc:  # noqa: BLE001 – der alte Stand bleibt, der Supervisor läuft weiter
        # Wie ntsca._guarded: Ein Ausnahmetext von anderswo könnte Inhalt enthalten.
        reason = exc if isinstance(exc, (ntsca.Failed, ntsca.Untrusted, umzugbox.BoxError)) else type(exc).__name__
        ntsca.log(f"FEHLER: Stelle nicht {'eingepackt' if argv == ['aus'] else 'übernommen'} ({reason}).")
        return 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
