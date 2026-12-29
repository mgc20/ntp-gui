"""Eigene Zertifizierungsstelle für den NTS-Server (1.21).

Läuft als root im Supervisor (docker/entrypoint.sh); das Dashboard sieht nie einen Schlüssel.

  ensure    stellt den Sollzustand her: Stelle und Server-Zertifikat erzeugen oder erneuern. Startet nichts neu.
  replace   neue Stelle samt Server-Zertifikat. Exit-Code 0 = ersetzt, 4 = nichts geändert.
  scan      sucht vorhandene Zertifikate unter settings.NTS_CERT_ROOTS -> RUN_DIR/nts-found.json

/var/lib/chrony gehört dem Benutzer _chrony. Er kann den Ordner nts-ca umbenennen oder durch einen eigenen
ersetzen, aber nicht hineinsehen. Darum gilt nur ein Ordner, der root gehört, genau 0700 hat und in dem die
Dateien root gehören, 0600 und genau einen Namen haben – geprüft am geöffneten Deskriptor. Stimmt etwas
nicht, wird nichts gelesen, nichts übernommen und nichts „repariert“ (ca_untrusted).

Schlüssel gehen nur über stdin und stdout an openssl, nie als Argument, Zwischendatei, Log oder Fehlertext.
Das Zertifikat gilt für genau einen Namen (nts_server_name), und die Stelle darf nur diesen beglaubigen.

Nur Standardbibliothek und das Programm openssl.
"""

from __future__ import annotations

import base64
import contextlib
import grp
import hashlib
import ipaddress
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import settings  # noqa: E402

DAY = 86400
CA_DAYS = 3650
LEAF_DAYS = 180
BACKDATE_DAYS = 2            # Clients, deren Uhr etwas nachgeht, sollen das Zertifikat trotzdem annehmen
RENEW_DAYS = 60              # so viele Tage vor Ablauf wird erneuert …
RENEW_SPREAD_DAYS = 5        # … dazu 0–5 Tage, fest je Stelle: Mehrere Server starten so nicht gleichzeitig neu
LIMIT_COUNT, LIMIT_SECONDS = 2, DAY   # höchstens so viele Ausstellungen je Name
REPLACE_SECONDS = 60
NO_SOURCE_SECONDS = 3600     # so lange ohne Uhrzeit heißt: chrony hat keine Quelle
MAX_OFFSET = 1.0
FILE_MAX = 64 * 1024
OWNER = 0                    # nur root (Tests ohne root setzen die eigene Nummer)

CA_FILE, SERVER_FILE, DROP_FILE = "ca.pem", "server.pem", "drop-ntskeys"
KNOWN_FILES = (CA_FILE, SERVER_FILE, DROP_FILE)
NO_DNS_NAME = "ntp-gui.invalid"   # Platzhalter bei reiner IP: Ohne DNS-Regel lehnt GnuTLS das Zertifikat ab

ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "HOME": "/nonexistent", "OPENSSL_CONF": "/dev/null"}
_NAME_RE = re.compile(r"^[A-Za-z0-9_]([A-Za-z0-9_.-]{0,251}[A-Za-z0-9_])?$")
_CERT_RE = re.compile(rb"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]*?-----END CERTIFICATE-----")
_KEY_RE = re.compile(rb"-----BEGIN (?:EC )?PRIVATE KEY-----[A-Za-z0-9+/=\s]*?-----END (?:EC )?PRIVATE KEY-----")
_OPEN_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class Untrusted(Exception):
    """Ordner oder Datei gehört nicht nur root."""


class Failed(Exception):
    """openssl oder die Prüfung danach ist gescheitert. Der Text enthält nie einen Schlüssel."""


class Unavailable(Failed):
    """openssl lief nicht oder nicht zu Ende. Das sagt nichts über Zertifikat, Schlüssel oder Namen."""


def run_dir() -> str:
    return os.environ.get("NTPGUI_RUN_DIR", "/run/ntp-gui")


def log(message: str) -> None:
    print(f"[nts] {message}", file=sys.stderr, flush=True)


def boottime() -> float:
    """Läuft auch im Ruhezustand weiter und springt nicht mit der Systemzeit."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


# --- openssl ----------------------------------------------------------------------

def openssl(args: list[str], data: bytes = b"", timeout: float = 20.0) -> bytes:
    """openssl mit fester Umgebung. Eingabe (auch Schlüssel) nur über stdin."""
    try:
        proc = subprocess.run(["openssl", *args], input=data, capture_output=True, env=ENV, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unavailable(f"openssl {args[0]}: {type(exc).__name__}") from None
    if proc.returncode < 0:   # durch ein Signal beendet, etwa bei Speichermangel
        raise Unavailable(f"openssl {args[0]}: Signal {-proc.returncode}")
    if proc.returncode:
        lines = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Failed(f"openssl {args[0]}: {lines[-1][:160] if lines else proc.returncode}")
    return proc.stdout


_CONFIG = """[ca]
default_ca=d
[d]
dir={dir}
database={dir}/index.txt
new_certs_dir={dir}
default_md=sha256
policy=p
rand_serial=yes
unique_subject=no
x509_extensions={ext}
[p]
commonName=supplied
[req]
distinguished_name=dn
prompt=no
string_mask=utf8only
[dn]
CN={cn}
[ca_ext]
basicConstraints=critical,CA:TRUE,pathlen:0
keyUsage=critical,keyCertSign
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
nameConstraints=critical,{names}
[leaf_ext]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid
subjectAltName={san}
"""


def _ip(name: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return settings._ip(name)   # ohne Scope-ID: hinter „%“ nähme Python auch Zeilenumbrüche an
    except ValueError:
        return None


def _constraints(name: str) -> str:
    """Nur dieser Name, keine Unternamen. „excluded;DNS:.“ ohne Namen lehnt GnuTLS ab."""
    ip = _ip(name)
    if ip is not None:
        mask = "255.255.255.255" if ip.version == 4 else ":".join(["ffff"] * 8)
        return f"permitted;IP:{ip}/{mask},permitted;DNS:{NO_DNS_NAME}"
    return (f"permitted;DNS:{name},excluded;DNS:.{name},excluded;IP:0.0.0.0/0.0.0.0,"
            "excluded;IP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0")


def _san(name: str) -> str:
    ip = _ip(name)
    return f"DNS:{name}" if ip is None else f"IP:{ip},DNS:{NO_DNS_NAME}"


def new_key() -> bytes:
    return openssl(["genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256"])


def _stamp(when: float) -> str:
    return time.strftime("%Y%m%d%H%M%SZ", time.gmtime(when))


def _workdir() -> tempfile.TemporaryDirectory:
    os.makedirs(run_dir(), exist_ok=True)
    return tempfile.TemporaryDirectory(prefix="nts-", dir=run_dir())   # enthält nur Öffentliches


def _issue(cn: str, key: bytes, name: str, start: float, end: float, ca: tuple[bytes, bytes] | None = None) -> bytes:
    """Zertifikat für key. ca = (Zertifikat, Schlüssel) der Stelle; None = die Stelle selbst.
    „openssl ca“ statt „x509 -req“: Nur so ist der Beginn auch mit OpenSSL 3.0 frei wählbar."""
    if _ip(name) is None and not _NAME_RE.fullmatch(name):
        raise Failed("Name nicht zulässig")
    with _workdir() as work:
        config, csr = os.path.join(work, "openssl.cnf"), os.path.join(work, "request.pem")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write(_CONFIG.format(dir=work, ext="ca_ext" if ca is None else "leaf_ext", cn=cn,
                                        names=_constraints(name), san=_san(name)))
        with open(os.path.join(work, "index.txt"), "w", encoding="utf-8"):
            pass
        request = openssl(["req", "-new", "-config", config, "-key", "/dev/stdin", "-sha256"], key)
        with open(csr, "wb") as handle:
            handle.write(request)
        args = ["ca", "-batch", "-config", config, "-notext", "-in", csr, "-startdate", _stamp(start),
                "-enddate", _stamp(end), "-keyfile", "/dev/stdin"]
        if ca is None:
            return openssl([*args, "-selfsign"], key)
        issuer = os.path.join(work, "ca.pem")
        with open(issuer, "wb") as handle:
            handle.write(ca[0])
        return openssl([*args, "-cert", issuer], ca[1])


def verify(ca_cert: bytes, cert: bytes, name: str, check_time: bool = True) -> bool:
    """Nimmt openssl das Zertifikat mit dieser Stelle für den Namen an? Entscheidet auch, ob ein Name zur
    Stelle passt. Adressen brauchen -verify_ip, -verify_hostname lehnt sie ab."""
    with _workdir() as work:
        ca_path, leaf = os.path.join(work, "ca.pem"), os.path.join(work, "leaf.pem")
        for path, data in ((ca_path, ca_cert), (leaf, cert)):
            with open(path, "wb") as handle:
                handle.write(data)
        ip = _ip(name)
        try:
            openssl(["verify", "-x509_strict", "-purpose", "sslserver", *([] if check_time else ["-no_check_time"]),
                     "-CAfile", ca_path, *(["-verify_hostname", name] if ip is None else ["-verify_ip", str(ip)]), leaf])
        except Unavailable:
            raise
        except Failed:
            return False
    return True


def split_pem(data: bytes) -> tuple[bytes, bytes] | None:
    """(erstes Zertifikat, Schlüssel) aus der Sammeldatei oder None."""
    cert, key = _CERT_RE.search(data), _KEY_RE.search(data)
    return (cert.group(0) + b"\n", key.group(0) + b"\n") if cert and key else None


def cert_info(cert: bytes) -> dict[str, Any]:
    """Felder wie chrony.parse_openssl_cert, dazu „fingerprint“ (SHA-256, nur für die Datei des Geräts)."""
    import chrony
    text = openssl(["x509", "-noout", "-enddate", "-startdate", "-subject", "-issuer", "-ext", "subjectAltName"], cert)
    info = chrony.parse_openssl_cert(text.decode("utf-8", "replace"))
    digest = hashlib.sha256(der(cert)).hexdigest().upper()
    info["fingerprint"] = ":".join(digest[i:i + 2] for i in range(0, 64, 2))
    return info


def der(cert: bytes) -> bytes:
    block = _CERT_RE.search(cert)
    if not block:
        raise Failed("kein Zertifikat")
    return base64.b64decode(b"".join(block.group(0).splitlines()[1:-1]))


def _pair(data: bytes | None) -> tuple[bytes, bytes, dict[str, Any]] | None:
    """Sammeldatei zerlegen und prüfen: (Zertifikat, Schlüssel, Felder); None = kaputt."""
    import confgen
    parts = split_pem(data or b"")
    if parts is None:
        return None
    fits = confgen.nts_pair_matches(*parts)
    if fits is None:
        raise Unavailable("openssl fehlt oder antwortet nicht")
    if not fits:
        return None
    try:
        info = cert_info(parts[0])
    except Unavailable:
        raise
    except (Failed, ValueError):
        return None
    if info.get("not_after") is None or info.get("not_before") is None:
        return None
    return parts[0], parts[1], info


# --- Ordner ------------------------------------------------------------------------

def open_dir(path: str | None = None, dir_fd: int | None = None) -> int:
    """Ordner der Stelle geprüft öffnen. FileNotFoundError, wenn es ihn nicht gibt; sonst Untrusted."""
    try:
        fd = os.open(path or settings.nts_ca_dir(), _OPEN_DIR, dir_fd=dir_fd)
    except FileNotFoundError:
        raise
    except OSError:
        raise Untrusted("kein Ordner oder ein Link") from None
    st = os.fstat(fd)
    if st.st_uid != OWNER or stat.S_IMODE(st.st_mode) != 0o700:
        os.close(fd)
        raise Untrusted("Besitzer oder Rechte des Ordners stimmen nicht")
    return fd


def read_file(dir_fd: int, name: str) -> bytes | None:
    """Datei im geprüften Ordner lesen. None, wenn es sie nicht gibt; Untrusted bei Link, Hardlink, Pipe,
    fremdem Besitzer oder anderen Rechten."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    except OSError:
        raise Untrusted("Datei nicht zu öffnen") from None
    with os.fdopen(fd, "rb") as handle:
        st = os.fstat(handle.fileno())
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != OWNER or st.st_nlink != 1
                or stat.S_IMODE(st.st_mode) != 0o600 or st.st_size > FILE_MAX):
            raise Untrusted("Besitzer, Rechte oder Art der Datei stimmen nicht")
        return handle.read(FILE_MAX)


def server_pem() -> bytes | None:
    """server.pem für confgen – der einzige Weg, sie zu lesen. None = nicht da oder nicht vertrauenswürdig."""
    try:
        fd = open_dir()
    except (FileNotFoundError, Untrusted):
        return None
    try:
        return read_file(fd, SERVER_FILE)
    except Untrusted:
        return None
    finally:
        os.close(fd)


def _write_file(dir_fd: int, name: str, data: bytes) -> None:
    """Daneben schreiben und in einem Schritt austauschen: Es gibt nie ein unpassendes oder halbes Paar."""
    tmp = f".{name}.{secrets.token_hex(4)}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dir_fd)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        os.fsync(dir_fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp, dir_fd=dir_fd)
        raise


def _open_parent() -> tuple[int, str]:
    parent, base = os.path.split(settings.nts_ca_dir().rstrip("/"))
    return os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC), base


def _remove_dir(parent_fd: int, name: str) -> bool:
    """Alten Ordner entfernen, aber nur einen von root und darin nur die eigenen Dateien. False = liegt noch."""
    try:
        fd = os.open(name, _OPEN_DIR, dir_fd=parent_fd)
    except OSError:
        return False
    try:
        if os.fstat(fd).st_uid != OWNER:
            return False
        for entry in os.listdir(fd):
            if entry in KNOWN_FILES or re.fullmatch(r"\.(?:ca\.pem|server\.pem|drop-ntskeys)\.[0-9a-f]{8}", entry):
                os.unlink(entry, dir_fd=fd)
        os.rmdir(name, dir_fd=parent_fd)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def _clean_leftovers(parent_fd: int, base: str) -> bool:
    """Reste eines abgebrochenen Wechsels wegräumen. True, wenn es eigene (von root) gab."""
    found = False
    pattern = re.compile(re.escape(base) + r"\.(?:neu|alt)-[0-9a-f]{8}")
    for name in os.listdir(parent_fd):
        if not pattern.fullmatch(name):
            continue
        try:
            st = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != OWNER:
            continue   # nicht von uns: bleibt liegen
        found = True
        if not _remove_dir(parent_fd, name):
            log(f"WARNUNG: {name} ließ sich nicht ganz entfernen – bitte von Hand prüfen.")
    return found


def _same(a: os.stat_result, b: os.stat_result) -> bool:
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _install(name: str, now: float, drop_keys: bool) -> None:
    """Neue Stelle samt Server-Zertifikat ausstellen und einsetzen."""
    def build() -> dict[str, bytes]:
        key = new_key()
        cert = _issue(f"ntp-gui Zertifikatsstelle {secrets.token_hex(4)}", key, name,
                      now - BACKDATE_DAYS * DAY, now + CA_DAYS * DAY)
        return {CA_FILE: key + cert, SERVER_FILE: _new_server((cert, key), name, now),
                **({DROP_FILE: b""} if drop_keys else {})}
    _swap_in(build)


def _swap_in(build: Callable[[], dict[str, bytes]]) -> None:
    """Dateien aus build() in einen neuen Ordner schreiben, prüfen und an die Stelle des alten setzen (auch für
    ntsumzug.py). Nie in einen vorgefundenen Ordner schreiben. Scheitert etwas vorher, bleibt der alte Stand."""
    parent_fd, base = _open_parent()
    fresh, old = f"{base}.neu-{secrets.token_hex(4)}", f"{base}.alt-{secrets.token_hex(4)}"
    try:
        os.mkdir(fresh, 0o700, dir_fd=parent_fd)
        fd = os.open(fresh, _OPEN_DIR, dir_fd=parent_fd)
        moved = False
        try:
            if os.fstat(fd).st_uid == OWNER and not os.listdir(fd):
                os.fchmod(fd, 0o700)   # setgid am übergeordneten Ordner vererbt sich beim Anlegen
            st = os.fstat(fd)
            if st.st_uid != OWNER or stat.S_IMODE(st.st_mode) != 0o700 or os.listdir(fd):
                raise Untrusted("neuer Ordner wurde ausgetauscht")
            files = build()
            for entry, data in files.items():
                _write_file(fd, entry, data)
            for entry in files:
                if entry != DROP_FILE and _pair(read_file(fd, entry)) is None:
                    raise Failed("Prüfung nach dem Schreiben")
            with contextlib.suppress(FileNotFoundError):
                os.rename(base, old, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
                moved = True
            os.rename(fresh, base, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            os.fsync(parent_fd)
            check = open_dir(base, dir_fd=parent_fd)
            try:
                if not _same(os.fstat(check), os.fstat(fd)):
                    raise Untrusted("neuer Ordner wurde ausgetauscht")
            finally:
                os.close(check)
        except BaseException:
            if not _exists(parent_fd, base) and moved:
                with contextlib.suppress(OSError):
                    os.rename(old, base, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            _remove_dir(parent_fd, fresh)
            raise
        finally:
            os.close(fd)
        if moved and not _remove_dir(parent_fd, old):
            log(f"WARNUNG: Der alte Ordner {old} gehört nicht root oder enthält Fremdes. Er bleibt liegen.")
    finally:
        os.close(parent_fd)


def _exists(parent_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        return True
    except OSError:
        return False


def _new_server(ca: tuple[bytes, bytes], name: str, now: float) -> bytes:
    """Neues Server-Zertifikat mit neuem Schlüssel, geprüft. NameChanged, wenn die Stelle den Namen nicht deckt."""
    import confgen
    ca_end = cert_info(ca[0])["not_after"]
    key = new_key()
    cert = _issue("ntp-gui NTS", key, name, now - BACKDATE_DAYS * DAY, min(now + LEAF_DAYS * DAY, ca_end), ca)
    if not verify(ca[0], cert, name, check_time=False):
        raise NameChanged()
    if confgen.nts_pair_matches(cert, key) is not True:
        raise Failed("Schlüssel und Zertifikat passen nicht zusammen")
    return key + cert


class NameChanged(Failed):
    pass


# --- Zustand -------------------------------------------------------------------------

def _publish(name: str, data: bytes, mode: int, group: str | None = None) -> None:
    """Öffentliche Datei in RUN_DIR austauschen (gehört root)."""
    path = os.path.join(run_dir(), name)
    os.makedirs(run_dir(), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=run_dir(), prefix=".nts-")
    try:
        with os.fdopen(fd, "wb") as handle:
            if group is not None and os.geteuid() == 0:
                with contextlib.suppress(KeyError):
                    os.fchown(handle.fileno(), 0, grp.getgrnam(group).gr_gid)
            os.fchmod(handle.fileno(), mode)
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def load_state() -> dict[str, Any]:
    try:
        with open(os.path.join(run_dir(), "nts-own.json"), encoding="utf-8") as handle:
            data = json.loads(handle.read(FILE_MAX))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _event(level: str, title: str) -> None:
    """Wie emit_event im Supervisor: eine Zeile in events.jsonl. Feste Texte, ohne Namen und Pfade."""
    row = {"t": int(time.time()), "kind": "cert", "level": level, "title": title, "data": {"result": "issued"}}
    with contextlib.suppress(OSError):
        with open(os.path.join(run_dir(), "events.jsonl"), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _issued(state: dict[str, Any], boot: float) -> list[dict[str, Any]]:
    """Ausstellungen der letzten 24 h. Werte in der Zukunft stammen von vor einem Neustart des Geräts."""
    rows = state.get("issued") if isinstance(state.get("issued"), list) else []
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("t"), (int, float))
            and 0 <= boot - r["t"] < LIMIT_SECONDS]


def clock_ok(now: float) -> bool:
    """Nur mit gestellter Uhr ausstellen: synchron, nicht nur die eigene Uhr („local“), unter 1 s Abweichung,
    und nicht vor dem Stand dieses Programms."""
    import chrony
    try:
        tracking = chrony.parse_tracking(chrony.run("-n", "-c", "tracking"))
        built = os.stat(os.path.abspath(__file__)).st_mtime
    except (chrony.ChronyError, OSError):
        return False
    offset = tracking.get("system_time_offset")
    return bool(tracking.get("synchronised") and isinstance(offset, float) and abs(offset) < MAX_OFFSET
                and now >= built)


def renew_days(ca_fingerprint: str) -> float:
    return RENEW_DAYS + int(ca_fingerprint.replace(":", "")[:8], 16) / 0xFFFFFFFF * RENEW_SPREAD_DAYS


class Run:
    """Ein Durchgang. now, boot und clock sind eingespeist, damit Tests eine gefälschte Uhr nutzen können."""

    def __init__(self, now: float | None = None, boot: float | None = None,
                 clock: Callable[[float], bool] | None = None) -> None:
        self.now = time.time() if now is None else now
        self.boot = boottime() if boot is None else boot
        self.clock = clock or clock_ok
        self.old = load_state()
        self.issued = _issued(self.old, self.boot)
        self.facts: dict[str, Any] = {}
        self.renewed = self.old.get("renewed")

    def save(self, state: str, reason: str | None = None) -> str:
        waiting = None
        if state == "waiting_clock":
            since = self.old.get("waiting_since")
            waiting = since if (self.old.get("state") == state and isinstance(since, (int, float))
                                and 0 <= since <= self.boot) else self.boot
            reason = "no_source" if self.boot - waiting > NO_SOURCE_SECONDS else None
        row = {"v": 1, "state": state, "reason": reason, "checked": int(self.now), "renewed": self.renewed,
               "name": None, "not_after": None, "renew_at": None, "ca_not_after": None, "ca_fingerprint": None,
               **self.facts, "issued": self.issued, "waiting_since": waiting}
        _publish("nts-own.json", json.dumps(row).encode(), 0o644)
        return state

    def note(self, ca: dict[str, Any] | None, leaf: dict[str, Any] | None) -> None:
        if ca:
            self.facts.update(ca_not_after=ca["not_after"], ca_fingerprint=ca["fingerprint"])
        if ca and leaf:
            names = [n for n in leaf.get("alt_names") or [] if n != NO_DNS_NAME]
            name = names[0] if names else None
            ip = _ip(name or "")
            self.facts.update(name=str(ip) if ip else name, not_after=leaf["not_after"],
                              renew_at=int(leaf["not_after"] - renew_days(ca["fingerprint"]) * DAY))

    def publish_ca(self, cert: bytes) -> None:
        path = os.path.join(run_dir(), "ntp-gui-ca.crt")
        with contextlib.suppress(OSError):
            with open(path, "rb") as handle:
                if handle.read(FILE_MAX) == cert:
                    return
        _publish("ntp-gui-ca.crt", cert, 0o644)

    def read(self, fd: int) -> tuple[tuple[bytes, bytes, dict] | None, tuple[bytes, bytes, dict] | None, bool]:
        """(Stelle, Server-Zertifikat, liegt ca.pem?) aus dem geprüften Ordner."""
        data = read_file(fd, CA_FILE)
        ca = _pair(data)
        leaf = _pair(read_file(fd, SERVER_FILE)) if ca else None
        self.note(ca and ca[2], leaf and leaf[2])
        if ca:
            self.publish_ca(ca[0])
        return ca, leaf, data is not None

    def count(self, name: str, replaced: bool = False) -> None:
        self.issued.append({"name": name, "t": int(self.boot), **({"replace": True} if replaced else {})})
        self.renewed = int(self.now)

    def reload(self) -> None:
        fd = open_dir()
        try:
            self.read(fd)
        finally:
            os.close(fd)

    # -- ensure --
    def ensure(self, cfg: dict[str, Any]) -> str:
        parent_fd, base = _open_parent()
        try:
            leftovers = _clean_leftovers(parent_fd, base)
        finally:
            os.close(parent_fd)
        try:
            fd = open_dir()
        except FileNotFoundError:
            return self._missing(cfg, leftovers)
        except Untrusted:
            return self.save("error", "ca_untrusted")
        try:
            return self._existing(cfg, fd)
        except Untrusted:
            return self.save("error", "ca_untrusted")
        finally:
            os.close(fd)

    def _idle(self, cfg: dict[str, Any]) -> str | None:
        if not cfg.get("nts_server_enable"):
            return "off"
        return None if cfg.get("nts_server_name") else "name_missing"

    def _missing(self, cfg: dict[str, Any], leftovers: bool) -> str:
        idle = self._idle(cfg)
        if leftovers or os.path.exists(os.path.join(run_dir(), "ntp-gui-ca.crt")):
            return self.save(*((idle,) if idle else ("error", "ca_missing")))
        if idle:
            return self.save(idle)
        if not settings.volume_mounted(os.path.dirname(settings.nts_ca_dir().rstrip("/"))):
            return self.save("error", "no_volume")
        if not self.clock(self.now):
            return self.save("waiting_clock")
        self.save("creating")
        name = cfg["nts_server_name"]
        _install(name, self.now, drop_keys=False)
        self.count(name)
        self.reload()
        _event("info", "NTS-Zertifikat erzeugt")
        return self.save("ok")

    def _existing(self, cfg: dict[str, Any], fd: int) -> str:
        ca, leaf, present = self.read(fd)
        idle = self._idle(cfg)
        if idle:
            return self.save(idle)
        if not present:
            return self.save("error", "ca_missing")
        if ca is None or ca[2]["not_after"] <= self.now:
            return self.save("error", "ca_broken")
        name = cfg["nts_server_name"]
        if leaf and verify(ca[0], leaf[0], name, check_time=False):
            info = leaf[2]
            # Reicht das Zertifikat schon bis zum Ende der Stelle, brächte ein neues nichts.
            due = self.now >= self.facts["renew_at"] and info["not_after"] < ca[2]["not_after"] - DAY
            if not due and info["not_before"] <= self.now:
                return self.save("ok")
        if self.now < ca[2]["not_before"] or not self.clock(self.now):
            return self.save("waiting_clock")
        try:
            fresh = _new_server((ca[0], ca[1]), name, self.now)
        except NameChanged:
            return self.save("name_changed")
        if sum(1 for r in self.issued if r.get("name") == name and not r.get("replace")) >= LIMIT_COUNT:
            return self.save("error", "too_often")
        first = leaf is None
        _write_file(fd, SERVER_FILE, fresh)
        self.count(name)
        self.read(fd)
        if first:
            _event("info", "NTS-Zertifikat erzeugt")
        log("Zertifikat ausgestellt.")
        return self.save("ok")

    # -- replace --
    def replace(self, cfg: dict[str, Any]) -> bool:
        idle = self._idle(cfg)
        if idle:
            self.save(idle)
            return False
        self._facts_only()
        if any(r.get("replace") and self.boot - r["t"] < REPLACE_SECONDS for r in self.issued):
            log("Neu ausstellen erst wieder nach einer Minute.")
            return False
        if not settings.volume_mounted(os.path.dirname(settings.nts_ca_dir().rstrip("/"))):
            self.save("error", "no_volume")
            return False
        if not self.clock(self.now):
            self.save("error", "clock_unsynced")
            return False
        name = cfg["nts_server_name"]
        _install(name, self.now, drop_keys=True)
        self.count(name, replaced=True)
        self.reload()
        _event("warn", "Neue Zertifizierungsstelle – Geräte brauchen die neue Datei")
        self.save("ok")
        return True

    def _facts_only(self) -> None:
        """Angaben zum bisherigen Stand, falls gleich nichts geändert wird."""
        with contextlib.suppress(OSError, Untrusted):
            self.reload()


def _guarded(run: Run, action: Callable[[], Any]) -> Any:
    try:
        return action()
    except Exception as exc:  # noqa: BLE001 – der alte Stand bleibt, der Supervisor läuft weiter
        # Nur Art und kurzer Grund: Ein Ausnahmetext von anderswo könnte Dateiinhalt enthalten.
        log(f"FEHLER: Zertifikat nicht ausgestellt ({exc if isinstance(exc, (Failed, Untrusted)) else type(exc).__name__}).")
        with contextlib.suppress(OSError):
            run.save("error", "ca_untrusted" if isinstance(exc, Untrusted) else "failed")
        return None


def _own_config() -> dict[str, Any] | None:
    """Einstellungen, wenn die eigene Stelle gilt. Mit eigener chrony.conf verwaltet ntp-gui nichts."""
    cfg = settings.values()
    if not cfg.get("nts_own_ca"):
        return None
    import confgen
    if os.path.isfile(confgen.CUSTOM_CHRONY) or settings.nts_cert_source(cfg)["source"] != "own":
        return None
    return cfg


def ensure(**clock: Any) -> str | None:
    cfg = _own_config()
    if cfg is None:
        # Ausgeschaltet: Bliebe „ok“ stehen, hieße es beim Wiedereinschalten kurz „läuft nicht mehr“ (stale).
        old = load_state()
        if old.get("state") not in (None, "off"):
            with contextlib.suppress(OSError):
                _publish("nts-own.json", json.dumps({**old, "state": "off", "reason": None}).encode(), 0o644)
        return None
    run = Run(**clock)
    return _guarded(run, lambda: run.ensure(cfg)) or "error"


def replace(**clock: Any) -> bool:
    cfg = _own_config()
    if cfg is None:
        return False
    run = Run(**clock)
    return bool(_guarded(run, lambda: run.replace(cfg)))


# --- Suche -----------------------------------------------------------------------------

SCAN_DEPTH, SCAN_ENTRIES, SCAN_CERTS, SCAN_SECONDS, SCAN_KEYS = 6, 5000, 200, 10.0, 20
SCAN_FILE_MAX = 1024 * 1024
_CERT_SUFFIXES = (".pem", ".crt", ".cer")
_SUFFIXES = (*_CERT_SUFFIXES, ".key")
_PRIVATE_RE = re.compile(rb"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")


class _Unusable(Exception):
    """Datei nicht zu gebrauchen; args[0] ist der Grundcode."""


def read_candidate(path: str) -> bytes:
    """Datei zuerst öffnen, dann prüfen: Ziel, Art und Größe gelten für genau das geöffnete Objekt, auch wenn
    der Link inzwischen woanders hinzeigt. O_PATH öffnet zunächst nichts, was darauf reagiert (Geräte, Pipes)."""
    try:
        handle = os.open(path, os.O_PATH | os.O_CLOEXEC)
    except FileNotFoundError:
        raise _Unusable("dangling") from None
    except OSError as exc:
        raise _Unusable("dangling" if os.path.islink(path) and not isinstance(exc, PermissionError)
                        else "unreadable") from None
    try:
        link = f"/proc/self/fd/{handle}"
        if not settings.cert_path_allowed(os.readlink(link)):
            raise _Unusable("outside")
        st = os.fstat(handle)
        if not stat.S_ISREG(st.st_mode) or st.st_size > SCAN_FILE_MAX:
            raise _Unusable("unreadable")
        fd = os.open(link, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC)   # dasselbe Objekt
        with os.fdopen(fd, "rb") as source:
            return source.read(SCAN_FILE_MAX)
    except OSError:
        raise _Unusable("unreadable") from None
    finally:
        os.close(handle)


class Scan:
    def __init__(self, name: str, now: float) -> None:
        self.name, self.now = name, now
        self.deadline = time.monotonic() + SCAN_SECONDS
        self.entries = 0
        self.truncated = self.traefik = False
        self.folders: dict[str, list[str]] = {}
        self.cache: dict[str, bytes | str] = {}
        self.pubkeys: dict[str, bytes | str] = {}

    def late(self) -> bool:
        if time.monotonic() >= self.deadline:
            self.truncated = True
            return True
        return False

    def walk(self, folder: str, depth: int = 0) -> None:
        """Dateinamen sammeln. Ordner-Links werden nie betreten, Schleifen gibt es so nicht."""
        try:
            with os.scandir(folder) as rows:
                for row in rows:
                    self.entries += 1
                    if self.entries > SCAN_ENTRIES or self.late():
                        self.truncated = True
                        return
                    if row.name == "acme.json":
                        self.traefik = True   # enthält alle Schlüssel samt Konto: nur der Name zählt
                    elif row.is_dir(follow_symlinks=False):
                        if depth >= SCAN_DEPTH:
                            self.truncated = True
                        else:
                            self.walk(row.path, depth + 1)
                    elif row.name.lower().endswith(_SUFFIXES):
                        self.folders.setdefault(folder, []).append(row.name)
        except OSError:
            return

    def read(self, path: str) -> bytes | str:
        """Inhalt oder Grundcode; jede Datei nur einmal."""
        if path not in self.cache:
            try:
                self.cache[path] = read_candidate(path)
            except _Unusable as exc:
                self.cache[path] = exc.args[0]
        return self.cache[path]

    def ssl(self, args: list[str], data: bytes) -> bytes | None:
        try:
            return openssl(args, data, timeout=max(0.1, min(5.0, self.deadline - time.monotonic()))).strip() or None
        except Failed:
            return None

    def key_state(self, path: str, cert_pub: bytes | None) -> str:
        """Passt dieser Schlüssel? "ok" oder ein Grundcode. Der Schlüssel verlässt den Prozess nur über stdin."""
        data = self.read(path)
        if isinstance(data, str):
            return data
        if not _PRIVATE_RE.search(data):
            return "no_key"
        if path not in self.pubkeys:
            pub = self.ssl(["pkey", "-pubout", "-passin", "pass:"], data)
            encrypted = b"ENCRYPTED" in data
            self.pubkeys[path] = pub if pub else ("key_encrypted" if encrypted else "unreadable")
        pub = self.pubkeys[path]
        if isinstance(pub, str):
            return pub
        return "ok" if cert_pub and pub == cert_pub else "key_mismatch"

    def find_key(self, folder: str, file: str, cert_pub: bytes | None) -> tuple[str, str]:
        """(Pfad, Zustand) des besten Schlüssels: gleiche Datei, privkey.pem, gleicher Stamm, dann der Ordner."""
        names = self.folders[folder]
        stem = os.path.splitext(file)[0]
        first = [n for n in (file, "privkey.pem", f"{stem}.key") if n in names]
        rest = [n for n in sorted(names) if n not in first and (n.lower().endswith(".key") or "key" in n.lower())]
        best = ("", "no_key")
        for n in first + rest[:SCAN_KEYS]:
            if self.late():
                break
            path = os.path.join(folder, n)
            state = self.key_state(path, cert_pub)
            if state == "ok":
                return path, state
            if state != "no_key" and best[1] in ("no_key", "key_mismatch") and state != best[1]:
                best = (path, state)
        return best

    def item(self, folder: str, file: str) -> dict[str, Any] | None:
        import chrony
        path = os.path.join(folder, file)
        row: dict[str, Any] = {"cert": path, "key": "", "names": [], "issuer": None, "not_after": None,
                               "reason": "ok", "usable": False, "_id": path, "_match": False,
                               "_link": os.path.islink(path), "_blocks": 0}
        data = self.read(path)
        if isinstance(data, str):
            # Was nach einem Schlüssel aussieht, ist kein fehlendes Zertifikat.
            return None if "key" in file.lower() else {**row, "reason": data}
        blocks = _CERT_RE.findall(data)
        if not blocks:
            return None
        text = self.ssl(["x509", "-noout", "-enddate", "-startdate", "-subject", "-issuer", "-ext",
                         "subjectAltName,basicConstraints"], blocks[0])
        if text is None:
            return {**row, "reason": "unreadable"}
        text = text.decode("utf-8", "replace")
        info = {**chrony.parse_openssl_cert(text), "pem_blocks": len(blocks)}
        names = info.get("alt_names") or [n for n in [info.get("common_name")] if n]
        key, state = self.find_key(folder, file, self.ssl(["x509", "-noout", "-pubkey"], blocks[0]))
        if "CA:TRUE" in text and state != "ok":
            return None   # nur das Zertifikat einer Stelle (chain.pem), keines für einen Server
        match = chrony.cert_covers_name(self.name, names) if self.name else True
        ends = info.get("not_after")
        if ends is not None and ends <= self.now:
            reason = "expired"
        elif state != "ok":
            reason = state
        elif chrony.chain_missing(info):
            reason = "chain_missing"
        else:
            reason = "ok" if match else "name_mismatch"
        usable = reason in ("ok", "chain_missing", "name_mismatch")
        if not settings.cert_path_allowed(path) or (key and not settings.cert_path_allowed(key)):
            reason, usable = "outside", False   # etwa Leerzeichen im Pfad: anzeigen, nicht wählbar
        return {**row, "key": key, "names": [str(n)[:253] for n in names[:50]], "issuer": info.get("issuer"),
                "not_after": ends, "reason": reason, "usable": usable, "_match": match, "_blocks": len(blocks),
                "_id": hashlib.sha256(der(blocks[0])).hexdigest()}

    def run(self) -> dict[str, Any]:
        for root in settings.NTS_CERT_ROOTS:
            self.walk(root.rstrip("/"))
        found: dict[str, dict[str, Any]] = {}
        count = 0
        for folder in sorted(self.folders):
            names = self.folders[folder]
            for file in sorted(names):
                if not file.lower().endswith(_CERT_SUFFIXES):
                    continue
                if file in ("cert.pem", "chain.pem") and "fullchain.pem" in names:
                    continue
                if self.late():
                    break
                if count >= SCAN_CERTS:
                    self.truncated = True
                    break
                row = self.item(folder, file)
                if row is None:
                    continue
                count += 1
                # Dasselbe Zertifikat mehrfach: Der Link (live/…) erneuert sich, sein Ziel (archive/…3.pem) nicht.
                rank = (row["usable"], row["_link"], row["_blocks"])
                other = found.get(row["_id"])
                if other is None or rank > (other["usable"], other["_link"], other["_blocks"]):
                    found[row["_id"]] = row
        items = sorted(found.values(), key=lambda r: (not (r["usable"] and r["_match"]), not r["usable"],
                                                      -(r["not_after"] or 0), r["cert"]))
        return {"scanned": int(self.now), "truncated": self.truncated, "traefik": self.traefik,
                "items": [{"id": i, **{k: v for k, v in row.items() if not k.startswith("_")}}
                          for i, row in enumerate(items)]}


def scan(now: float | None = None) -> dict[str, Any]:
    result = Scan(settings.values().get("nts_server_name") or "", time.time() if now is None else now).run()
    _publish("nts-found.json", json.dumps(result, ensure_ascii=False).encode(), 0o640,
             os.environ.get("APP_USER") or "ntpgui")
    return result


def main(argv: list[str]) -> int:
    if argv == ["ensure"]:
        ensure()
        return 0
    if argv == ["replace"]:
        return 0 if replace() else 4
    if argv == ["scan"]:
        try:
            scan()
        except Exception as exc:  # noqa: BLE001
            log(f"FEHLER: Suche abgebrochen ({type(exc).__name__}).")
            return 1
        return 0
    print("Aufruf: ntsca.py ensure | replace | scan", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
