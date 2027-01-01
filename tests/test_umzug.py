"""Umzug auf ein neues Gerät: Rundreise mit allen Geheimnissen, nie die Position, Abbruch ohne Spuren, Rechte.

Testkoordinaten: München, Marienplatz (Beispielort des Datenschutz-Wächters).
"""

import base64
import contextlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402
import test_backup as tb  # noqa: E402

import apikeys  # noqa: E402
import apiv1  # noqa: E402
import authguard  # noqa: E402
import autocal  # noqa: E402
import backup  # noqa: E402
import clientinfo  # noqa: E402
import diagnostics  # noqa: E402
import events  # noqa: E402
import notify  # noqa: E402
import onboarding  # noqa: E402
import owndevices  # noqa: E402
import peers  # noqa: E402
import pingwatch  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import umzug  # noqa: E402
import umzugbox  # noqa: E402

VERSION = "1.22.0"
PASSWORD = "ABCDEFGHJK" * 2
CODE = "ABCDEFGHJKLMNPQRSTUV"
LAT, LON = "48.137154", "11.576124"
PLACE = f"{LAT}, {LON}"
PLACE_WORDS = (LAT, LON, "48.137", "11.576")
APP = Path(__file__).resolve().parents[1] / "app"
LOGIN = "umzug-passwort-77"
MQTT_PASSWORD = "broker-geheim-88"
PEER_KEY = "ntpg_" + "p" * 32
COMPOSE = {"WEB_USER": "anna", "WEB_PASSWORD": "compose-passwort-5", "NTP_SERVERS": "ptbtime1.ptb.de",
           "DNS_DOH": tb.DOH, "WEB_PORT": "8090", "EXTRA_CHRONY_CONF": "geheime zeile"}


def make_ca(name: str = "Broker", *more: str) -> str:
    """Ein echtes Zertifikat (openssl), davor Text und ein Schlüssel – beides darf nie mitkommen."""
    with tempfile.TemporaryDirectory(prefix="ntpgui-umzug-ca-") as tmp:
        key, cert = os.path.join(tmp, "k"), os.path.join(tmp, "c")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                        "-days", "30", "-subj", f"/CN={name}", *more], check=True, capture_output=True)
        return Path(cert).read_text() + "Notiz " + PLACE + "\n" + Path(key).read_text()


CA_FILE = make_ca()


class MoveCase(tb._DataDir, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ntpgui-umzug-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self.stop_dirs)
        self.addCleanup(self.drop)
        for module in (peers, owndevices, pingwatch):   # keine Abfragen ins Netz
            patch = mock.patch.object(module, "ensure_running", return_value=False)
            patch.start()
            self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ, {"NTPGUI_RUN_DIR": os.path.join(self.tmp, "run")})
        env.start()
        self.addCleanup(env.stop)
        for name in [n for n in COMPOSE if n in os.environ]:
            os.environ.pop(name)
        os.makedirs(os.environ["NTPGUI_RUN_DIR"])
        self.use_dir(os.path.join(self.tmp, "alt"))

    @staticmethod
    def drop():
        with umzug._LOCK:
            umzug._drop_state()

    # --- altes Gerät --------------------------------------------------------------
    def fill_old(self):
        """Ein Gerät mit allem, was eine normale Sicherung absichtlich weglässt."""
        self.token = tb.populate(time.time())["api_token"]
        Path(settings.DATA_DIR, "broker.pem").write_text(CA_FILE)
        settings.save({"mqtt_enable": True, "mqtt_url": "mqtts://broker.lan:8883", "mqtt_user": "zeit",
                       "mqtt_password": MQTT_PASSWORD, "mqtt_ca_file": "broker.pem",
                       "heartbeat_url": "https://hc.example.org/ping/abc-geheim"})
        settings.set_credentials("anna", LOGIN)
        peers.save_peer({"name": "Keller", "url": "http://192.168.1.30:8080", "key": PEER_KEY, "tolerance_ms": 2.5})
        with store.transaction() as conn:
            device = conn.execute("SELECT id FROM client_devices ORDER BY id").fetchone()[0]
        owndevices.save_device({"name": "NAS", "address": "192.168.1.20", "kind": "ntp"})
        store.execute("UPDATE own_devices SET device=?, mute=1", (device,))
        owndevices.save_config({"enabled": True, "server_ip": "192.0.2.77"})
        self.ping = pingwatch.save_check({"name": "Sicherungslauf", "interval_s": 3600, "grace_s": 600})
        notify.save_channel({"name": "Post", "type": "email", "secret": "mail-geheim", "email": {
            "host": "mail.lan", "security": "starttls", "from": "uhr@example.org", "to": ["anna@example.org"],
            "user": "uhr", "ca_file": "broker.pem"}})

    def old_login(self) -> dict | None:
        env = server.env_credentials()
        return {"user": env["user"], "password": env["password"]} if env["password"] else settings.stored_credentials()

    def export(self, nts: dict | None = None, box: bytes = b"") -> bytes:
        path = os.path.join(self.tmp, "sicherung.tar.gz")
        backup.create(path, VERSION, moving=True)
        meta = umzug.build(VERSION, self.old_login(), "192.0.2.10", nts)
        with open(path, "rb") as handle:
            _size, chunks = umzugbox.seal_move(PASSWORD, meta, box, handle, os.path.getsize(path))
            return b"".join(chunks)

    def content(self, blob: bytes) -> tuple[dict, dict[str, bytes]]:
        """Geöffnete Datei: umzug.json und die Teile der inneren Sicherung."""
        path = os.path.join(self.tmp, "offen")
        Path(path).write_bytes(blob)
        with umzugbox.open_move(PASSWORD, path) as opened:
            return json.loads(opened.meta), tb.BackupTestBase.unpacked(self, opened.backup.read())

    # --- neues Gerät --------------------------------------------------------------
    def staged(self, blob: bytes, has_login: bool = False) -> dict:
        token = umzug.upload(io.BytesIO(blob), len(blob))["token"]
        return umzug.open_file(token, PASSWORD, VERSION, has_login)

    def moved(self, blob: bytes, folder: str = "neu", **more) -> dict:
        self.use_dir(os.path.join(self.tmp, folder))
        self.opened = self.staged(blob)
        return umzug.apply(self.opened["token"], VERSION, False, **more)

    def assert_code(self, expected: str, action, /, *args, **kwargs) -> str:
        with self.assertRaises(umzug.MoveError) as caught:
            action(*args, **kwargs)
        self.assertEqual(caught.exception.code, expected, str(caught.exception))
        return str(caught.exception)

    @staticmethod
    def note_codes(preview: dict) -> list[str]:
        return [note["code"] for note in preview["notes"]]


def dump_all() -> dict:
    """Alle Tabellen mit allen Spalten – Ereignisse ohne ihre laufende Nummer (die vergibt jedes Einspielen neu)."""
    conn = store.connect()
    names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    columns = {"events": "t, kind, level, title, data, source"}
    return {name: sorted(map(repr, conn.execute(f'SELECT {columns.get(name, "*")} FROM "{name}"'))) for name in names
            if name not in ("notify_meta", "events_meta")}


class RoundTripTest(MoveCase):
    def test_everything_arrives(self):
        self.fill_old()
        old_peers, old_devices = peers.list_raw(), owndevices.list_raw()
        old_channels = {c["id"]: c for c in notify._load_all()}
        blob = self.export()
        result = self.moved(blob)
        self.assertTrue(result["ok"] and result["login"] and result["restart"])
        # Zugang und API-Schlüssel
        stored = settings.stored_credentials()
        self.assertEqual(stored["user"], "anna")
        self.assertTrue(settings.verify_password(LOGIN, stored["hash"]))
        self.assertEqual(apikeys.verify(self.token)["scope"], "admin")
        # Einstellungen samt Geheimnissen
        values = settings.values()
        self.assertEqual(values["dns_doh"], [tb.DOH])
        self.assertEqual(values["mqtt_password"], MQTT_PASSWORD)
        self.assertEqual(values["heartbeat_url"], "https://hc.example.org/ping/abc-geheim")
        self.assertEqual(values["web_title"], "Testuhr Keller")
        # Das Zertifikat des Brokers, ohne Schlüssel und Text
        self.assertEqual(values["mqtt_ca_file"], umzug.CA_NAME)
        ca = Path(settings.DATA_DIR, umzug.CA_NAME)
        self.assertEqual(ca.read_text().count("BEGIN"), 1)
        self.assertNotIn("Notiz", ca.read_text())
        self.assertEqual(ca.stat().st_mode & 0o777, 0o600)
        # Kanäle: Token, Thema, volle Adresse und an/aus
        new_channels = {c["id"]: c for c in notify._load_all()}
        self.assertEqual(set(new_channels), set(old_channels))
        for ident, channel in new_channels.items():
            for key in ("name", "type", "enabled", "url", "secret", "min_level", "kinds", "debounce_min", "resolved"):
                self.assertEqual(channel[key], old_channels[ident][key], key)
            if channel["type"] == "email":
                self.assertEqual(json.loads(channel["topic"])["ca_file"], umzug.CA_NAME)
            else:
                self.assertEqual(channel["topic"], old_channels[ident]["topic"])
        # Meine Server, eigene Geräte (samt Verknüpfung), Lebenszeichen
        self.assertEqual(peers.list_raw(), old_peers)
        self.assertEqual(owndevices.list_raw(), old_devices)
        self.assertTrue(old_devices[0]["device"])
        self.assertTrue(owndevices.enabled())
        self.assertEqual(owndevices.server_ip(), "")            # die Adresse des alten Geräts gibt es hier nicht
        self.assertEqual(pingwatch.handle(self.ping["path"])[0], 200)
        self.assertEqual(store.query("SELECT state, reboots FROM ping_checks"), [("waiting", 0)])
        # Merker und Assistent
        self.assertEqual(umzug.state()["done"]["address"], "192.0.2.10")
        self.assertTrue(onboarding.state()["done"])
        # Die Karte „Umzug fertig“ kennt offene Punkte und die nötigen Schritte.
        done = umzug.state()["done"]
        self.assertTrue(umzug.finished())
        self.assertEqual((done["channels"], done["linked"], done["keep_address"]), (len(old_channels), True, False))
        codes = {item["code"] for item in done["todo"]}
        self.assertEqual(codes, set(self.note_codes(self.opened["preview"])) & set(umzug.TODO))
        self.assertIn("server_ip", codes)
        umzug.close()
        self.assertFalse(umzug.finished())
        self.assertEqual(umzug.state(), {"done": None, "nts_open": False})

    def test_network_gps_moves_without_old_server_address(self):
        """GPS im Netz kommt samt Zeitquelle mit; die Adresse des alten Servers nur, wenn es sie hier gibt."""
        import netgps
        self.fill_old()
        def values():
            return {key: entry["value"] for key, entry in settings.effective().items()}

        settings.save(netgps.adopt(values(), "192.168.1.40", "chrony", "wlan", server="192.168.1.10"))
        old = values()
        blob = self.export()
        for here in (False, True):
            with self.subTest(here=here), mock.patch.object(umzug, "address_here", lambda _text, here=here: here):
                self.use_dir(os.path.join(self.tmp, f"neu-{here}"))
                umzug._ensure_tables()
                opened = self.staged(blob)
                self.assertEqual("netgps" in self.note_codes(opened["preview"]), not here)
                umzug.apply(opened["token"], VERSION, False)
                new = values()
                self.assertEqual(new["ntp_sources"], old["ntp_sources"])
                self.assertEqual(new[netgps.KEY], [{"address": "192.168.1.40", "kind": "chrony", "link": "wlan",
                                                    **({"server": "192.168.1.10"} if here else {})}])

    def test_preview_names_without_secrets(self):
        self.fill_old()
        blob = self.export()
        self.use_dir(os.path.join(self.tmp, "neu"))
        umzug._ensure_tables()
        before = dump_all()
        opened = self.staged(blob)
        preview = opened["preview"]
        self.assertEqual(preview["counts"], {**preview["counts"], "channels": 5, "api_keys": 1, "peers": 1,
                                             "own_devices": 1, "pings": 1, "devices": 3})
        self.assertEqual((preview["login"], preview["title"], preview["app"]), ("anna", "Testuhr Keller", VERSION))
        self.assertIn({"name": "Handy", "type": notify.TYPE_LABELS["ntfy"], "host": "ntfy.sh", "enabled": True},
                      preview["channels"])
        self.assertIn("server_ip", self.note_codes(preview))
        text = json.dumps(opened, ensure_ascii=False)
        for secret in (*tb.TOKENS, LOGIN, MQTT_PASSWORD, PEER_KEY, "abc-geheim", "mail-geheim", "$", "nie in der Sicherung"):
            self.assertNotIn(secret, text)
        after = dump_all()
        self.assertEqual({k: after[k] for k in before if k in after}, before)   # die Vorschau ändert nichts
        self.assertFalse(os.path.exists(settings.SETTINGS_FILE))

    def test_values_from_compose_become_stored(self):
        with mock.patch.dict(os.environ, COMPOSE):
            settings.save({"web_title": "Alt"})
            blob = self.export()
            meta, _parts = self.content(blob)
        self.assertEqual(meta["settings"]["dns_doh"], {"value": [tb.DOH], "source": "env"})
        self.assertNotIn("geheime zeile", json.dumps(meta))
        self.assertNotIn(COMPOSE["WEB_PASSWORD"], json.dumps(meta))
        with mock.patch.dict(os.environ, {"NTP_SERVERS": "ptbtime2.ptb.de"}):
            self.moved(blob)
            self.assertEqual([s["host"] for s in settings.values()["ntp_sources"]], ["ptbtime1.ptb.de"])
            self.assertTrue(settings.verify_password(COMPOSE["WEB_PASSWORD"], settings.stored_credentials()["hash"]))
        notes = {n["code"]: n["text"] for n in self.opened["preview"]["notes"]}
        self.assertIn("vom alten Gerät", notes["compose"])
        self.assertEqual(notes["env_only"], "WEB_PORT war 8090, hier 8080. Das änderst du nur in der Compose-Datei.")
        self.assertIn("EXTRA_CHRONY_CONF", notes["extra"])

    def test_history_is_kept_until_the_card_is_closed(self):
        """HISTORY_DAYS gibt es nur in der Compose-Datei: Ohne sie löschte der erste Neustart den mitgebrachten Verlauf."""
        import history
        now = time.time()
        def device() -> "history.History":
            return history.History(None, os.path.join(settings.DATA_DIR, "history.json.gz"))
        with mock.patch.dict(os.environ, {"HISTORY_DAYS": "365"}):
            hist = device()
            for t in range(int(now) - 100 * 86400, int(now), 7200):
                hist.add({"t": t, "offset": 1e-6})
            self.assertTrue(hist._flush())
            blob = self.export()
        self.moved(blob)
        note = next(n for n in self.opened["preview"]["notes"] if n["code"] == "history_days")
        self.assertIn("nur 30 Tage", note["text"])
        self.assertEqual((note["name"], note["value"]), ("HISTORY_DAYS", "365"))
        self.assertEqual(umzug.history_days(), 365)

        def restart() -> int:
            hist = device()
            hist.keep_days = umzug.history_days
            hist.add({"t": int(time.time()), "offset": 1e-6})
            self.assertTrue(hist._flush())
            return store.query("SELECT count(*) FROM samples WHERE t < ?", (now - 50 * 86400,))[0][0]
        kept = restart()
        self.assertGreater(kept, 500)
        self.assertIn("history_days", [item["code"] for item in umzug.state()["done"]["todo"]])
        with mock.patch.dict(os.environ, {"HISTORY_DAYS": "365"}):      # nachgetragen: erledigt
            self.assertNotIn("history_days", [item["code"] for item in umzug.state()["done"]["todo"]])
        umzug.close()
        self.assertEqual((umzug.history_days(), restart()), (0.0, 0))

    def test_every_variable_of_the_manual_is_decided(self):
        """Jede Umgebungsvariable aus dem Handbuch ist Einstellung, wird in der Vorschau genannt oder steht hier."""
        elsewhere = {"WEB_USER", "WEB_PASSWORD", "WEB_PASSWORD_FILE",      # der Login zieht eigens um
                     "SYS_TIME",                                           # nur für docker compose
                     "NTPGUI_DATA_DIR", "NTPGUI_RUN_DIR"}
        fields = {name for field in settings.FIELDS.values() for name in ([field["env"]] if isinstance(field["env"], str)
                                                                         else field["env"] or ())}
        docs = APP.parent / "docs" / "handbuch" / "einstellungen.md"
        names = set(re.findall(r"^\| `([A-Z][A-Z0-9_]+)`", docs.read_text(encoding="utf-8"), re.M))
        self.assertGreater(len(names), 40)
        self.assertEqual(names - fields - set(umzug.ENV_ONLY) - elsewhere - {"NTP_SERVERS", "NTP_POOLS", "NTP_PEERS", "NTP_NTS_SERVERS"}, set())

    def test_compose_only_values_are_named_once(self):
        old = {"WEB_ALLOWED_HOSTS": "zeit.example.org", "TZ": "Europe/Berlin", "MAXUPDATESKEW": "50", "WEB_ACCESS_LOG": "false"}
        with mock.patch.dict(os.environ, old):
            blob = self.export()
            meta, _parts = self.content(blob)
        self.assertNotIn("Europe/Berlin", json.dumps(meta))       # die Zeitzone verrät die Region
        os.environ.pop("TZ", None)
        self.moved(blob)
        texts = [n["text"] for n in self.opened["preview"]["notes"]]
        self.assertIn("WEB_ALLOWED_HOSTS war zeit.example.org, hier nicht gesetzt. Das änderst du nur in der Compose-Datei.", texts)
        self.assertIn("MAXUPDATESKEW war 50, hier 100.0. Das änderst du nur in der Compose-Datei.", texts)
        self.assertIn("Übertrag TZ von Hand.", texts)
        self.assertNotIn("WEB_ACCESS_LOG", " ".join(texts))       # entspricht dem Standard

    def test_all_named_devices_are_counted(self):
        for n in range(40):
            clientinfo.set_meta(f"192.168.1.{n + 10}", f"Gerät {n}")
        blob = self.export()
        self.use_dir(os.path.join(self.tmp, "neu"))
        self.assertEqual(self.staged(blob)["preview"]["counts"]["devices"], 40)

    def test_preview_shows_readable_values(self):
        settings.save({"ntp_sources": [{"type": "server", "host": "192.0.2.1", "prefer": True},
                                       {"type": "server", "host": "nts.example.org", "nts": True}], "dns_mode": "dot",
                       "dns_dot": ["dns.example.org"]})
        blob = self.export()
        self.use_dir(os.path.join(self.tmp, "neu"))
        rows = {row["label"]: row for row in self.staged(blob)["preview"]["security"]}
        self.assertEqual(rows[backup._label("ntp_sources")]["after"], "192.0.2.1 (bevorzugt), nts.example.org (NTS)")
        self.assertNotIn("{", json.dumps([[r["before"], r["after"]] for r in rows.values()])[1:])
        self.assertNotEqual(rows[backup._label("dns_mode")]["after"], "dot")

    def test_same_compose_value_is_not_stored(self):
        with mock.patch.dict(os.environ, {"NTP_SERVERS": "ptbtime1.ptb.de"}):
            blob = self.export()
            self.moved(blob)
            self.assertNotIn("ntp_sources", settings.saved_values())

    def test_weak_compose_password_is_not_taken(self):
        with mock.patch.dict(os.environ, {"WEB_PASSWORD": "admin", "WEB_USER": "admin"}):
            blob = self.export()
        self.assertFalse(self.moved(blob)["login"])
        self.assertIn("login_weak", self.note_codes(self.opened["preview"]))
        self.assertIsNone(settings.stored_credentials())

    def test_existing_login_stays(self):
        self.fill_old()
        blob = self.export()
        self.use_dir(os.path.join(self.tmp, "neu"))
        settings.set_credentials("berta", "eigenes-passwort-9")
        opened = self.staged(blob, has_login=True)
        self.assertIn("login_here", self.note_codes(opened["preview"]))
        # Auch wenn der Zugang erst nach der Prüfung entstand, gilt er weiter.
        umzug.apply(opened["token"], VERSION, False)
        self.assertEqual(settings.stored_credentials()["user"], "berta")

    def test_replaces_what_was_here(self):
        self.fill_old()
        blob = self.export()
        self.use_dir(os.path.join(self.tmp, "neu"))
        _ident, own_key = apikeys.create("Hier", "admin")
        self.assertTrue(apikeys.verify(own_key))
        settings.save({"dns_dot": ["abc.dns.example.org"]})
        umzug.apply(self.staged(blob)["token"], VERSION, False)
        self.assertIsNone(apikeys.verify(own_key))
        self.assertNotIn("dns_dot", settings.saved_values())

    def test_address_only_when_it_exists_here(self):
        settings.save({"bind_address": "192.0.2.78"})
        self.moved(self.export())
        self.assertEqual(settings.values()["bind_address"], "")
        self.assertIn("address", self.note_codes(self.opened["preview"]))
        self.use_dir(os.path.join(self.tmp, "alt2"))
        settings.save({"bind_address": "127.0.0.1"})
        self.moved(self.export(), "neu2")
        self.assertEqual(settings.values()["bind_address"], "127.0.0.1")

    def test_missing_hardware_is_named_but_kept(self):
        settings.save({"gps_enable": True, "gps_device": "/dev/ttyGIBTESNICHT", "ptp_enable": True,
                       "ptp_interface": "ethfehlt0", "nts_server_enable": True, "nts_server_cert": "/certs/a.pem",
                       "nts_server_key": "/certs/a.key", "autopilot_mode": "auto"})
        self.moved(self.export())
        codes = self.note_codes(self.opened["preview"])
        for code in ("gps", "ptp", "certs", "autopilot"):
            self.assertEqual(codes.count(code), 1, (code, codes))
        self.assertEqual(settings.values()["gps_device"], "/dev/ttyGIBTESNICHT")
        self.assertEqual(settings.values()["autopilot_mode"], "suggest")

    def test_missing_authority_is_named(self):
        """Fehlt die eigene Stelle in der Datei (sie war kaputt), sagt es die Vorschau. Mit Kasten bleibt sie still."""
        settings.save({"nts_own_ca": True, "nts_server_enable": True, "nts_server_name": "zeit.example.org"})
        without = self.export()
        box = umzugbox.seal_small(CODE, umzugbox.NTS_MAGIC, b"stelle")
        with_box = self.export({"number": "1DB1", "name": "zeit.example.org", "not_after": 2e9}, box)
        self.use_dir(os.path.join(self.tmp, "neu"))
        self.assertEqual(self.note_codes(self.staged(without)["preview"]).count("nts"), 1)
        self.assertNotIn("nts", self.note_codes(self.staged(with_box)["preview"]))

    def test_bad_entries_are_left_out_and_counted(self):
        self.fill_old()
        path = os.path.join(self.tmp, "s.tar.gz")
        backup.create(path, VERSION)
        meta = json.loads(umzug.build(VERSION, None))
        good = meta["api_keys"][0]
        meta["api_keys"] = [good, dict(good), dict(good, id="x"), dict(good, id="ABCDEFGH", hash="sha256$kurz"),
                            dict(good, id="ABCDEFGI", scope="root"), "text", dict(good, id="ABCDEFGJ", created="heute")]
        meta["peers"][0]["url"] = "ftp://192.168.1.30"
        meta["own_devices"][0]["slot"] = 9999
        meta["pings"][0]["token_hash"] = "kein hash"
        meta["channels"][0]["type"] = "rauchzeichen"
        meta["settings"]["gibt_es_nicht"] = {"value": 1, "source": "env"}
        raw = json.dumps(meta).encode()
        with open(path, "rb") as handle:
            blob = b"".join(umzugbox.seal_move(PASSWORD, raw, b"", handle, os.path.getsize(path))[1])
        self.use_dir(os.path.join(self.tmp, "neu"))
        preview = self.staged(blob)["preview"]
        lost = {n["values"]["what"]: n["values"]["count"] for n in preview["notes"] if n["code"] == "lost"}
        self.assertEqual(lost, {"api_keys": 6, "peers": 1, "own_devices": 1, "pings": 1, "channels": 1})
        self.assertIn("1 Kanal passte nicht und fehlt.", [n["text"] for n in preview["notes"]])
        self.assertIn("setting_lost", self.note_codes(preview))


class OpenTest(MoveCase):
    def setUp(self):
        super().setUp()
        settings.save({"web_title": "Alt"})
        self.blob = self.export()
        self.use_dir(os.path.join(self.tmp, "neu"))

    def test_wrong_password_keeps_the_upload(self):
        token = umzug.upload(io.BytesIO(self.blob), len(self.blob))["token"]
        text = self.assert_code("wrong", umzug.open_file, token, CODE, VERSION, False)
        self.assertNotIn(CODE, text)
        self.assert_code("secret", umzug.open_file, token, "kurz", VERSION, False)
        self.assertEqual(len(os.listdir(umzug.folder())), 1)
        self.assertEqual(os.stat(umzug.folder()).st_mode & 0o777, 0o700)
        umzug.open_file(token, PASSWORD, VERSION, False)
        self.assertEqual(os.listdir(umzug.folder()), [])        # nach dem Öffnen ist der Upload weg

    def test_wrong_files_are_named_at_once(self):
        gz = Path(self.tmp, "sicherung.tar.gz").read_bytes()
        for data, code in ((gz, "backup"), (b"x" * 500, "foreign"), (b"NTPGUI-UMZUG\x02" + b"\0" * 99, "newer")):
            stream = io.BytesIO(data)
            self.assert_code(code, umzug.upload, stream, len(data))
            self.assertEqual(stream.read(), b"")                # ganz gelesen, sonst sähe der Browser keinen Grund
        self.assert_code("incomplete", umzug.upload, io.BytesIO(self.blob[:-9]), len(self.blob))
        self.assert_code("size", umzug.upload, io.BytesIO(b""), umzug.MAX_FILE + 1)
        self.assertEqual(os.listdir(umzug.folder()), [])

    def test_no_space(self):
        with mock.patch.object(backup.shutil, "disk_usage", return_value=mock.Mock(free=1000)):
            self.assert_code("space", umzug.upload, io.BytesIO(self.blob), len(self.blob))
        token = umzug.upload(io.BytesIO(self.blob), len(self.blob))["token"]
        with mock.patch.object(backup.shutil, "disk_usage", return_value=mock.Mock(free=1000)):
            self.assert_code("space", umzug.open_file, token, PASSWORD, VERSION, False)

    def test_expired_and_cancelled(self):
        opened = self.staged(self.blob)
        with mock.patch.object(umzug.time, "monotonic", return_value=time.monotonic() + umzug.TTL + 1):
            self.assert_code("expired", umzug.apply, opened["token"], VERSION, False)
        opened = self.staged(self.blob)
        umzug.cancel(opened["token"])
        self.assertEqual((umzug._STATE, backup._PENDING), ({}, {}))
        for token in (opened["token"], None, "x", "../../etc/passwd"):
            self.assert_code("expired", umzug.apply, token, VERSION, False)
            self.assert_code("expired", umzug.open_file, token, PASSWORD, VERSION, False)

    def test_only_one_at_a_time(self):
        token = umzug.upload(io.BytesIO(self.blob), len(self.blob))["token"]
        with umzug._WORK:
            self.assert_code("busy", umzug.open_file, token, PASSWORD, VERSION, False)
            self.assert_code("busy", umzug.apply, token, VERSION, False)
        with umzug._UPLOAD:
            self.assert_code("busy", umzug.upload, io.BytesIO(self.blob), len(self.blob))

    def test_newer_version(self):
        for field in ("v", "schema", "dump"):
            meta = json.loads(umzug.build("1.99.0", None))
            meta[field] += 1
            size = os.path.getsize(os.path.join(self.tmp, "sicherung.tar.gz"))
            with open(os.path.join(self.tmp, "sicherung.tar.gz"), "rb") as handle:
                blob = b"".join(umzugbox.seal_move(PASSWORD, json.dumps(meta).encode(), b"", handle, size)[1])
            text = self.assert_code("newer", self.staged, blob)
            self.assertEqual(text, "Die Datei kommt aus 1.99.0, hier läuft 1.22.0. Aktualisiere zuerst dieses Gerät.")

    def test_nothing_stays_after_the_time_limit(self):
        """Auch ohne weitere Anfrage: Der Takt der nächtlichen Sicherung räumt auf."""
        def tick():
            stop = mock.Mock()
            stop.is_set.side_effect = [False, True]
            stop.wait.side_effect = [False, True, True]
            backup.nightly_runner(lambda: {}, stop=stop)
        umzug.upload(io.BytesIO(self.blob), len(self.blob))
        with mock.patch.object(umzug.time, "monotonic", return_value=time.monotonic() + umzug.TTL + 1):
            tick()
        self.assertEqual(os.listdir(umzug.folder()), [])
        self.staged(self.blob)
        tick()
        self.assertIn("data", umzug._STATE)           # noch nicht abgelaufen
        with mock.patch.object(umzug.time, "monotonic", return_value=time.monotonic() + umzug.TTL + 1):
            tick()
        self.assertEqual(umzug._STATE, {})

    def sealed(self, change) -> bytes:
        meta = json.loads(umzug.build(VERSION, None))
        raw = change(meta) or json.dumps(meta).encode()
        path = os.path.join(self.tmp, "sicherung.tar.gz")
        with open(path, "rb") as handle:
            return b"".join(umzugbox.seal_move(PASSWORD, raw, b"", handle, os.path.getsize(path))[1])

    def test_forged_content_never_crashes(self):
        deep = "[" * 200_000
        channel = {"id": 1, "name": "A", "type": "ntfy", "url": "https://ntfy.sh", "topic": "x", "secret": "", "enabled": 1,
                   "min_level": "warn", "kinds": deep, "debounce_min": 5, "resolved": 1, "created": 1.0}
        with contextlib.redirect_stdout(io.StringIO()):
            preview = self.staged(self.sealed(lambda meta: meta.update(channels=[channel])))["preview"]
            self.assertIn("lost", self.note_codes(preview))
            self.assert_code("foreign", self.staged, self.sealed(lambda meta: meta.update(title="\ud800")))
            many = [{"name": "WEB_PORT", "value": str(n)} for n in range(50_000)]
            unknown = {f"fremd{n}": {"value": 1, "source": "env"} for n in range(5000)}
            opened = self.staged(self.sealed(lambda meta: meta.update(env_only=many, settings=unknown)))
            self.assertLess(len(json.dumps(opened)), 40_000)
            with mock.patch.object(umzug.Move, "preview", side_effect=RuntimeError("unerwartet")):
                self.assert_code("invalid", self.staged, self.blob)
        self.assertEqual((umzug._STATE, backup._PENDING), ({}, {}))

    def test_broken_inner_backup_is_said_plainly(self):
        path = os.path.join(self.tmp, "sicherung.tar.gz")
        Path(path).write_bytes(Path(path).read_bytes()[:-200])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            text = self.assert_code("invalid", self.staged, self.sealed(lambda _meta: None))
        self.assertEqual(text, "Die Datei ist unvollständig. Nichts wurde geändert. Lade auf dem alten Gerät eine neue herunter.")
        self.assertIn("[umzug] Datei abgelehnt", out.getvalue())

    def test_leftovers_go_at_start(self):
        umzug.upload(io.BytesIO(self.blob), len(self.blob))
        Path(umzug.folder(), "rest").write_text("x")
        umzug.cleanup(start=True)
        self.assertFalse(os.path.exists(umzug.folder()))


# Spalten mit Kennungen, Adressen, Netzen und festen Wörtern: Freien Text nimmt ntp-gui dort nie an.
FIXED = ("id", "ip", "key", "day", "device", "kind", "type", "state", "level", "source", "network", "expect", "mac", "how",
         "min_level", "kinds")


class PlaceTest(MoveCase):
    """Die Position ist nie dabei – auch nicht verschlüsselt."""

    def test_every_table_is_decided(self):
        found = set()
        for path in APP.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            found |= set(re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?(?:main\.)?([a-z][a-z0-9_]+)\s*\(", text))
        self.fill_old()
        found |= {row[0] for row in store.query("SELECT name FROM sqlite_master WHERE type='table' "
                                                "AND name NOT LIKE 'sqlite_%'")} - {"pos_test"}
        self.assertEqual(found - set(umzug.TABLES), set(), "Neue Tabelle: in umzug.TABLES auf ja oder nein setzen")
        self.assertEqual(set(umzug.TABLES.values()), {"backup", "umzug", "nein"})
        self.assertEqual(set(umzug.REPLACED) | {"notify_channels"},
                         {name for name, how in umzug.TABLES.items() if how == "umzug"})

    def test_coordinates_everywhere_stay_out(self):
        self.fill_old()
        settings.save({"web_title": f"Uhr {PLACE}", "ntp_sources": [{"type": "server", "host": "ptbtime1.ptb.de"}]})
        # In jede Textspalte jeder Tabelle, die mitkommt, und in alle übrigen Tabellen.
        texts = 0
        with store.transaction() as conn:
            for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                if table.startswith("sqlite_") or table == "schema_migrations":
                    continue
                for _cid, column, kind, *_rest in conn.execute(f'PRAGMA table_info("{table}")').fetchall():
                    if kind == "TEXT" and column not in FIXED:
                        with contextlib.suppress(sqlite3.IntegrityError):
                            conn.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE rowid = '
                                         f'(SELECT min(rowid) FROM "{table}")', (f"Ort {PLACE}",))
                            texts += 1
        self.assertGreater(texts, 25)
        settings.save({"mqtt_password": f"x{LAT},{LON}"})
        with mock.patch.dict(os.environ, {"WEB_BIND": PLACE}):
            meta, parts = self.content(self.export())
        whole = json.dumps(meta, ensure_ascii=False).encode() + b"".join(parts.values())
        for word in PLACE_WORDS:
            self.assertNotIn(word.encode(), whole)
        self.assertNotIn("mqtt_password", meta["settings"])
        self.assertIn(f"Einstellung „{backup._label('mqtt_password')}“", meta["dropped"])

    def test_functional_field_with_a_place_drops_the_entry(self):
        notify.save_channel({"name": "Bus", "type": "webhook", "url": f"https://hooks.example.org/{LAT},{LON}"})
        notify.save_channel({"name": "Gut", "type": "webhook", "url": "https://hooks.example.org/ok"})
        notify.save_channel({"name": f"Dach {PLACE}", "type": "webhook", "url": "https://hooks.example.org/dach"})
        meta, _parts = self.content(self.export())
        self.assertEqual(meta["dropped"], ["Kanal „Bus“"])
        names = [c["name"] for c in meta["channels"]]
        self.assertEqual(len(names), 2)
        self.assertIn("Dach [Position entfernt]", names)
        self.moved(self.export())
        self.assertIn("Kanal „Bus“ fehlt: Darin stand ein Ort.", [n["text"] for n in self.opened["preview"]["notes"]])

    FORMS = (f"https://api.example.org/wetter?lat={LAT}&lon={LON}", f"https://h.example.org/lat/{LAT}/lon/{LON}",
             f"https://h.example.org/?latitude%3D{LAT}%26longitude%3D{LON}", f"https://h.example.org/a/{LAT}/b/{LON}",
             f"https://h.example.org/{LAT}.{LON}", "https://h.example.org/N48-08-13.75_E11-34-34.0",
             "https://h.example.org/?lat=48&lng=11", f"https://h.example.org/{LAT.replace('.', '%2E')}/x/{LON}")

    def test_place_in_addresses_stays_out(self):
        for url in self.FORMS:
            with self.subTest(url=url):
                self.assertTrue(umzug._looks_like_place(url))
                notify.save_channel({"name": "Haken", "type": "webhook", "url": url})
                settings.save({"heartbeat_url": url})
                peers.save_peer({"name": "Dach", "url": "http://192.168.1.30:8080", "key": PEER_KEY})
                store.execute("UPDATE federation_peers SET url = ?", (url,))
                meta, parts = self.content(self.export())
                whole = json.dumps(meta).encode() + b"".join(parts.values())
                for word in ("48.137", "11.576", "N48-08", "lat=48", "%2E137154"):
                    self.assertNotIn(word.encode(), whole)
                self.assertEqual((meta["channels"], meta["peers"], "heartbeat_url" in meta["settings"]), ([], [], False))
                self.assertEqual(len(meta["dropped"]), 3, meta["dropped"])
                store.execute("DELETE FROM federation_peers")
                store.execute("DELETE FROM notify_channels")

    def test_place_in_login_names_and_certificates_stays_out(self):
        glued = f"{LAT}_{LON}"
        for name, more in ((f"Broker {PLACE}", ()), (f"Broker {glued}", ()),
                           ("Broker", ("-addext", f"subjectAltName=DNS:{LAT}-{LON}.example.org"))):
            with self.subTest(name=name, more=more):
                pem = make_ca(name, *more)
                self.assertTrue(umzug._cert_has_place(umzug.certificates(pem)))
        self.assertFalse(umzug._cert_has_place(umzug.certificates(CA_FILE)))
        Path(settings.DATA_DIR, f"{glued}.pem").write_text(pem)
        settings.save({"mqtt_enable": True, "mqtt_url": "mqtts://broker.lan:8883", "mqtt_ca_file": f"{glued}.pem"})
        settings.set_credentials(glued, LOGIN)
        notify.save_channel({"name": f"Dach {glued}", "type": "ntfy", "url": "https://ntfy.sh", "topic": "zeit"})
        nts = {"number": "1DB1", "name": f"{LAT}-{LON}.example.org", "not_after": 2e9}
        blob = self.export(nts)
        meta, parts = self.content(blob)
        whole = json.dumps(meta).encode() + b"".join(parts.values())
        for word in PLACE_WORDS:
            self.assertNotIn(word.encode(), whole)
        self.assertEqual((meta["login"], meta["nts"], meta["mqtt_ca"]), (None, None, {"name": umzug.CA_NAME, "pem": None}))
        self.assertEqual(sorted(meta["dropped"]), ["Login", "MQTT-Zertifikat", "NTS-Zertifikat"])
        self.moved(blob)
        self.assertIn("login_new", self.note_codes(self.opened["preview"]))
        self.assertIn("login_new", [item["code"] for item in umzug.state()["done"]["todo"]])

    def test_ordinary_values_are_no_place(self):
        for text in ("https://hooks.example.org/v1.23/a/2.34", "http://192.168.1.30:8080/198.51.100.7", "3.14159",
                     "https://ntfy.example.org/plate/7", "pool.ntp.org", "https://h.example.org/?platform=2&long=1",
                     ["198.51.100.0/24", "192.0.2.0/24"], "https://h.example.org/2026/12/28", "1.22.0-1.21.0"):
            self.assertFalse(umzug._looks_like_place(text), text)

    def test_random_secrets_are_no_place(self):
        for _ in range(3000):
            for text in (umzugbox.new_secret(), apikeys.PREFIX + base64.urlsafe_b64encode(os.urandom(24)).decode(),
                         "pbkdf2_sha256$600000$" + base64.b64encode(os.urandom(32)).decode(), os.urandom(32).hex()):
                self.assertFalse(umzug._looks_like_place(text), text)


class SecretsTest(MoveCase):
    def test_nothing_leaks(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.fill_old()
            blob = self.export()
            for secret in (*tb.TOKENS, MQTT_PASSWORD, PEER_KEY, "mail-geheim", "anna"):
                self.assertNotIn(secret.encode(), blob)
            self.use_dir(os.path.join(self.tmp, "neu"))
            token = umzug.upload(io.BytesIO(blob), len(blob))["token"]
            self.assert_code("wrong", umzug.open_file, token, CODE, VERSION, False)
            opened = umzug.open_file(token, PASSWORD, VERSION, False)
            # Zwischen Prüfen und Übernehmen liegt nichts Geheimes auf der Platte.
            for folder, _dirs, files in os.walk(settings.DATA_DIR):
                for name in files:
                    data = Path(folder, name).read_bytes()
                    for secret in (*tb.TOKENS[:3], MQTT_PASSWORD, PEER_KEY, PASSWORD, "mail-geheim"):
                        self.assertNotIn(secret.encode(), data, name)
            result = umzug.apply(opened["token"], VERSION, False)
        told = out.getvalue() + json.dumps(result) + repr(store.query("SELECT title, data FROM events"))
        for secret in (PASSWORD, CODE, *tb.TOKENS, LOGIN, MQTT_PASSWORD, PEER_KEY, "mail-geheim"):
            self.assertNotIn(secret, told)
        report = json.dumps(diagnostics.preview(settings.values(), {"include_clients": True}), default=str)
        self.assertGreater(len(report), 1000)
        for secret in (PASSWORD, LOGIN, MQTT_PASSWORD, PEER_KEY):
            self.assertNotIn(secret, report)

    def test_normal_backup_is_unchanged(self):
        self.fill_old()
        path = os.path.join(self.tmp, "normal.tar.gz")
        backup.create(path, VERSION)
        parts = tb.BackupTestBase.unpacked(self, Path(path).read_bytes())
        self.assertEqual(set(parts), set(backup.PARTS))
        whole = b"".join(parts.values())
        for secret in (*tb.TOKENS, LOGIN, MQTT_PASSWORD, PEER_KEY, "abc-geheim", "mail-geheim", "pbkdf2_sha256",
                       "sha256$", "Sicherungslauf"):
            self.assertNotIn(secret.encode(), whole)
        _meta, inner = self.content(self.export())
        self.assertEqual(set(inner), set(parts))
        self.assertEqual(inner[backup.SETTINGS_PART], parts[backup.SETTINGS_PART])

    def test_meta_has_fixed_fields_only(self):
        self.fill_old()
        meta = json.loads(umzug.build(VERSION, self.old_login()))
        self.assertEqual(set(meta), {"v", "app", "created", "title", "address", "schema", "dump", "settings", "env_only",
                                     "login", "channels", "api_keys", "peers", "own_devices", "pings", "own_meta",
                                     "mqtt_ca", "nts", "dropped"})
        for key, _table, fields, *_names in umzug._LISTS:
            for row in meta[key]:
                self.assertEqual(tuple(row), fields)
        self.assertNotIn("PRIVATE KEY", json.dumps(meta))


class AbortTest(MoveCase):
    """Scheitert der Umzug, gilt danach alles wie vorher – auch Zugang, Geheimnisse und Zertifikat."""

    def setUp(self):
        super().setUp()
        self.fill_old()
        self.blob = self.export()
        self.use_dir(os.path.join(self.tmp, "neu"))

    def fill_new(self):
        settings.save({"web_title": "Neu", "dns_doh": ["https://dns.example.org/neu/geheim"], "mqtt_password": "neu-geheim-1"})
        apikeys.create("Hier", "read")
        peers.save_peer({"name": "Dach", "url": "http://192.168.1.31:8080", "key": "ntpg_" + "q" * 32})
        owndevices.save_device({"name": "Drucker", "address": "192.168.1.99", "kind": "ntp"})
        owndevices.save_config({"enabled": True, "server_ip": "192.168.1.9"})
        pingwatch.save_check({"name": "Hier", "interval_s": 3600, "grace_s": 600})
        notify.save_channel({"name": "Hier", "type": "ntfy", "url": "https://ntfy.sh", "topic": "hier", "secret": "tk_hier"})
        Path(settings.DATA_DIR, umzug.CA_NAME).write_text("alte Fassung")
        autocal.save(autocal._empty())

    def files(self) -> dict[str, bytes | None]:
        names = ("settings.json", os.path.basename(autocal.path()), umzug.CA_NAME, umzug.MARKER, umzug.NTS_KEPT)
        return {n: Path(settings.DATA_DIR, n).read_bytes() if Path(settings.DATA_DIR, n).exists() else None for n in names}

    def assert_untouched(self, patch, word: str) -> None:
        token = self.staged(self.blob)["token"]
        umzug._ensure_tables()
        backup._ensure_live_tables()
        tables, files = dump_all(), self.files()
        with patch, contextlib.redirect_stdout(io.StringIO()):
            text = self.assert_code("apply", umzug.apply, token, VERSION, False)
        self.assertIn(word, text)
        self.assertEqual(self.files(), files)
        after = dump_all()
        self.assertEqual({k: v for k, v in after.items() if v != tables.get(k)}, {})
        self.assertEqual((umzug._STATE, backup._PENDING), ({}, {}))
        left = [n for n in os.listdir(settings.DATA_DIR) if n.startswith((".alt-", ".umzug-", ".settings-", ".autocal-"))]
        self.assertEqual(left, [])
        for name in os.listdir(settings.DATA_DIR):
            path = Path(settings.DATA_DIR, name)
            if path.is_file() and not name.startswith("ntp-gui.db"):
                self.assertNotIn(MQTT_PASSWORD.encode(), path.read_bytes(), name)

    def failing_commit(self):
        """Scheitert beim COMMIT, also nachdem alle Dateien eingesetzt sind."""
        real = store.connect

        class Conn:
            def __init__(self, conn):
                self._conn = conn

            def __getattr__(self, name):
                return getattr(self._conn, name)

            def execute(self, sql, *args):
                if sql == "COMMIT":
                    raise sqlite3.OperationalError("disk I/O error")
                return self._conn.execute(sql, *args)
        return mock.patch.object(backup.store, "connect", side_effect=lambda *a, **k: Conn(real(*a, **k)))

    def both(self, make_patch, word: str) -> None:
        self.assert_untouched(make_patch(), word)     # frisches Gerät ohne settings.json
        self.fill_new()
        self.assert_untouched(make_patch(), word)

    def test_before_the_swap(self):
        self.both(lambda: mock.patch.object(backup, "save_local", side_effect=OSError(28, "voll")), "Nichts wurde")
        self.assert_untouched(mock.patch.object(settings, "stage_replace", side_effect=OSError(28, "voll")),
                              "Nichts wurde geändert")

    def test_in_the_extra_tables(self):
        self.both(lambda: mock.patch.object(umzug, "_fill", side_effect=sqlite3.OperationalError("voll")),
                  "Nichts wurde geändert")

    def test_while_writing_files(self):
        self.both(lambda: mock.patch.object(umzug, "_write_file", side_effect=OSError(28, "voll")), "Nichts wurde geändert")
        self.fill_new()
        with mock.patch.object(settings, "commit_replace", side_effect=OSError(28, "voll")):
            self.assert_untouched(contextlib.nullcontext(), "Nichts wurde geändert")

    def test_at_the_commit(self):
        self.both(self.failing_commit, "Nichts wurde geändert")

    def test_after_the_commit(self):
        # Danach hilft nur Zurückspielen: Es muss auch Zugang, Geheimnisse und Zusatztabellen genau zurückbringen.
        def patch():
            real, calls = backup._on_commit, []

            def once(max_event):
                calls.append(1)
                if len(calls) == 1:
                    raise RuntimeError("nach dem COMMIT")
                return real(max_event)
            return mock.patch.object(backup, "_on_commit", side_effect=once)
        self.fill_new()
        self.assert_untouched(patch(), "wie vorher")

    def test_after_the_commit_on_a_fresh_device(self):
        autocal.save(autocal._empty())
        with mock.patch.object(backup, "_on_commit", side_effect=[RuntimeError("nach dem COMMIT"), None]):
            self.assert_untouched(contextlib.nullcontext(), "wie vorher")
        self.assertIsNone(settings.stored_credentials())

    def test_full_disk_during_the_way_back(self):
        """Kein Platz, weder für das COMMIT noch danach: Zurück geht es trotzdem ganz, nur durch Umbenennen."""
        self.fill_new()
        real, full = settings._write_private, []

        def write(*args):
            if full:
                raise OSError(28, "voll")
            return real(*args)
        conn = self.failing_commit()
        swap = backup._FileSwap.__call__

        def call(this):
            undo = swap(this)
            full.append(1)
            return undo
        with mock.patch.object(settings, "_write_private", side_effect=write), \
                mock.patch.object(umzug, "_write_file", side_effect=lambda path, data: write(path, data, ".umzug-")), \
                mock.patch.object(backup._FileSwap, "__call__", call):
            self.assert_untouched(conn, "Nichts wurde geändert")
        self.assertTrue(full)

    def test_one_stuck_file_does_not_stop_the_way_back(self):
        self.fill_new()
        cal, real = autocal.path(), os.replace

        def replace(src, dest):
            if dest == cal and backup.OLD_PREFIX in str(src):
                raise OSError(5, "E/A-Fehler")
            return real(src, dest)
        token = self.staged(self.blob)["token"]
        with self.failing_commit(), mock.patch.object(backup.os, "replace", side_effect=replace), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assert_code("apply", umzug.apply, token, VERSION, False)
        self.assertEqual(settings.values()["mqtt_password"], "neu-geheim-1")
        self.assertIsNone(settings.stored_credentials())
        self.assertEqual(Path(settings.DATA_DIR, umzug.CA_NAME).read_text(), "alte Fassung")

    def test_error_right_after_writing_the_settings(self):
        real = settings.commit_replace

        def late(staged):
            real(staged)
            raise MemoryError
        self.both(lambda: mock.patch.object(settings, "commit_replace", side_effect=late), "Nichts wurde geändert")
        self.fill_new()

    def killed(self, where: str) -> None:
        """Prozess ohne jedes Aufräumen beenden, wie bei einem Stromausfall – direkt vor oder direkt nach dem COMMIT."""
        store.close()
        pid = os.fork()
        if pid == 0:
            with contextlib.suppress(BaseException):
                sys.stdout = io.StringIO()
                token = self.staged(self.blob)["token"]
                if where == "vorher":
                    real = backup._FileSwap.__call__

                    def swap(this):
                        real(this)
                        os._exit(9)
                    backup._FileSwap.__call__ = swap
                else:
                    backup._on_commit = lambda *_a: os._exit(9)
                umzug.apply(token, VERSION, False)
            os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 9)
        settings._CACHE.update(mtime=None, data=None, error=None)

    def leftovers(self) -> list[str]:
        return [n for n in os.listdir(settings.DATA_DIR) if n.startswith((".alt-", ".umzug-", ".settings-", ".autocal-", ".austausch"))]

    def test_power_loss_before_the_commit(self):
        for fill in (False, True):
            with self.subTest(fill=fill):
                if fill:
                    self.fill_new()
                files = self.files()
                self.killed("vorher")
                self.assertEqual(settings.values()["mqtt_password"], MQTT_PASSWORD)     # so stünde es ohne recover() da
                self.assertTrue(self.leftovers())
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(backup.recover())
                self.assertEqual((self.files(), self.leftovers()), (files, []))
                self.assertIsNone(settings.stored_credentials())
                self.assertFalse(backup.recover())

    def test_power_loss_after_the_commit(self):
        self.fill_new()
        self.killed("nachher")
        self.assertFalse(backup.recover())
        self.assertEqual((settings.values()["mqtt_password"], self.leftovers()), (MQTT_PASSWORD, []))
        self.assertEqual(settings.stored_credentials()["user"], "anna")
        self.assertEqual(apikeys.verify(self.token)["scope"], "admin")

    def test_unreadable_database_decides_at_once(self):
        """Ist die Datenbank beim Start nicht lesbar, dreht kein späterer Start neuere Einstellungen zurück."""
        settings.save({"web_title": "Alt"})
        copy = backup._keep_old(settings.SETTINGS_FILE)
        Path(backup._swap_path()).write_text(json.dumps({"id": 77, "files": [["settings.json", os.path.basename(copy)]]}))
        with mock.patch.object(store, "query", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertFalse(backup.recover())
        self.assertFalse(os.path.exists(backup._swap_path()) or os.path.exists(copy))
        settings.save({"web_title": "Neuer"})
        self.assertFalse(backup.recover())
        self.assertEqual(settings.values()["web_title"], "Neuer")

    def test_network_gps_without_its_source_stays_out(self):
        """Fehlt die Zeitquelle, bleibt das Gerät nicht verborgen gespeichert; die Vorschau nennt nur die Adresse."""
        device = {"address": "192.168.1.40", "kind": "chrony", "link": "lan"}
        settings.replace_values({"netgps_devices": [device]})
        self.assertNotIn("netgps_devices", settings.saved_values())
        self.assertEqual(backup._fmt_value("netgps_devices", [device]), "192.168.1.40")

    def test_recover_never_stops_the_start(self):
        for text in ("kaputt", "[]", '{"id": 5}', '{"id": 5, "files": [["../../x", "/etc/passwd"]]}'):
            Path(settings.DATA_DIR, backup.SWAP_FILE).write_text(text)
            with contextlib.redirect_stdout(io.StringIO()):
                backup.recover()
        self.assertTrue(os.path.exists("/etc/passwd"))

    def test_error_after_success_does_not_look_like_a_failure(self):
        token = self.staged(self.blob)["token"]
        with mock.patch.object(umzug, "_write_marker", side_effect=OSError(28, "voll")), \
                mock.patch.object(onboarding, "action", side_effect=OSError(28, "voll")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(umzug.apply(token, VERSION, False)["ok"])


class NtsTest(MoveCase):
    """Schnittstelle zum root-Teil: nur Anforderung, versiegelter Kasten und Socket."""

    def setUp(self):
        super().setUp()
        settings.save({"web_title": "Alt"})
        self.box = umzugbox.seal_small(CODE, umzugbox.NTS_MAGIC, b"stelle")
        self.blob = self.export({"number": "1DB1", "name": "zeit.example.org", "not_after": 2e9}, self.box)
        self.run_dir = tempfile.mkdtemp(prefix="u", dir="/tmp")   # kurz: Ein Socket-Pfad hat höchstens 107 Zeichen
        self.addCleanup(shutil.rmtree, self.run_dir, True)
        os.environ["NTPGUI_RUN_DIR"] = self.run_dir               # MoveCase setzt die Umgebung danach zurück
        for name, value in (("NTS_IN_SECONDS", 0.3), ("NTS_REQUEST_SECONDS", 0.1)):
            patch = mock.patch.object(umzug, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def offer(self, number="1DB1"):
        Path(self.run_dir, umzug.NTS_FILE).write_text(json.dumps(
            {"number": number, "name": "zeit.example.org", "not_after": 2e9, "box": base64.b64encode(self.box).decode()}))

    def test_export_waits_for_a_new_number(self):
        self.offer("0AA0")
        asked = []

        def request(word):
            asked.append(word)
            if len(asked) == 2:
                self.offer("1DB1")
            return len(asked) == 2
        found = umzug.nts_request_box(request, timeout=5)
        self.assertEqual((found["number"], found["box"], asked), ("1DB1", self.box, ["umzug-aus"] * 2))
        self.assert_code("nts", umzug.nts_request_box, lambda _word: True, timeout=0.3)   # alte Nummer zählt nicht

    def test_wrong_code_changes_nothing(self):
        self.use_dir(os.path.join(self.tmp, "neu"))
        opened = self.staged(self.blob)
        self.assertEqual(opened["preview"]["nts"], {"number": "1DB1", "name": "zeit.example.org", "not_after": 2e9})
        self.assert_code("code_missing", umzug.apply, opened["token"], VERSION, False)
        text = self.assert_code("code", umzug.apply, opened["token"], VERSION, False, code=PASSWORD)
        self.assertNotIn(PASSWORD, text)
        self.assertFalse(os.path.exists(settings.SETTINGS_FILE))
        result = umzug.apply(opened["token"], VERSION, False, without_nts=True)
        self.assertNotIn("nts", result)
        self.assertFalse(umzug.state()["nts_open"])
        self.assertIn("nts_new", [item["code"] for item in umzug.state()["done"]["todo"]])
        umzug._write_marker({"t": 1.0, "todo": [{"code": "fremd", "text": "x"}, {"code": "gps", "text": 5}, "x",
                                                {"code": "gps", "text": "GPS fehlt", "value": "y"}]})
        self.assertEqual(umzug.state()["done"]["todo"], [{"code": "gps", "text": "GPS fehlt"}])

    def serve(self, answer: dict) -> list:
        got = []
        path = os.path.join(self.run_dir, umzug.NTS_SOCKET)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(path)
        listener.listen(1)

        def run():
            conn, _peer = listener.accept()
            with conn, conn.makefile("rwb") as stream:
                got.append(json.loads(stream.readline()))
                stream.write(json.dumps(answer).encode() + b"\n")
        threading.Thread(target=run, daemon=True).start()
        return got

    def test_box_stays_for_another_try(self):
        result = self.moved(self.blob, code=CODE, request=lambda _word: False)
        self.assertEqual((result["ok"], result["nts"], umzug.state()["nts_open"]), (True, "open", True))
        kept = Path(settings.DATA_DIR, umzug.NTS_KEPT)
        self.assertEqual((kept.read_bytes(), kept.stat().st_mode & 0o777), (self.box, 0o600))
        self.assert_code("code", umzug.nts_again, PASSWORD, lambda _word: True)
        self.serve({"ok": False})
        self.assertEqual(umzug.nts_again(CODE, lambda _word: True), "open")
        got = self.serve({"ok": True})
        words = []
        self.assertEqual(umzug.nts_again("abcde-fghjk-lmnpq-rstuv", lambda word: words.append(word) or True), "done")
        self.assertEqual((words, got), (["umzug-ein"], [{"code": CODE, "box": base64.b64encode(self.box).decode()}]))
        self.assertFalse(kept.exists())
        self.assertEqual((umzug.state()["done"]["nts"], umzug.state()["nts_open"]), ("done", False))
        self.assert_code("expired", umzug.nts_again, CODE, lambda _word: True)

    def test_box_survives_a_clock_set_later(self):
        """Ohne Echtzeituhr stammt der Kasten scheinbar von 1970. Die Woche beginnt mit der richtigen Zeit."""
        self.moved(self.blob, code=CODE, request=lambda _word: False)
        os.utime(umzug._nts_path(), (1000, 1000))
        umzug.nts_cleanup()
        self.assertTrue(umzug.state()["nts_open"])
        umzug.nts_cleanup(time.time() + umzug.NTS_KEEP_SECONDS + 60)
        self.assertFalse(umzug.state()["nts_open"])

    def test_box_goes_after_a_week(self):
        self.moved(self.blob, code=CODE, request=lambda _word: False)
        umzug.nts_cleanup(time.time() + umzug.NTS_KEEP_SECONDS - 60)
        self.assertTrue(umzug.state()["nts_open"])
        umzug.nts_cleanup(time.time() + umzug.NTS_KEEP_SECONDS + 60)
        self.assertFalse(umzug.state()["nts_open"])


class HttpTest(MoveCase):
    """Die ganze Rundreise über den echten Handler, dazu Rechte, CSRF, Nur-Lesen und gesperrter Zustand."""
    JSON = {"Content-Type": "application/json", "X-NTP-GUI": "1"}
    FILE = {"Content-Type": "application/octet-stream", "X-NTP-GUI": "1"}
    POSTS = ("export", "upload", "open", "apply", "nts", "cancel", "close")

    def setUp(self):
        super().setUp()
        server.AUTH_CACHE.clear()
        authguard.GUARD.clear()
        for name in ("WEB_READONLY", "WEB_REQUIRE_AUTH"):
            os.environ.pop(name, None)
        self.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(server.AUTH_CACHE.clear)
        self.addCleanup(authguard.GUARD.clear)
        self.addCleanup(stop_http_server, self.httpd)

    def call(self, method, path, body=None, headers=None, login=None):
        headers = dict(headers or {})
        if login:
            headers["Authorization"] = "Basic " + base64.b64encode(":".join(login).encode()).decode()
        if isinstance(body, dict):
            body = json.dumps(body)
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=30)
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
        finally:
            conn.close()
        data = json.loads(raw) if "json" in (resp.getheader("Content-Type") or "") else raw
        return resp.status, data, resp

    def test_whole_way(self):
        self.fill_old()
        me = ("anna", LOGIN)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status, state, _resp = self.call("GET", "/api/move", login=me)
            self.assertEqual((status, state["export"], state["nts"], state["done"]), (200, True, False, None))
            status, blob, resp = self.call("POST", "/api/move/export", {"password": PASSWORD, "current_password": LOGIN},
                                           self.JSON, me)
            self.assertEqual((status, resp.getheader("Content-Type")), (200, "application/octet-stream"))
            self.assertRegex(resp.getheader("Content-Disposition"), r'"ntp-gui-umzug-\d{4}-\d\d-\d\d\.ntpumzug"')
            self.assertEqual(resp.getheader("Cache-Control"), "no-store")
            self.assertIsNone(resp.getheader("X-NTPGUI-NTS"))
            self.assertIn(("access", "warn", "Umzugsdatei erstellt"), store.query("SELECT kind, level, title FROM events"))
            self.use_dir(os.path.join(self.tmp, "neu"))
            server.AUTH_CACHE.clear()
            status, up, _resp = self.call("POST", "/api/move/upload", blob, self.FILE)
            self.assertEqual(status, 200)
            status, wrong, _resp = self.call("POST", "/api/v1/move/open", {"token": up["token"], "password": CODE}, self.JSON)
            self.assertEqual((status, wrong["reason"]), (422, "wrong"))
            status, opened, _resp = self.call("POST", "/api/move/open", {"token": up["token"], "password": PASSWORD}, self.JSON)
            self.assertEqual((status, opened["preview"]["login"]), (200, "anna"))
            status, done, _resp = self.call("POST", "/api/move/apply", {"token": up["token"]}, self.JSON)
            self.assertEqual((status, done["ok"], done["restart"]), (200, True, True))
            self.assertIn(("settings", "warn", "Umzug übernommen"), store.query("SELECT kind, level, title FROM events"))
            # Ab jetzt gilt der Login des alten Geräts, und der alte API-Schlüssel geht.
            self.assertEqual(self.call("GET", "/api/move")[0], 401)
            self.assertEqual(self.call("GET", "/api/move", login=me)[1]["done"]["address"], "127.0.0.1")
            self.assertEqual(self.call("GET", "/api/settings", headers={"Authorization": f"Bearer {self.token}"})[0], 200)
            self.assertEqual(self.call("POST", "/api/move/close", {}, self.JSON, me)[0], 200)
            self.assertIsNone(self.call("GET", "/api/move", login=me)[1]["done"])
        for secret in (PASSWORD, CODE, LOGIN, MQTT_PASSWORD):
            self.assertNotIn(secret, out.getvalue() + repr(store.query("SELECT title, data FROM events")))

    def test_export_needs_the_password_again(self):
        with contextlib.redirect_stdout(io.StringIO()):
            status, data, _resp = self.call("POST", "/api/move/export", {"password": PASSWORD}, self.JSON)
            self.assertEqual((status, data["reason"]), (403, "password_required"))
            settings.set_credentials("anna", LOGIN)
            me = ("anna", LOGIN)
            for current in (None, "", "falsch-aber-lang", 5, ["x"]):
                status, data, _resp = self.call("POST", "/api/move/export",
                                                {"password": PASSWORD, "current_password": current}, self.JSON, me)
                self.assertIn(status, (403, 429), current)
            authguard.GUARD.clear()
            status, data, _resp = self.call("POST", "/api/move/export", {"password": "zu kurz", "current_password": LOGIN},
                                            self.JSON, me)
            self.assertEqual((status, data["reason"]), (422, "secret"))
            # Dieselbe Bremse wie bei der Anmeldung
            seen = {self.call("POST", "/api/move/export", {"password": PASSWORD, "current_password": f"falsch-{n}"},
                              self.JSON, me)[0] for n in range(12)}
            self.assertIn(429, seen)

    def test_export_without_the_nts_certificate_only_on_request(self):
        settings.set_credentials("anna", LOGIN)
        body = {"password": PASSWORD, "current_password": LOGIN}
        fail = umzug.MoveError("nts", "Das NTS-Zertifikat ließ sich nicht einpacken. Versuch es noch einmal.")
        with mock.patch.object(umzug, "nts_active", return_value=True), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(umzug, "nts_request_box", side_effect=fail) as asked:
            for more in ({}, {"without_nts": "ja"}, {"without_nts": 1}):
                status, data, _resp = self.call("POST", "/api/move/export", {**body, **more}, self.JSON, ("anna", LOGIN))
                self.assertEqual(data["reason"], "nts", more)
            self.assertEqual(asked.call_count, 3)
            status, blob, resp = self.call("POST", "/api/move/export", {**body, "without_nts": True}, self.JSON, ("anna", LOGIN))
        self.assertEqual((status, asked.call_count, resp.getheader("X-NTPGUI-NTS")), (200, 3, None))
        self.assertIsNone(self.content(blob)[0]["nts"])

    def test_values_for_translated_errors(self):
        with mock.patch.object(umzug, "open_file", side_effect=umzug.MoveError("newer", "x", app="1.99.0", version=VERSION)):
            _status, data, _resp = self.call("POST", "/api/move/open", {"token": "x", "password": PASSWORD}, self.JSON)
        self.assertEqual((data["reason"], data["values"]), ("newer", {"app": "1.99.0", "version": VERSION}))

    def test_broken_source_gives_no_valid_file(self):
        settings.set_credentials("anna", LOGIN)
        real = umzugbox.seal_move

        def seal(password, meta, nts, handle, size):
            return real(password, meta, nts, io.BytesIO(handle.read()[:-5]), size)
        with mock.patch.object(umzugbox, "seal_move", side_effect=seal), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises((http.client.IncompleteRead, ConnectionError)) as caught:
                self.call("POST", "/api/move/export", {"password": PASSWORD, "current_password": LOGIN}, self.JSON,
                          ("anna", LOGIN))
        partial = getattr(caught.exception, "partial", b"")
        self.assertNotIn(b'"error"', partial)
        # Der Server räumt erst nach dem Abbruch auf und gibt danach den Platz frei
        self.assertTrue(server.BACKUP_DOWNLOAD_SLOT.acquire(timeout=5))
        server.BACKUP_DOWNLOAD_SLOT.release()
        self.assertEqual(os.listdir(os.path.join(settings.DATA_DIR, backup.DOWNLOAD_DIR)), [])

    def test_never_with_an_api_key(self):
        for scope in apikeys.SCOPES:
            _ident, token = apikeys.create(f"Schlüssel {scope}", scope)
            head = {"Authorization": f"Bearer {token}"}
            for prefix in ("/api/move", "/api/v1/move"):
                self.assertEqual(self.call("GET", prefix, headers=head)[0], 403)
                for name in self.POSTS:
                    kind = self.FILE if name == "upload" else self.JSON
                    self.assertEqual(self.call("POST", f"{prefix}/{name}", b"{}", {**kind, **head})[0], 403, (scope, name))
        self.assertEqual(apiv1.required_scope("POST", "/api/move/kuenftig"), "session")

    def test_csrf_readonly_and_locked(self):
        for name in self.POSTS:
            kind = self.FILE if name == "upload" else self.JSON
            for bad in ({k: v for k, v in kind.items() if k != "X-NTP-GUI"}, {**kind, "Content-Type": "text/plain"},
                        {**kind, "Origin": "https://boese.example.org"}):
                status, data, _resp = self.call("POST", f"/api/move/{name}", b"{}", bad)
                self.assertEqual((status, data["code"]), (403, "CSRF"), name)
        with mock.patch.dict(os.environ, {"WEB_READONLY": "true"}):
            for name in self.POSTS:
                status, data, _resp = self.call("POST", f"/api/move/{name}", b"{}", self.FILE if name == "upload" else self.JSON)
                self.assertEqual((status, data["code"]), (403, "READONLY"), name)
            self.assertTrue(self.call("GET", "/api/move")[1]["readonly"])
        with mock.patch.dict(os.environ, {"WEB_REQUIRE_AUTH": "true"}):
            self.assertEqual(self.call("GET", "/api/move")[0], 503)
            for name in self.POSTS:
                self.assertEqual(self.call("POST", f"/api/move/{name}", b"{}", self.JSON)[0], 503, name)
        settings.set_credentials("anna", LOGIN)
        self.assertEqual(self.call("GET", "/api/move")[0], 401)
        for name in self.POSTS:
            self.assertEqual(self.call("POST", f"/api/move/{name}", b"{}", self.JSON)[0], 401, name)

    def test_upload_errors_reach_the_browser(self):
        status, data, _resp = self.call("POST", "/api/move/upload", b"\x1f\x8b" + b"x" * 300_000, self.FILE)
        self.assertEqual((status, data["reason"]), (422, "backup"))
        self.assertEqual(self.call("POST", "/api/move/upload", b"", self.FILE)[0], 400)


if __name__ == "__main__":
    unittest.main()
