"""Umzug auf ein neues Gerät: eine verschlüsselte Datei mit allem, auch Passwörtern und Schlüsseln.

Die Datei besteht aus der normalen Sicherung (backup.py, unverändert ohne Geheimnisse) und umzug.json mit dem, was dort
absichtlich fehlt. Das Format und die Verschlüsselung stehen in umzugbox.py.

Regeln:
* Nur hier und nur verschlüsselt verlassen Geheimnisse das Gerät. Die normale Sicherung bleibt, wie sie ist.
* Die GPS-Position ist nie dabei, auch nicht verschlüsselt: feste Feldlisten statt ganzer Zeilen, Namen gehen durch
  backup.scrub_text, und ein Funktionsfeld (Adresse, Thema), das wie eine Koordinate aussieht, lässt den Eintrag weg.
* Jede Tabelle der Datenbank steht in TABLES auf ja oder nein.
* Beim Einspielen geht jeder Eintrag durch die Prüfung seines Moduls. Übernommen wird alles oder nichts
  (backup.Extra), ein Fehler lässt auch Zugang und Geheimnisse, wie sie waren.
* Passwort und Code stehen nie in Adresse, Log, Ereignis oder Fehlertext.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import ssl
import tempfile
import threading
import time
from typing import Any, BinaryIO, Callable

import backup
import clientdev
import netguard
import settings
import store
import umzugbox

FORMAT = 1
MEDIA_TYPE = "application/octet-stream"
TTL = 15 * 60.0
FOLDER = ".umzug"                       # unter DATA_DIR, privat (0700): der verschlüsselte Upload
MARKER = "umzug.json"                   # unter DATA_DIR: Karte „Umzug fertig“
CA_NAME = "mqtt-ca-umzug.pem"
MAX_FILE = umzugbox.sealed_size(umzugbox.LENGTHS.size + umzugbox.MAX_META + umzugbox.MAX_NTS + backup.MAX_UPLOAD)

# Was aus der Datenbank mitkommt: „backup“ = in der inneren Sicherung mit ihren Filtern, „umzug“ = feste Felder in
# umzug.json, „nein“ = bleibt am alten Gerät. Eine neue Tabelle muss hier stehen, sonst schlägt der Test fehl.
TABLES = {
    **dict.fromkeys(backup.ALLOWLIST, "backup"),
    **dict.fromkeys(("notify_channels", "api_keys", "federation_peers", "own_devices", "own_devices_meta",
                     "ping_checks"), "umzug"),
    **dict.fromkeys(("own_device_samples", "gnss_state", "gps_bound", "antenna_tests", "holdover_state",
                     "holdover_points", "holdover_runs", "autopilot_state", "autopilot_steps", "source_names",
                     "update_check", "select_holds", "client_removed", "clients3_meta", "events_meta", "notify_meta",
                     "schema_migrations"), "nein"),
}
# Tabellen, die umzug.py selbst ersetzt (die Kanäle setzt backup.restore_database ein).
REPLACED = ("api_keys", "federation_peers", "own_devices", "own_devices_meta", "ping_checks")

_CHANNEL = ("id", "name", "type", "enabled", "url", "topic", "secret", "min_level", "kinds", "debounce_min",
            "rate_per_hour", "resolved", "created", "updated")
_API_KEY = ("id", "name", "scope", "hash", "created", "open_mode")
_PEER = ("id", "name", "url", "key", "created", "updated", "tolerance_ms", "slot", "ntp_address", "nts_check", "nts_name")
_DEVICE = ("id", "slot", "name", "address", "kind", "interval_s", "tolerance_ms", "expect_follow", "created", "updated",
           "device", "mute")
_PING = ("id", "slot", "name", "token_hash", "interval_s", "grace_s", "created", "updated")

# Einträge je Liste: (Schlüssel in umzug.json, Tabelle, Felder, Einzahl, Mehrzahl)
_LISTS = (
    ("channels", "notify_channels", _CHANNEL, "Kanal", "Kanäle"),
    ("api_keys", "api_keys", _API_KEY, "API-Schlüssel", "API-Schlüssel"),
    ("peers", "federation_peers", _PEER, "Eintrag unter „Meine Server“", "Einträge unter „Meine Server“"),
    ("own_devices", "own_devices", _DEVICE, "eigenes Gerät", "eigene Geräte"),
    ("pings", "ping_checks", _PING, "Lebenszeichen", "Lebenszeichen"),
)

_ID_RE = re.compile(r"[a-f0-9]{10}")
_KEY_ID_RE = re.compile(r"[A-Za-z0-9_-]{8}")
_SHA_RE = re.compile(r"sha256\$[0-9a-f]{64}")
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")
_HOST_RE = re.compile(r"[A-Za-z0-9.:\[\]_-]{1,260}")
_VERSION_RE = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){1,3}(?:[-+][0-9A-Za-z.]{1,20})?")
_CERT_RE = re.compile(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----")


class MoveError(ValueError):
    """Verständlicher Grund. code für die Oberfläche: foreign, backup, newer, secret, wrong, size, space, busy, expired,
    incomplete, code (NTS-Code falsch), code_missing, nts, apply, invalid."""

    def __init__(self, code: str, text: str, **values: str) -> None:
        """values: Angaben zum Text, damit die Oberfläche ihn übersetzen kann."""
        super().__init__(text)
        self.code, self.values = code, values


class Busy(MoveError):
    def __init__(self) -> None:
        super().__init__("busy", "Es läuft schon ein Umzug. Warte, bis er fertig ist.")


def _expired() -> MoveError:
    return MoveError("expired", "Abgelaufen. Wähl die Datei noch einmal.")


def _invalid() -> MoveError:
    return MoveError("invalid", "Die Datei ist unvollständig. Nichts wurde geändert. Lade auf dem alten Gerät eine neue herunter.")


def _box_error(exc: umzugbox.BoxError) -> MoveError:
    return MoveError(exc.code, str(exc))


def _log(what: str, exc: BaseException) -> None:
    print(f"[umzug] {what}: {type(exc).__name__}", flush=True)   # nie der Text: er könnte Eingaben enthalten


# ---------------------------------------------------------------------------
# Position: nie dabei
# ---------------------------------------------------------------------------

_looks_like_place = backup.looks_like_place
NO_PLACE = "[Position entfernt]"


def _safe_name(text: Any, limit: int) -> str:
    """Name ohne Ort. Was backup nicht herausschneiden kann, wird ganz ersetzt."""
    clean = backup._scrub_label(str(text or ""), limit)
    return NO_PLACE if _looks_like_place(clean) else clean


def _cert_has_place(pem: str) -> bool:
    """Steht in Betreff, Aussteller oder einer Erweiterung ein Ort? Geprüft werden alle lesbaren Texte im Zertifikat."""
    for block in _CERT_RE.findall(pem):
        raw = ssl.PEM_cert_to_DER_cert(block)
        for text in (raw.replace(b"\0", b"").decode("latin-1"), raw.decode("utf-8", "replace")):
            words = re.findall(r"[^\x00-\x1f\x7f-\x9f\ufffd]{5,}", text)
            if any(map(_looks_like_place, words)) or _looks_like_place(" ".join(w for w in words if w.isascii())):
                return True
    return False


# ---------------------------------------------------------------------------
# Altes Gerät: Inhalt zusammenstellen
# ---------------------------------------------------------------------------

def file_name(now: float | None = None) -> str:
    return time.strftime("ntp-gui-umzug-%Y-%m-%d.ntpumzug", time.localtime(now))


def _ensure_tables() -> None:
    import apikeys
    import notify
    import owndevices
    import peers
    import pingwatch
    apikeys.prepare()
    notify._ensure()
    peers._ensure()
    owndevices._ensure()
    pingwatch.watcher().load()


def _settings_out(dropped: list[str]) -> dict[str, dict]:
    """Was der Sicherung fehlt: Werte aus der Compose-Datei und Geheimnisse, je mit Herkunft."""
    out = {}
    for key, entry in settings.effective().items():
        if entry["source"] == "default":
            continue
        value = backup._scrub_settings({key: entry["value"]})[key]
        if _looks_like_place(value):
            if key == "mqtt_ca_file":        # nur der Dateiname: Das Zertifikat kommt unter festem Namen mit
                out[key] = {"value": CA_NAME, "source": entry["source"]}
                continue
            dropped.append(f"Einstellung „{backup._label(key)}“")
            continue
        if entry["source"] == "env" or key in backup.SECRET_SETTINGS:   # der Rest steht in der Sicherung
            out[key] = {"value": value, "source": entry["source"]}
    return out


# Werte, die es nur in der Compose-Datei gibt, mit ihrem Standard. Die Vorschau nennt jeden, der am neuen Gerät fehlt.
ENV_ONLY = {
    **{name: "" for name, _label in settings.ENV_ONLY},
    "WEB_PORT": "8080", "WEB_BIND": "0.0.0.0", "DISABLE_CLOCK_CONTROL": "auto", "CLIENTLOGLIMIT": "2097152",
    "WEB_READONLY": "false", "WEB_REQUIRE_AUTH": "false", "OUTBOUND_TARGETS": "lan",
    "HISTORY_DAYS": "30", "HISTORY_SIZE": "", "WEB_ALLOWED_HOSTS": "", "WEB_MAX_CONNECTIONS": "200", "WEB_ACCESS_LOG": "false",
    "BACKUP_BEFORE_UPDATE": "true", "MAXUPDATESKEW": "100.0", "CHRONY_LOG": "", "NTPGUI_LOGTEE": "1",
    "CUSTOM_CHRONY_CONF": "/config/chrony.conf", "GPS_OPTIONS": "", "GPS_SHM_UNIT": "0", "GPS_PPS_SHM_UNIT": "1",
    "GPS_WAIT_SECONDS": "10", "GPSD_HOST": "127.0.0.1", "GPSD_PORT": "2947",
    "PHC_REFCLOCK_OPTIONS": "poll 0 dpoll -2 offset 0 stratum 1", "PTP_UTC_OFFSET": "37", "PTP_HOLDOVER_SECONDS": "900",
    "PTP_TX_TIMESTAMP_TIMEOUT": "10", "PTP_UDS_ADDRESS": "/var/run/ptp4l", "TZ": "",
}
# Nur der Name kommt mit: freie Zeilen, und die Zeitzone verrät die Region.
_NAME_ONLY = ("EXTRA_", "TZ")


def _env_only_out() -> list[dict]:
    out = []
    for name in ENV_ONLY:
        value = os.environ.get(name, "").strip()
        if not value:
            continue
        item: dict[str, Any] = {"name": name}
        if not name.startswith(_NAME_ONLY) and not _looks_like_place(value):
            item["value"] = value[:200]
        out.append(item)
    return out


def _login_out(login: dict | None, dropped: list[str]) -> dict | None:
    """login: {user, hash} (im Dashboard gesetzt) oder {user, password} (aus der Compose-Datei). None = kommt nicht mit."""
    if not login:
        return None
    if _looks_like_place(login.get("user") or ""):
        dropped.append(DROPPED_LOGIN)
        return None
    if login.get("hash"):
        encoded = settings.clean_hash(login["hash"])
        return {"user": login["user"], "hash": encoded} if encoded else None
    try:
        user = settings.check_credentials(login.get("user") or "", login.get("password") or "")
    except settings.ValidationError:
        return None
    return {"user": user, "hash": settings.hash_password(login["password"])}


DROPPED_LOGIN = "Login"


def _rows_out(dropped: list[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    with store.lock():
        conn = store.connect()
        for key, table, fields, one, _many in _LISTS:
            out[key] = []
            for row in conn.execute(f"SELECT {', '.join(fields)} FROM {table} ORDER BY created, id"):
                item = dict(zip(fields, row))
                item["name"] = _safe_name(item["name"], 64)
                if any(_looks_like_place(value) for name, value in item.items() if name != "name"):
                    dropped.append(f"{one} „{item['name']}“")
                    continue
                out[key].append(item)
    return out


def certificates(pem: str) -> str:
    """Nur die Zertifikate aus einer PEM-Datei – nie ein Schlüssel, nie Text dazwischen."""
    out = []
    for block in _CERT_RE.findall(pem):
        try:
            out.append(ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(block)))
        except (ValueError, binascii.Error):
            continue
    return "".join(out)


def _ca_out(name: str, dropped: list[str]) -> str | None:
    if not name:
        return None
    import mqtt
    try:
        with open(mqtt.ca_path(name), encoding="utf-8", errors="replace") as handle:
            pem = certificates(handle.read(mqtt.CA_MAX))
        if _cert_has_place(pem):
            dropped.append("MQTT-Zertifikat")
            return None
        return pem or None
    except (OSError, ValueError, mqtt.MqttError):
        return None


def build(version: str, login: dict | None, address: str = "", nts: dict | None = None,
          now: float | None = None) -> bytes:
    """umzug.json als Bytes. nts: {number, name, not_after} zum Kasten aus nts_request_box()."""
    _ensure_tables()
    dropped: list[str] = []
    if nts and _looks_like_place(nts.get("name")):
        nts = None
        dropped.append("NTS-Zertifikat")
    values = settings.values()
    ca_file = str(values.get("mqtt_ca_file") or "")
    data = {
        "v": FORMAT, "app": version, "created": time.time() if now is None else now,
        "title": _safe_name(values.get("web_title"), 120),
        "address": address if _HOST_RE.fullmatch(address or "") and not _looks_like_place(address) else "",
        "schema": settings.SCHEMA_VERSION, "dump": backup.DUMP_SCHEMA,
        "settings": _settings_out(dropped), "env_only": _env_only_out(), "login": _login_out(login, dropped),
        **_rows_out(dropped),
        "own_meta": _own_meta_out(),
        "mqtt_ca": {"name": CA_NAME if _looks_like_place(ca_file) else ca_file, "pem": _ca_out(ca_file, dropped)} if ca_file else None,
        "nts": nts, "dropped": dropped[:50],
    }
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(raw) > umzugbox.MAX_META:
        raise MoveError("size", "Der Umzug passt nicht in eine Datei.")
    return raw


def _own_meta_out() -> dict:
    import owndevices
    address = owndevices.server_ip()
    return {"enabled": owndevices.enabled(), "server_ip": "" if _looks_like_place(address) else address}


# ---------------------------------------------------------------------------
# Neues Gerät: hochladen und öffnen
# ---------------------------------------------------------------------------

_LOCK = threading.RLock()                 # _STATE
_UPLOAD = threading.BoundedSemaphore(1)
_WORK = threading.BoundedSemaphore(1)     # öffnen oder übernehmen: nie zwei zugleich
_STATE: dict[str, Any] = {}               # höchstens ein Umzug: token, path, expires – nach dem Öffnen stage, data, nts


def folder() -> str:
    return os.path.join(settings.DATA_DIR, FOLDER)


def _drop_state() -> None:
    """Unter _LOCK: Upload, Vorschau und entschlüsselte Angaben verwerfen."""
    stage = _STATE.get("stage")
    if _STATE.get("path"):
        with contextlib.suppress(OSError):
            os.unlink(_STATE["path"])
    _STATE.clear()
    if stage:
        backup.discard(stage)


def cleanup(start: bool = False) -> None:
    """Abgelaufenes löschen. start=True (beim Start des Servers): auch alle Reste vom letzten Lauf."""
    with _LOCK:
        if start or (_STATE and _STATE["expires"] <= time.monotonic()):
            _drop_state()
        if start:
            shutil.rmtree(folder(), ignore_errors=True)
    nts_cleanup()


def _current(token: Any) -> dict:
    """Unter _LOCK: der offene Umzug zu diesem Merker."""
    cleanup()
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token) or _STATE.get("token") != token:
        raise _expired()
    return _STATE


class _Counted:
    """Liest höchstens length Bytes und kennt den Rest."""

    def __init__(self, stream: BinaryIO, length: int) -> None:
        self.stream, self.left = stream, max(0, length)

    def read(self, size: int) -> bytes:
        chunk = self.stream.read(min(size, self.left))
        self.left -= len(chunk)
        return chunk

    def drain(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            while self.left > 0 and self.read(backup.CHUNK):
                pass


def upload(stream: BinaryIO, length: int) -> dict:
    """Datei entgegennehmen (genau length Bytes). Bei Fehler bleibt nichts liegen."""
    if length > MAX_FILE:
        raise _box_error(umzugbox.BoxError("size"))
    if not _UPLOAD.acquire(blocking=False):
        raise Busy()
    path, stream = None, _Counted(stream, length)
    try:
        head = stream.read(umzugbox.HEAD)
        try:
            umzugbox.check_head(head)      # falsche Datei sofort nennen, nicht erst nach 200 MiB
        except umzugbox.BoxError as exc:
            raise _box_error(exc) from None
        with _LOCK:
            cleanup()
            _drop_state()
        os.makedirs(folder(), mode=0o700, exist_ok=True)
        os.chmod(folder(), 0o700)
        try:
            backup._check_upload_space(folder(), length)
        except backup.RestoreError:
            raise MoveError("space", "Zu wenig Platz. Nichts wurde geändert.") from None
        fd, path = tempfile.mkstemp(dir=folder(), prefix="datei-")
        with os.fdopen(fd, "wb") as out:
            out.write(head)
            while stream.left > 0:
                chunk = stream.read(backup.CHUNK)
                if not chunk:
                    raise MoveError("incomplete", "Verbindung unterbrochen. Nichts wurde geändert.")
                out.write(chunk)
        token = secrets.token_urlsafe(24)
        with _LOCK:
            _drop_state()
            _STATE.update(token=token, path=path, expires=time.monotonic() + TTL)
        path = None
        return {"token": token, "expires_in": int(TTL)}
    except MoveError:
        stream.drain()   # sonst sieht der Browser statt des Grunds nur eine abgebrochene Verbindung
        raise
    except OSError as exc:
        _log("Hochladen fehlgeschlagen", exc)
        code = "space" if exc.errno in (28, 122) else "incomplete"
        raise MoveError(code, "Zu wenig Platz. Nichts wurde geändert." if code == "space"
                        else "Verbindung unterbrochen. Nichts wurde geändert.") from None
    finally:
        if path:
            with contextlib.suppress(OSError):
                os.unlink(path)
        _UPLOAD.release()


def _parse(raw: bytes, version: str) -> dict:
    def reject(_name: str):
        raise ValueError
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=reject)
        numbers = [int(data[key]) for key in ("v", "schema", "dump")]
        json.dumps(data, ensure_ascii=False).encode("utf-8")   # halbe Zeichen (Surrogate) nähme die Datenbank nicht
    except (ValueError, KeyError, TypeError, RecursionError):
        raise _box_error(umzugbox.BoxError("foreign")) from None
    if numbers[0] > FORMAT or numbers[1] > settings.SCHEMA_VERSION or numbers[2] > backup.DUMP_SCHEMA:
        app = str(data.get("app"))
        if not _VERSION_RE.fullmatch(app):
            raise _box_error(umzugbox.BoxError("newer"))
        raise MoveError("newer", f"Die Datei kommt aus {app}, hier läuft {version}. Aktualisiere zuerst dieses Gerät.",
                        app=app, version=version)
    if min(numbers) < 1 or not backup._real(data.get("created")):
        raise _box_error(umzugbox.BoxError("foreign"))
    return data


def open_file(token: Any, password: Any, version: str, has_login: bool) -> dict:
    """Prüft Datei und Passwort und liefert die Vorschau. Schreibt nichts. Ein falsches Passwort lässt den Upload liegen."""
    with _LOCK:
        entry = _current(token)
        path = entry.get("path")
    if not path:
        raise _expired()
    if not _WORK.acquire(blocking=False):
        raise Busy()
    try:
        try:
            with umzugbox.open_move(password, path) as box:
                data = _parse(box.meta, version)
                stage = backup.stage_upload(box.backup, box.backup_len)
                nts_box = box.nts
        except umzugbox.BoxError as exc:
            raise _box_error(exc) from None
        except backup.RestoreBusy:
            raise Busy() from None
        except backup.RestoreError as exc:
            with _LOCK:
                _drop_state()
            if "freier Speicher" in str(exc):
                raise MoveError("space", "Zu wenig Platz. Nichts wurde geändert.") from None
            print(f"[umzug] Datei abgelehnt: {exc}", flush=True)
            raise _invalid() from None
        except OSError as exc:
            _log("Öffnen fehlgeschlagen", exc)
            raise _expired() from None
        plan = backup.pending_plan(stage["token"])
        with _LOCK:
            if _STATE.get("token") != token or plan is None:   # inzwischen verworfen
                backup.discard(stage["token"])
                raise _expired()
            with contextlib.suppress(OSError):
                os.unlink(path)
            _STATE.update(path=None, stage=stage["token"], data=data, nts=nts_box,
                          expires=time.monotonic() + TTL)
        try:
            preview = Move(plan, data, has_login).preview(stage["preview"], bool(nts_box))
        except Exception as exc:  # noqa: BLE001 – unbrauchbarer Inhalt: nichts davon im Speicher behalten
            _log("Inhalt unbrauchbar", exc)
            cancel(token)
            raise _invalid() from None
        return {"token": token, "expires_in": int(TTL), "preview": preview}
    finally:
        _WORK.release()


def cancel(token: Any) -> None:
    with _LOCK:
        if isinstance(token, str) and _STATE.get("token") == token:
            _drop_state()


# ---------------------------------------------------------------------------
# Prüfung am neuen Gerät
# ---------------------------------------------------------------------------

def address_here(text: str) -> bool:
    """Gehört die IP-Adresse zu diesem Gerät? Probe: ein UDP-Socket lässt sich daran binden."""
    ip = netguard.parse(text)
    if ip is None:
        return False
    family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.bind((str(ip), 0))
        return True
    except OSError:
        return False


def _interface_here(name: str) -> bool:
    return "/" not in name and os.path.exists(os.path.join("/sys/class/net", name))


def _show(value: Any, limit: int = 60) -> str:
    text = "".join(c if c.isprintable() else "?" for c in str(value))
    return text if len(text) <= limit else text[:limit - 1] + "…"


# ---------------------------------------------------------------------------
# Neues Gerät: was übernommen wird
# ---------------------------------------------------------------------------

MAX_LABELS = 30   # so viele einzelne Einstellungen nennt die Vorschau


def _days(text: str) -> float:
    import history
    return history.retention_days({"HISTORY_DAYS": text} if text else {})


def _env_here(name: str, value: str) -> bool:
    """Gilt der Wert aus der alten Compose-Datei hier schon?"""
    here = os.environ.get(name, "").strip() or ENV_ONLY[name]
    return value.lower() == here.lower() or name == "HISTORY_DAYS" and _days(value) == _days(here)


class Move(backup.Extra):
    """Geprüfter Inhalt von umzug.json für dieses Gerät: Werte, Zeilen und Hinweise."""

    def __init__(self, plan: dict, data: dict, has_login: bool) -> None:
        self.data = data
        self.notes: list[dict] = []
        self.ca = self._certificates()
        self.values = self._settings(plan)
        self.auth = self._login(has_login)
        self.lost = {key: 0 for key, *_rest in _LISTS}
        rows: dict[str, list[dict]] = {}
        for key, check in (("channels", self._channel), ("api_keys", self._api_key), ("peers", self._peer),
                           ("own_devices", self._device), ("pings", self._ping)):
            rows[key] = self._list(key, check)
        self.channels = rows["channels"]
        self.rows = {"api_keys": rows["api_keys"], "federation_peers": rows["peers"],
                     "own_devices": rows["own_devices"], "ping_checks": rows["pings"],
                     "own_devices_meta": self._own_meta()}
        self._losses()

    def note(self, code: str, text: str, copy: tuple[str, str] | None = None, **values) -> None:
        """values: Angaben im Text, damit die Oberfläche ihn übersetzen kann. copy: Zeile für die Compose-Datei."""
        item: dict[str, Any] = {"code": code, "text": text}
        if values:
            item["values"] = values
        if copy:
            item["name"], item["value"] = copy
        self.notes.append(item)

    # --- Einstellungen ----------------------------------------------------------
    def _certificates(self) -> str | None:
        import mqtt
        raw = self.data.get("mqtt_ca")
        pem = raw.get("pem") if isinstance(raw, dict) else None
        pem = certificates(pem) if isinstance(pem, str) and len(pem) <= mqtt.CA_MAX * 2 else ""
        return pem if 0 < len(pem) <= mqtt.CA_MAX else None

    def _settings(self, plan: dict) -> dict[str, Any]:
        for text in plan["notes"]:
            if text not in backup._nts_ca_note(plan["values"]):   # die Stelle kommt hier eigens mit
                self.note("autopilot" if text == backup.AUTOPILOT_NOTE else "settings", text)
        values = dict(plan["values"])
        skipped = [item["label"] for item in plan["skipped"]]
        raw = self.data.get("settings")
        items = {str(k): v for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}
        try:
            moved, notes = settings.migrate_import({"schema": self.data["schema"],
                                                    "values": {k: v.get("value") for k, v in items.items()}})
        except settings.ValidationError:
            raise _invalid() from None
        for text in notes[:MAX_LABELS]:
            self.note("settings", text)
        from_env = []
        for key, value in moved.items():
            if key not in settings.FIELDS:
                skipped.append(_show(key))
                continue
            try:
                values[key] = settings.validate({key: value})[key]
            except settings.ValidationError:
                skipped.append(backup._label(key))
                continue
            if items.get(key, {}).get("source") == "env":
                from_env.append(key)
        for text in backup.cap_autopilot(values):
            self.note("autopilot", text)
        self._address(values)
        self._network_gps(values)
        if values.get("mqtt_ca_file"):
            if self.ca:
                values["mqtt_ca_file"] = CA_NAME
            else:
                file = _show(values["mqtt_ca_file"])
                self.note("mqtt_ca", f"Kopier „{file}“ in den Datenordner. MQTT braucht das Zertifikat.", file=file)
        for key in from_env:   # gilt hier ohnehin (Compose-Datei oder Standard): nicht speichern
            rest = {k: v for k, v in values.items() if k != key}
            if key in values and settings.effective(saved=rest)[key]["value"] == values[key]:
                values = rest
        labels = list(dict.fromkeys(skipped))
        for label in labels[:MAX_LABELS]:
            self.note("setting_lost", f"{label}: Der Wert passte nicht und fehlt.", label=label)
        if len(labels) > MAX_LABELS:
            more = len(labels) - MAX_LABELS
            self.note("settings_lost", f"{more} weitere Werte passten nicht und fehlen.", count=more)
        self._device_checks(values)
        return values

    def _address(self, values: dict) -> None:
        address = values.get("bind_address")
        if address and not address_here(address):
            values.pop("bind_address")
            self.note("address", f"„{address}“ gibt es hier nicht. ntp-gui antwortet auf allen Adressen.",
                      address=address)

    def _network_gps(self, values: dict) -> None:
        """GPS im Netz: Die gemerkte Adresse des alten Servers gilt hier nur, wenn es sie hier gibt. Das GPS-Gerät lässt
        womöglich nur sie herein, deshalb der Hinweis."""
        import netgps
        found = values.get(netgps.KEY)
        if not found:
            return
        gone = next((d["server"] for d in found if d.get("server") and not address_here(d["server"])), None)
        if gone is None:
            return
        values[netgps.KEY] = [{k: v for k, v in d.items() if k != "server" or address_here(v)} for d in found]
        self.note("netgps", f"GPS im Netz: Hat dieses Gerät eine andere Adresse als „{gone}“? Dann erlaub sie auf "
                            "dem GPS-Gerät, bei chrony in der Zeile „allow“ der chrony.conf.", address=gone)

    def _device_checks(self, values: dict) -> None:
        after = settings.effective(saved=values)
        cfg = {key: entry["value"] for key, entry in after.items()}
        if cfg.get("gps_enable"):
            for key in ("gps_device", "gps_pps_device"):
                if cfg.get(key) and not os.path.exists(cfg[key]):
                    self.note("gps", f"GPS war an „{cfg[key]}“, hier ist es nicht da. Steck es ein und trag es in der "
                                     "Compose-Datei ein.", device=cfg[key])
        if cfg.get("ptp_enable") and cfg.get("ptp_interface") and not _interface_here(cfg["ptp_interface"]):
            self.note("ptp", f"PTP lief über „{cfg['ptp_interface']}“, das gibt es hier nicht. Wähl unter PTP einen "
                             "anderen Anschluss.", interface=cfg["ptp_interface"])
        if cfg.get("nts_server_enable") and not self.data.get("nts"):
            source = settings.nts_cert_source(cfg)
            if source["source"] == "own":
                self.note("nts", "Die Zertifizierungsstelle für NTS ist nicht in der Datei. ntp-gui erzeugt eine neue. "
                                 "Deine Geräte brauchen dann die neue Zertifikatsdatei.")
            if source["source"] == "none" or source["source"] == "files" and not (
                    os.path.exists(source["cert"]) and os.path.exists(source["key"])):
                self.note("certs", "Kopier deine Zertifikate mit und bind den Ordner in der Compose-Datei ein.")
        for key in values:
            entry = after[key]
            if entry["env"] is not None and entry["env"] != entry["value"]:
                self.note("compose", f"{backup._label(key)}: Es gilt der Wert vom alten Gerät, nicht der aus der "
                                     "Compose-Datei.", label=backup._label(key))
        self._env_only()

    def _env_only(self) -> None:
        raw = self.data.get("env_only")
        seen: set[str] = set()
        for item in raw if isinstance(raw, list) else []:
            name = item.get("name") if isinstance(item, dict) else None
            if not isinstance(name, str) or name not in ENV_ONLY or name in seen:
                continue
            seen.add(name)
            value = _show(item.get("value") or "", 200)
            here = os.environ.get(name, "").strip()
            if name.startswith("EXTRA_") or not value and not here:
                self.note("extra", f"Übertrag {name} von Hand.", name=name)
            elif not value or _env_here(name, value):
                continue
            elif name == "HISTORY_DAYS" and _days(value) > _days(here):
                days = f"{_days(here):g}"
                self.note("history_days", f"Hier bleiben sonst nur {days} Tage Verlauf. Trag HISTORY_DAYS: \"{value}\" in "
                                          "die Compose-Datei ein, bevor du die Karte „Umzug fertig“ schließt.",
                          copy=(name, value), days=days, value=value)
            else:
                shown = _show(here or ENV_ONLY[name])
                self.note("env_only" if shown else "env_missing",
                          f"{name} war {_show(value)}, hier {shown or 'nicht gesetzt'}. Das änderst du nur in der "
                          "Compose-Datei.", copy=(name, value), name=name, value=_show(value), here=shown)

    def _login(self, has_login: bool) -> dict | None:
        raw = self.data.get("login")
        raw = raw if isinstance(raw, dict) else {}
        encoded, user = settings.clean_hash(raw.get("hash")), str(raw.get("user") or "")
        if has_login:
            self.note("login_here", "Hier gilt weiter das Passwort dieses Geräts.")
        elif encoded and re.fullmatch(r"[A-Za-z0-9._@-]{1,64}", user):
            return {"user": user, "hash": encoded}
        elif isinstance(self.data.get("dropped"), list) and DROPPED_LOGIN in self.data["dropped"]:
            self.note("login_new", "Setz hier gleich ein neues Passwort.")
        else:
            self.note("login_weak", "Dein altes Passwort ist zu schwach. Setz hier gleich ein neues.")
        return None

    # --- Listen: jeder Eintrag geht durch die Prüfung seines Moduls --------------
    def _list(self, key: str, check: Callable[[dict], dict]) -> list[dict]:
        import apikeys
        import notify
        import owndevices
        import peers
        import pingwatch
        most = {"channels": notify.MAX_CHANNELS, "api_keys": apikeys.MAX_KEYS, "peers": peers.MAX_PEERS,
                "own_devices": owndevices.MAX_DEVICES, "pings": pingwatch.MAX_CHECKS}[key]
        raw = self.data.get(key)
        out: list[dict] = []
        ids, slots, hashes = set(), set(), set()
        for item in raw if isinstance(raw, list) else []:
            try:
                if len(out) >= most or not isinstance(item, dict):
                    raise ValueError
                for stamp in ("created", "updated"):
                    if key == "api_keys" and stamp == "updated":
                        continue
                    if not backup._real(item.get(stamp)) or not 0 <= item[stamp] < 1e11:
                        raise ValueError
                row = check(item)
                slot, token = row.get("slot"), row.get("token_hash")
                if row["id"] in ids or slot is not None and (slot in slots or not self._slot(slot, most)) \
                        or token is not None and token in hashes:
                    raise ValueError
            except (ValueError, TypeError, KeyError, OverflowError, RecursionError):   # auch die Fehler der Module (ValueError)
                self.lost[key] += 1
                continue
            ids.add(row["id"])
            slots.add(slot)
            hashes.add(token)
            out.append(row)
        return out

    @staticmethod
    def _slot(value: Any, most: int) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= most

    @staticmethod
    def _match(pattern: re.Pattern, value: Any) -> str:
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise ValueError
        return value

    def _channel(self, item: dict) -> dict:
        import notify
        kinds = json.loads(item["kinds"]) if isinstance(item["kinds"], str) else item["kinds"]
        given = {key: item[key] for key in ("name", "type", "url", "topic", "secret", "min_level", "debounce_min",
                                            "rate_per_hour")}
        clean = notify.validate({**given, "kinds": kinds, "enabled": bool(item["enabled"]),
                                 "resolved": bool(item["resolved"])})
        if clean["type"] == "email":
            clean["topic"] = self._mail_ca(clean["name"], clean["topic"])
        return {"id": self._match(notify._ID_RE, item["id"]), **clean, "kinds": json.dumps(clean["kinds"]),
                "enabled": int(clean["enabled"]), "resolved": int(clean["resolved"]),
                "created": item["created"], "updated": item["updated"]}

    def _mail_ca(self, name: str, topic: str) -> str:
        """Das eigene Zertifikat eines Mailkanals kommt mit, wenn es dieselbe Datei wie bei MQTT ist."""
        options = json.loads(topic)
        file, moved = options.get("ca_file"), self.data.get("mqtt_ca")
        if not file:
            return topic
        if self.ca and isinstance(moved, dict) and moved.get("name") == file:
            options["ca_file"] = CA_NAME
        else:
            self.note("mail_ca", f"Kopier „{_show(file)}“ in den Datenordner. Der Kanal „{_show(name)}“ braucht das "
                                 "Zertifikat.", file=_show(file), channel=_show(name))
        return json.dumps(options, ensure_ascii=True, separators=(",", ":"))

    def _api_key(self, item: dict) -> dict:
        import apikeys
        name, scope = apikeys._validate(item["name"], item["scope"])
        encoded = item["hash"]
        if not isinstance(encoded, str) or not (_SHA_RE.fullmatch(encoded) or settings.clean_hash(encoded)):
            raise ValueError
        return {"id": self._match(_KEY_ID_RE, item["id"]), "name": name, "scope": scope, "hash": encoded,
                "created": item["created"], "open_mode": int(bool(item["open_mode"]))}

    def _peer(self, item: dict) -> dict:
        import peers
        clean = peers.validate({key: item[key] for key in ("name", "url", "key", "tolerance_ms")})
        nts_check, nts_name = peers.validate_nts({"nts_check": bool(item["nts_check"]), "nts_name": item["nts_name"]},
                                                 None, clean["url"])
        return {"id": self._match(_ID_RE, item["id"]), **clean, "slot": item["slot"],
                "ntp_address": peers.validate_ntp_address(item["ntp_address"]), "nts_check": int(nts_check),
                "nts_name": nts_name, "created": item["created"], "updated": item["updated"]}

    def _device(self, item: dict) -> dict:
        import owndevices
        clean = owndevices.validate({**{key: item[key] for key in ("name", "address", "kind", "interval_s",
                                                                   "tolerance_ms")},
                                     "expect_follow": bool(item["expect_follow"])})
        device = item["device"]
        if device not in (None, ""):
            self._match(clientdev.ID_RE, device)
        return {"id": self._match(_ID_RE, item["id"]), "slot": item["slot"], **clean, "device": device,
                "expect_follow": int(clean["expect_follow"]), "mute": int(bool(item["mute"])),
                "created": item["created"], "updated": item["updated"]}

    def _ping(self, item: dict) -> dict:
        import pingwatch
        clean = pingwatch.validate({key: item[key] for key in ("name", "interval_s", "grace_s")})
        # Die Frist beginnt hier neu: Laufzeit und Kennung des Rechners gehören zum alten Gerät.
        return {"id": self._match(_ID_RE, item["id"]), "slot": item["slot"], **clean,
                "token_hash": self._match(re.compile(r"[0-9a-f]{64}"), item["token_hash"]), "state": "waiting",
                "boot_id": pingwatch.read_boot_id(), "last_boottime": pingwatch.boottime(), "last_wall": None,
                "reboots": 0, "created": item["created"], "updated": item["updated"]}

    def _own_meta(self) -> list[dict]:
        import owndevices
        raw = self.data.get("own_meta")
        raw = raw if isinstance(raw, dict) else {}
        out = [{"key": "enabled", "value": "1" if raw.get("enabled") is True else "0"}]
        try:
            address = owndevices.clean_server_ip(raw.get("server_ip"))
        except owndevices.DeviceError:
            address = ""
        if address and address_here(address):
            out.append({"key": "server_ip", "value": address})
        elif address and self.rows_wanted("own_devices"):
            self.note("server_ip", f"„{address}“ gibt es hier nicht. Trag unter „Eigene Geräte“ die Adresse dieses "
                                   "Geräts ein.", address=address)
        return out

    def rows_wanted(self, key: str) -> bool:
        return bool(self.data.get(key))

    def _losses(self) -> None:
        for key, _table, _fields, one, many in _LISTS:
            count = self.lost[key]
            if count:
                self.note("lost", f"1 {one} passte nicht und fehlt." if count == 1
                          else f"{count} {many} passten nicht und fehlen.", what=key, count=count)
        raw = self.data.get("dropped")
        for text in raw[:50] if isinstance(raw, list) else []:
            self.note("place", f"{_show(text, 120)} fehlt: Darin stand ein Ort.", what=_show(text, 120))

    # --- Vorschau -----------------------------------------------------------------
    def preview(self, base: dict, has_box: bool) -> dict:
        import apikeys
        import notify
        current = settings.export_values(secrets=True).get("values") or {}
        app, address = str(self.data.get("app")), str(self.data.get("address") or "")
        if base["history"]["warning"]:
            self.note("history", base["history"]["warning"], count=base["history"].get("skipped", 0))
        return {
            "created": self.data["created"], "app": app if _VERSION_RE.fullmatch(app) else "",
            "title": _show(self.data.get("title") or "", 120),
            "address": address if _HOST_RE.fullmatch(address) else "",
            "counts": {"devices": base.get("known", base["devices"]), "days": base["history"]["days"], "events": base["events"],
                       "channels": len(self.channels), "api_keys": len(self.rows["api_keys"]),
                       "peers": len(self.rows["federation_peers"]), "own_devices": len(self.rows["own_devices"]),
                       "pings": len(self.rows["ping_checks"])},
            "login": self.auth["user"] if self.auth else None,
            "channels": [{"name": row["name"], "type": notify.TYPE_LABELS.get(row["type"], row["type"]),
                          "host": backup._host_of(row["url"]), "enabled": bool(row["enabled"])}
                         for row in self.channels],
            "api_keys": [{"name": row["name"], "scope": row["scope"],
                          "scope_label": apikeys.SCOPE_LABELS.get(row["scope"], row["scope"])}
                         for row in self.rows["api_keys"]],
            "security": backup._security_changes(self.values, current),
            "notes": self.notes,
            "nts": nts_public(self.data.get("nts")) if has_box else None,
        }

    # --- backup.Extra -------------------------------------------------------------
    def tables(self, conn: sqlite3.Connection) -> Callable[[sqlite3.Connection], None]:
        old = {}
        for table in REPLACED:
            cursor = conn.execute(f"SELECT * FROM main.{table} ORDER BY rowid")
            names = [column[0] for column in cursor.description]
            old[table] = [dict(zip(names, row)) for row in cursor.fetchall()]
        _fill(conn, self.rows)
        return lambda again: _fill(again, old)

    def files(self) -> list[tuple[str, Callable[[], None]]]:
        if not self.ca or self.values.get("mqtt_ca_file") != CA_NAME and not any(
                CA_NAME in row["topic"] for row in self.channels):
            return []
        path, data = os.path.join(settings.DATA_DIR, CA_NAME), self.ca.encode("ascii")
        return [(path, lambda: _write_file(path, data))]


def _fill(conn: sqlite3.Connection, tables: dict[str, list[dict]]) -> None:
    for table in REPLACED:
        conn.execute(f"DELETE FROM main.{table}")
        for row in tables[table]:
            conn.execute(f"INSERT INTO main.{table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                         list(row.values()))


def _write_file(path: str, data: bytes) -> None:
    """Privat (0600) und in einem Zug."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".umzug-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# ---------------------------------------------------------------------------
# Neues Gerät: übernehmen
# ---------------------------------------------------------------------------

APPLY_TEXTS = {
    "unchanged": "Der Umzug hat nicht geklappt. Nichts wurde geändert.",
    "restored": "Der Umzug hat nicht geklappt. Es gilt wieder alles wie vorher.",
    "channels": "Der Umzug hat nicht geklappt. Es gilt wieder alles wie vorher, nur die Kanäle sind nicht vollständig. Prüf sie.",
    "partial": "Der Umzug ist nur teilweise durchgelaufen. Dein Stand von vorher liegt als „{before}“ unter „Gespeicherte "
               "Sicherungen“. Spiel ihn wieder ein.",
}


def apply(token: Any, version: str, has_login: bool, code: Any = None, without_nts: bool = False,
          request: Callable[[str], bool] | None = None) -> dict:
    """Übernimmt den geöffneten Umzug. Ein falscher NTS-Code ändert nichts und lässt die Vorschau stehen."""
    if not _WORK.acquire(blocking=False):
        raise Busy()
    try:
        with _LOCK:
            entry = _current(token)
            stage, data, box = entry.get("stage"), entry.get("data"), entry.get("nts")
            plan = backup.pending_plan(stage) if stage else None
            if plan is None:
                raise _expired()
        if box and not without_nts:
            code = nts_check_code(code, box)
        move = Move(plan, data, has_login)
        _ensure_tables()
        before = _entry_ids()
        try:
            result = backup.apply(stage, version, extra=move)
        except backup.RestoreError as exc:
            print(f"[umzug] Nicht übernommen: {exc}", flush=True)
            raise MoveError("apply", APPLY_TEXTS[exc.state].format(before=exc.before), state=exc.state,
                            before=exc.before) from None
        finally:
            with _LOCK:
                if _STATE.get("token") == token:
                    _drop_state()
            _forget_keys()
        # Ab hier gelten die neuen Daten. Kein Fehler unten darf das noch als gescheitert melden.
        _refresh(before)
        marker = {"t": time.time(), "address": str(data.get("address") or ""), "nts": None}
        if box:
            marker["number"] = nts_public(data.get("nts"))["number"]
            if without_nts:
                move.note("nts_new", "Deine Geräte brauchen die neue Zertifikatsdatei für NTS.")
        if box and not without_nts:
            marker["nts"] = "open"
        _quietly("Kasten nicht gemerkt", nts_keep, box if marker["nts"] else None)
        marker["days"] = next((_days(n["value"]) for n in move.notes if n["code"] == "history_days"), None)
        marker["todo"] = _todo(move.notes)
        _quietly("Karte nicht gemerkt", _write_marker, marker)
        _quietly("Assistent nicht abgeschlossen", _finish_setup)
        if marker["nts"]:
            result["nts"] = _hand_over(code, box, request)
        result["notes"] = [*move.notes, *({"code": "autopilot", "text": text} for text in result["notes"]
                                          if text not in [n["text"] for n in move.notes])]
        result["login"] = bool(move.auth)
        result["restart"] = True   # Dienste immer neu laden: Auch die NTS-Stelle kann sich geändert haben
        return result
    finally:
        _WORK.release()


def _quietly(what: str, action: Callable, *args) -> Any:
    try:
        return action(*args)
    except Exception as exc:  # noqa: BLE001
        _log(what, exc)
        return None


def _finish_setup() -> None:
    import onboarding
    onboarding.action("done")


def _entry_ids() -> dict[str, list[str]]:
    return {table: [row[0] for row in store.query(f"SELECT id FROM {table}")] for table in ("federation_peers", "own_devices")}


def _forget_keys() -> None:
    import apikeys
    apikeys.clear_cache()


def _refresh(before: dict[str, list[str]]) -> None:
    """Module lesen ihre Einträge neu; Zustände der alten Einträge gelten nicht weiter."""
    import notify
    import owndevices
    import peers
    import pingwatch

    def forget_peers() -> None:
        for ident in before["federation_peers"]:
            peers.poller().forget(ident)
        peers.ensure_running()

    def forget_devices() -> None:
        owndevices._OWN.update(t=None)
        for ident in before["own_devices"]:
            owndevices._forget_history(ident)
            owndevices.poller().forget(ident)
        owndevices.ensure_running()

    def reload_pings() -> None:
        watch = pingwatch.watcher()
        with watch.work:
            with watch.lock:
                watch.db = None
            watch.load()
        pingwatch.ensure_running()

    _quietly("Meine Server nicht neu geladen", forget_peers)
    _quietly("Eigene Geräte nicht neu geladen", forget_devices)
    _quietly("Lebenszeichen nicht neu geladen", reload_pings)
    notify._KNOWN["t"] = float("-inf")   # der Filter der Meldungen kennt die neuen Namen sofort
    _quietly("Kanäle nicht neu geladen", notify.NOTIFIER.reload)


# ---------------------------------------------------------------------------
# Karte „Umzug fertig“
# ---------------------------------------------------------------------------

# Hinweise der Vorschau, die nach dem Umzug Arbeit bleiben: Die Karte „Umzug fertig“ zeigt sie, bis man „Erledigt“ wählt.
TODO = ("gps", "ptp", "certs", "mqtt_ca", "mail_ca", "extra", "env_only", "env_missing", "history_days", "login_weak",
        "login_new", "server_ip", "netgps", "nts", "nts_new", "setting_lost", "settings_lost", "lost", "place")
MAX_TODO = 30


def _todo(notes: Any) -> list[dict]:
    """Nur bekannte Felder und Texte, begrenzt – beim Merken und beim Lesen."""
    out = []
    for item in notes if isinstance(notes, list) else []:
        if not isinstance(item, dict) or item.get("code") not in TODO or not isinstance(item.get("text"), str):
            continue
        entry: dict[str, Any] = {"code": item["code"], "text": _show(item["text"], 500)}
        name, value, more = item.get("name"), item.get("value"), item.get("values")
        if name in ENV_ONLY and isinstance(value, str):
            entry["name"], entry["value"] = name, _show(value, 200)
        if isinstance(more, dict):
            entry["values"] = {str(k)[:20]: v if type(v) is int else _show(v, 200) for k, v in list(more.items())[:5]}
        out.append(entry)
    return out[:MAX_TODO]


def _marker_path() -> str:
    return os.path.join(settings.DATA_DIR, MARKER)


def _write_marker(marker: dict) -> None:
    _write_file(_marker_path(), json.dumps(marker).encode("utf-8"))


def _read_marker() -> dict | None:
    try:
        with open(_marker_path(), encoding="utf-8") as handle:
            data = json.loads(handle.read(65536))
        address = str(data.get("address") or "")
        return {"t": float(data["t"]), "address": address if _HOST_RE.fullmatch(address) else "",
                "nts": data.get("nts") if data.get("nts") in ("open", "done") else None,
                "number": nts_public(data)["number"], "days": data.get("days") if backup._real(data.get("days")) else None,
                # Was inzwischen in der Compose-Datei steht, ist erledigt.
                "todo": [item for item in _todo(data.get("todo")) if "name" not in item or not _env_here(item["name"], item["value"])]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def history_days() -> float:
    """So viele Tage Verlauf bleiben mindestens, solange die Karte steht: Fehlt HISTORY_DAYS noch in der Compose-Datei,
    löschte sonst schon der erste Neustart den mitgebrachten Rest."""
    if not finished():
        return 0.0
    return (_read_marker() or {}).get("days") or 0.0


def finished() -> bool:
    """Steht die Karte „Umzug fertig“ noch an? Für GET /api/status, darum nur ein Blick auf die Datei."""
    return os.path.exists(_marker_path())


def _facts() -> dict:
    """Welche Schritte die Karte braucht: Kanäle zum Testen, Einträge mit der alten Adresse, NTS-Name als IP."""
    def count(table: str) -> int:
        return _quietly("Karte unvollständig", lambda: store.query(f"SELECT COUNT(*) FROM {table}")[0][0]) or 0
    cfg = settings.values()
    own = cfg.get("nts_server_enable") and settings.nts_cert_source(cfg)["source"] == "own"
    return {"channels": count("notify_channels"), "linked": count("ping_checks") + count("federation_peers") > 0,
            "keep_address": bool(own and netguard.parse(str(cfg.get("nts_server_name") or "")))}


def state() -> dict:
    """Für GET /api/move: Karte „Umzug fertig“ und ob das NTS-Zertifikat noch fehlt."""
    cleanup()
    marker = _read_marker()
    if marker:
        marker.update(_facts())
    return {"done": marker, "nts_open": bool(marker and marker["nts"] == "open" and os.path.exists(_nts_path()))}


def close() -> None:
    """„Erledigt“: Merker und Kasten löschen."""
    for path in (_marker_path(), _nts_path()):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)


# ===========================================================================
# Schnittstelle zur NTS-Stelle (root-Teil im Container: ntsumzug.py)
# ===========================================================================
#
# Das Dashboard sieht den Schlüssel der Stelle nie offen. Es gibt nur einen versiegelten Kasten weiter
# (umzugbox.NTS_MAGIC); den Code dazu zeigt allein das Container-Log des alten Geräts.
#
# Altes Gerät:  Anforderung „umzug-aus“ → root schreibt RUN_DIR/nts-umzug.json:
#               {"number": "1DB1", "name": …, "not_after": …, "box": Base64}
#               Den Code dazu schreibt root nur ins Container-Log, nicht in den Mitschnitt des Dashboards.
# Neues Gerät:  Anforderung „umzug-ein“ → root öffnet RUN_DIR/nts-umzug.sock (Unix, ein Aufruf). Das Dashboard
#               schickt eine Zeile JSON {"code": …, "box": Base64} und bekommt eine Zeile {"ok": true|false}.

NTS_OUT, NTS_IN = "umzug-aus", "umzug-ein"
NTS_FILE, NTS_SOCKET, NTS_KEPT = "nts-umzug.json", "nts-umzug.sock", "umzug-nts.box"
NTS_OUT_SECONDS, NTS_IN_SECONDS = 15.0, 20.0
NTS_REQUEST_SECONDS = 5.0
NTS_KEEP_SECONDS = 7 * 86400.0
_NUMBER_RE = re.compile(r"[0-9A-Z]{4}")


def _run_dir() -> str:
    return os.environ.get("NTPGUI_RUN_DIR", "/run/ntp-gui")


def _nts_path() -> str:
    return os.path.join(settings.DATA_DIR, NTS_KEPT)


def nts_active(cfg: dict) -> bool:
    """Hat dieses Gerät eine eigene Stelle, die mit umziehen muss? Eine kaputte oder verschwundene zählt nicht:
    Sie ließe sich nie einpacken, und der ganze Umzug hinge daran."""
    import chrony
    import confgen
    return bool(cfg.get("nts_server_enable") and settings.nts_cert_source(cfg)["source"] == "own"
                and os.path.exists(os.path.join(_run_dir(), "ntp-gui-ca.crt")) and not os.path.isfile(confgen.CUSTOM_CHRONY)
                and chrony.nts_own_status(cfg)["reason"] not in ("ca_untrusted", "ca_missing", "ca_broken"))


def nts_public(raw: Any) -> dict:
    """Nummer, Name und Ablauf zur Anzeige – nie der Kasten."""
    raw = raw if isinstance(raw, dict) else {}
    number = raw.get("number")
    return {"number": number if isinstance(number, str) and _NUMBER_RE.fullmatch(number) else "",
            "name": _show(raw.get("name") or "", 253),
            "not_after": raw.get("not_after") if backup._real(raw.get("not_after")) else None}


def _nts_offer() -> dict | None:
    try:
        with open(os.path.join(_run_dir(), NTS_FILE), encoding="utf-8") as handle:
            data = json.loads(handle.read(2 * umzugbox.MAX_NTS))
        box = base64.b64decode(data["box"], validate=True)
        shown = nts_public(data)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {**shown, "box": box} if shown["number"] and 0 < len(box) <= umzugbox.MAX_NTS else None


def nts_request_box(request: Callable[[str], bool], timeout: float = NTS_OUT_SECONDS) -> dict:
    """Altes Gerät: einen neuen Kasten anfordern. Kommt keiner, gibt es keine Datei ohne Stelle, sondern einen Fehler."""
    old = _nts_offer()
    until = time.monotonic() + timeout
    asked = False
    while time.monotonic() < until:
        asked = asked or request(NTS_OUT)
        found = _nts_offer() if asked else None
        if found and (old is None or found["number"] != old["number"]):
            return found
        time.sleep(0.1)
    raise MoveError("nts", "Das NTS-Zertifikat ließ sich nicht einpacken. Versuch es noch einmal.")


def nts_check_code(code: Any, box: bytes) -> str:
    """Passt der Code zum Kasten? Öffnet ihn nicht."""
    if code in (None, ""):
        raise MoveError("code_missing", "Gib den Code ein, oder mach ohne Zertifikat weiter.")
    try:
        umzugbox.check_small(code, umzugbox.NTS_MAGIC, box)
        return umzugbox.clean_secret(code)
    except umzugbox.BoxError:
        raise MoveError("code", "Der Code passt nicht. Nichts wurde geändert.") from None


def nts_keep(box: bytes | None) -> None:
    """Kasten verschlüsselt für „Noch einmal“ aufheben – oder einen alten löschen."""
    if box:
        _write_file(_nts_path(), box)
    else:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(_nts_path())


def nts_cleanup(now: float | None = None) -> None:
    now = time.time() if now is None else now
    with contextlib.suppress(OSError):
        kept = os.stat(_nts_path()).st_mtime
        if now - kept <= NTS_KEEP_SECONDS:
            return
        if kept < os.stat(os.path.abspath(__file__)).st_mtime:
            # Älter als das Programm: Die Uhr war beim Umzug noch nicht gestellt. Die Woche beginnt jetzt.
            os.utime(_nts_path(), (now, now))
        else:
            os.unlink(_nts_path())


def nts_hand_over(code: str, box: bytes, request: Callable[[str], bool], timeout: float = NTS_IN_SECONDS) -> bool:
    """Neues Gerät: Kasten und Code an root geben. True, wenn die Stelle übernommen ist."""
    line = json.dumps({"code": code, "box": base64.b64encode(box).decode("ascii")}).encode("ascii") + b"\n"
    start = time.monotonic()
    while not request(NTS_IN):             # eine andere Anforderung liegt noch da, oder es gibt keinen Supervisor
        if time.monotonic() - start > min(timeout, NTS_REQUEST_SECONDS):
            return False
        time.sleep(0.1)
    until = time.monotonic() + timeout
    while (left := until - time.monotonic()) > 0:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(left)
            try:
                sock.connect(os.path.join(_run_dir(), NTS_SOCKET))
            except OSError:
                time.sleep(0.1)     # root hat den Socket noch nicht geöffnet
                continue
            try:
                sock.sendall(line)
                with sock.makefile("rb") as stream:
                    return json.loads(stream.readline(4096)).get("ok") is True
            except (OSError, ValueError, AttributeError):
                return False
    return False


def _hand_over(code: str, box: bytes, request: Callable[[str], bool] | None) -> str:
    """„done“ oder „open“ (dann bleibt der Kasten für „Noch einmal“)."""
    if not (request and _quietly("NTS-Stelle nicht übernommen", nts_hand_over, code, box, request)):
        return "open"
    _quietly("Kasten nicht gelöscht", nts_keep, None)
    marker = _read_marker()
    if marker:
        _quietly("Karte nicht gemerkt", _write_marker, {**marker, "nts": "done"})
    return "done"


def nts_again(code: Any, request: Callable[[str], bool]) -> str:
    """„Noch einmal“: den aufgehobenen Kasten mit neu eingegebenem Code übergeben."""
    if not _WORK.acquire(blocking=False):
        raise Busy()
    try:
        nts_cleanup()
        try:
            with open(_nts_path(), "rb") as handle:
                box = handle.read(umzugbox.MAX_NTS + 1)
        except OSError:
            raise MoveError("expired", "Das Zertifikat liegt hier nicht mehr. Spiel die Umzugsdatei noch einmal "
                                       "ein.") from None
        return _hand_over(nts_check_code(code, box), box, request)
    finally:
        _WORK.release()
