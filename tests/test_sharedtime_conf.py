"""Gemeinsame Zeit: Einstellungen, chrony.conf, Prüfung beim Speichern und spätere Widersprüche.

* confgen: exakte Zeilen je Platz; Platz 0 byte-gleich, auch mit Orphan.
* settings: nur feste IP-Adressen im eigenen Netz oder VPN, höchstens vier.
* sharedtime.check: jede Ablehnung und Warnung; ein ausgefallener Partner blockiert kein anderes Speichern.
* sharedtime.conflicts und Hinweis: doppelter Platz, Reihenfolge, gelöschter Eintrag – ohne Namen und Adressen.
* peers: NTP-Adresse je Eintrag, Gegenmessung dorthin erst nach gültiger Antwort.
* POST /api/settings und /preview: 422 mit Feld, nichts gespeichert.
Das Verhalten echter chronyd prüft tests/lab/sharedtime/run.sh.
"""

import http.client
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import test_einstellungen as einst  # noqa: E402

import backup  # noqa: E402
import confgen  # noqa: E402
import diagnostics  # noqa: E402
import egress  # noqa: E402
import gpsquality  # noqa: E402
import insights  # noqa: E402
import owndevices  # noqa: E402
import peers  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import sharedtime  # noqa: E402
import store  # noqa: E402

A, B, C = "192.168.1.11", "192.168.1.12", "192.168.1.13"
KEY = "ntpg_" + "A" * 8 + "b" * 24
SOURCES = [{"type": "server", "host": f"192.0.2.{n}", "nts": False, "prefer": False, "noselect": False, "options": ""}
           for n in (1, 2, 3)]


def cfg(place=0, servers=(), **extra):
    return {"shared_time_place": place, "shared_time_servers": list(servers), "ntp_sources": SOURCES, "ntp_minsources": 1,
            "ntp_pool_maxsources": 4, "local_orphan": False, "serve_unsynced": True, **extra}


def entry(address=A, place=1, age=10.0, offset=0.0002, alias="p1"):
    return {"alias": alias, "address": address, "place": place, "age_s": age, "offset_s": offset}


class ConfTest(unittest.TestCase):
    def render(self, **values):
        base = {key: field["default"] for key, field in settings.FIELDS.items()}
        self.notes = []
        return confgen.render_chrony({**base, "ntp_sources": SOURCES, **values}, {},
                                     warn=lambda _area, text: self.notes.append(text))

    def lines(self, **values):
        return [x for x in self.render(**values).splitlines()
                if x.startswith(("server ", "peer ", "pool ", "local "))][len(SOURCES):]

    def test_zeilen_je_platz(self):
        self.assertEqual(self.lines(shared_time_place=1), ["local stratum 10 activate 0.5"])
        self.assertEqual(self.lines(shared_time_place=2, shared_time_servers=[A]),
                         [f"server {A} iburst", "local stratum 11 activate 0.5"])
        self.assertEqual(self.lines(shared_time_place=3, shared_time_servers=[A, B]),
                         [f"server {A} iburst", f"server {B} iburst", "local stratum 12 activate 0.5"])
        self.assertEqual(self.lines(shared_time_place=5, shared_time_servers=[A, B, C, "fd00::14"]),
                         [*(f"server {a} iburst" for a in (A, B, C, "fd00::14")), "local stratum 14 activate 0.5"])

    def test_eigenes_stratum_und_quellenoptionen_gelten_nicht(self):
        text = self.render(shared_time_place=2, shared_time_servers=[A], local_stratum=5,
                           ntp_source_options="iburst minpoll 4")
        self.assertIn(f"\nserver {A} iburst\n", text)
        self.assertIn("\nlocal stratum 11 activate 0.5\n", text)
        self.assertNotIn("local stratum 5", text)

    def test_auswahl_nur_mit_partnern(self):
        """Ein frei laufender Partner darf gute eigene Quellen nicht verdrängen; ohne Partner bleibt chronys Standard."""
        for place, partners, extra in ((2, [A], {}), (5, [A, B], {}), (2, [A], {"serve_unsynced": False})):
            lines = self.render(shared_time_place=place, shared_time_servers=partners, **extra).splitlines()
            self.assertEqual([x for x in lines if x.startswith(("stratumweight", "combinelimit"))],
                             ["stratumweight 0.01", "combinelimit 0"])
            self.assertFalse([x for x in lines if x.startswith("server ") and "prefer" in x])
        for place, partners in ((0, []), (0, [A]), (1, []), (1, [A])):
            text = self.render(shared_time_place=place, shared_time_servers=partners)
            self.assertNotIn("stratumweight", text)
            self.assertNotIn("combinelimit", text)

    def test_gps_ohne_pps_bleibt_ersatz(self):
        """Mit 10 ms je Stratum gewönne ein GPS ohne PPS (Stratum 0) sonst gegen genauere Netzquellen."""
        base = {"gps_enable": True, "gps_bound_mode": "measured", "gps_delay": 0.2, "gps_precision": 0.1}
        applied = {"delay": 0.03, "precision": 0.01}

        def delay(measured=applied, pps=False, **extra):
            return gpsquality.refclock_values({**base, **extra}, measured, pps=pps)["delay"]
        self.assertEqual(delay(), 0.03)
        self.assertEqual(delay(**cfg(1)), 0.03)
        self.assertEqual(delay(**cfg(2, [A])), 0.12)
        self.assertEqual(delay({"delay": 0.3, "precision": 0.01}, **cfg(2, [A])), 0.3)
        self.assertEqual(delay(None, **cfg(2, [A])), 0.2)
        self.assertEqual(delay(**cfg(2, [A], gps_select="prefer")), 0.03, "ausdrücklich bevorzugt")
        self.assertEqual(delay(**cfg(2, [A], gps_bound_mode="manual", gps_delay=0.04)), 0.04, "von Hand gesetzt")
        self.assertEqual(delay(pps=True, **cfg(2, [A], gps_delay=0.05)), 0.05)

    def test_ohne_inselbetrieb_nur_die_partner(self):
        self.assertEqual(self.lines(shared_time_place=2, shared_time_servers=[A], serve_unsynced=False),
                         [f"server {A} iburst"])

    def test_platz_0_byte_gleich(self):
        for extra in ({}, {"local_orphan": True}, {"serve_unsynced": False}, {"local_stratum": 7}):
            with self.subTest(extra):
                base = {key: field["default"] for key, field in settings.FIELDS.items() if key not in sharedtime.KEYS}
                before = confgen.render_chrony({**base, "ntp_sources": SOURCES, **extra}, {}, warn=lambda *_: None)
                self.assertEqual(self.render(**extra), before)
                self.assertEqual(self.render(shared_time_servers=[A], **extra), before, "Liste ohne Platz wirkt nicht")
        self.assertEqual(self.lines(), ["local stratum 10"])
        self.assertEqual(self.lines(local_orphan=True), ["local stratum 10 orphan"])

    def test_orphan_aus_der_umgebung_bleibt_aus(self):
        self.assertEqual(self.lines(shared_time_place=1, local_orphan=True), ["local stratum 10 activate 0.5"])
        self.assertTrue(any("Gemeinsame Zeit" in note for note in self.notes))

    def test_neustart_ohne_alte_messwerte(self):
        """Ohne Platz startet chronyd wie bisher mit -r, mit Platz ohne (Punkt 8 im Labor)."""
        script = (Path(__file__).resolve().parents[1] / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
        self.assertIn('[[ "${NTPGUI_CHRONY_HISTORY:-1}" == 0 ]] || chronyd_args+=(-r)', script)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(settings, "DATA_DIR", tmp), \
                mock.patch.object(settings, "SETTINGS_FILE", os.path.join(tmp, "settings.json")), \
                mock.patch.object(confgen, "CHRONY_CONF", os.path.join(tmp, "chrony.conf")), \
                mock.patch.object(confgen, "PTP4L_CONF", os.path.join(tmp, "ptp4l.conf")):
            for place, want in ((0, "1"), (1, "0")):
                settings.save({"shared_time_place": place})
                self.assertEqual(confgen.apply({"NTPGUI_RUN_DIR": tmp})["NTPGUI_CHRONY_HISTORY"], want)

    def test_partner_nicht_doppelt(self):
        double = [*SOURCES, dict(SOURCES[0], host=A)]
        text = self.render(ntp_sources=double, shared_time_place=2, shared_time_servers=[A])
        self.assertEqual(text.count(f"server {A} "), 1)


class FieldTest(unittest.TestCase):
    def test_platz(self):
        for value in (0, 1, 5, "3"):
            self.assertEqual(settings.validate({"shared_time_place": value})["shared_time_place"], int(value))
        for value in (-1, 6, "a", 1.5, True):
            with self.subTest(value), self.assertRaises(settings.ValidationError):
                settings.validate({"shared_time_place": value})

    def test_adressen(self):
        clean = settings.validate({"shared_time_servers": [A, " 10.0.0.5 ", "100.64.0.7", "FD00::0:1", A]})
        self.assertEqual(clean["shared_time_servers"], [A, "10.0.0.5", "100.64.0.7", "fd00::1"])
        for bad in ("8.8.8.8", "2606:4700::1", "zeit.example.org", "127.0.0.1", "::1", "169.254.1.1", "fe80::1", "0.0.0.0",
                    "224.0.0.1", "2002:c0a8:010b::1", "192.168.1.0/24", "192.168.1.11 prefer\nallow all", "192.168.1.11;"):
            with self.subTest(bad), self.assertRaises(settings.ValidationError):
                settings.validate({"shared_time_servers": [bad]})
        with self.assertRaises(settings.ValidationError):
            settings.validate({"shared_time_servers": [f"192.168.1.{n}" for n in range(1, 6)]})

    def test_ab_werk_aus_und_ohne_variable(self):
        for key, default in (("shared_time_place", 0), ("shared_time_servers", [])):
            self.assertEqual(settings.FIELDS[key]["default"], default)
            self.assertIsNone(settings.FIELDS[key]["env"])
            self.assertIn(key, backup.SECURITY_SETTINGS)


class CheckTest(unittest.TestCase):
    def reject(self, after, entries=(), before=None, own=(), text="", key="shared_time_servers"):
        with self.assertRaises(sharedtime.SharedTimeError) as ctx:
            sharedtime.check(before or cfg(), after, list(entries), own)
        self.assertIn(text, str(ctx.exception))
        self.assertEqual(ctx.exception.key, key)

    def test_gut(self):
        self.assertEqual(sharedtime.check(cfg(), cfg(1), []), [])
        self.assertEqual(sharedtime.check(cfg(), cfg(2, [A]), [entry()]), [])
        self.assertEqual(sharedtime.check(cfg(), cfg(3, [A, B]), [entry(), entry(B, 2, alias="p2")]), [])
        self.assertEqual(sharedtime.check(cfg(3, [A, B]), cfg(), []), [], "Ausschalten geht immer")

    def test_liste_und_platz(self):
        self.reject(cfg(0, [A]), text="bleibt die Liste")
        self.reject(cfg(1, [A]), [entry()], text="bleibt die Liste")
        self.reject(cfg(2), text="fehlt mindestens ein Server")

    def test_adresse(self):
        self.reject(cfg(2, [A]), [entry(B)], text="zu keinem Eintrag")
        self.reject(cfg(2, [A]), [entry(), entry(alias="p2")], text="zu mehreren Einträgen")
        self.reject(cfg(2, [A]), [entry()], own=["127.0.0.1", f"::ffff:{A}"], text="dieser Server selbst")
        self.reject(cfg(2, [A], ntp_sources=[dict(SOURCES[0], host=A)]), [entry()], text="auch unter „Zeitquellen“")

    def test_auskunft(self):
        for age in (None, 180.1, -1):
            self.reject(cfg(2, [A]), [entry(age=age)], text="nicht geantwortet")
        self.assertEqual(sharedtime.check(cfg(), cfg(2, [A]), [entry(age=180.0)]), [])
        self.reject(cfg(2, [A]), [entry(place=None)], text="nennt keinen Platz")
        self.reject(cfg(2, [A]), [entry(place=None)], text="mindestens Version 1.17")
        for place in (2, 3):
            self.reject(cfg(2, [A]), [entry(place=place)], text=f"hat Platz {place}")
        self.reject(cfg(2, [A]), [entry(offset=None)], text="NTP-Messung")
        for offset in (1.01, -1.01):
            self.reject(cfg(2, [A]), [entry(offset=offset)], text="weicht um mehr als 1 s ab")
        self.assertEqual(sharedtime.check(cfg(), cfg(2, [A]), [entry(offset=-1.0)]), [])

    def test_jeder_partner_zaehlt(self):
        self.reject(cfg(3, [A, B]), [entry(), entry(B, 2, age=999.0, alias="p2")], text=B)

    def test_orphan(self):
        self.reject(cfg(1, local_orphan=True), text="gehen nicht zusammen", key="shared_time_place")
        self.reject(cfg(1, local_orphan=True), before=cfg(1), text="gehen nicht zusammen", key="local_orphan")
        self.assertEqual(sharedtime.check(cfg(local_orphan=True), cfg(local_orphan=True), []), [])

    def test_ausfall_blockiert_kein_anderes_speichern(self):
        before = cfg(2, [A])
        self.assertEqual(sharedtime.check(before, cfg(2, [A], ntp_minsources=3), []), [])
        self.assertEqual(sharedtime.check(dict(before, local_orphan=True), dict(before, local_orphan=True), []), [])
        self.reject(cfg(2, [A], ntp_sources=[*SOURCES, dict(SOURCES[0], host=A)]), before=before, text="auch unter „Zeitquellen“",
                    key="ntp_sources")

    def test_warnungen(self):
        warnings = sharedtime.check(cfg(), cfg(1, ntp_minsources=2, ntp_sources=SOURCES[:2]), [])
        self.assertEqual(len(warnings), 2)
        self.assertIn("größer als 1", warnings[0])
        self.assertIn("weniger als drei", warnings[1])
        pool = [dict(SOURCES[0], type="pool", host="pool.example.org")]
        self.assertEqual(sharedtime.check(cfg(), cfg(1, ntp_sources=pool), []), [])


class ConflictTest(unittest.TestCase):
    def test_arten(self):
        self.assertEqual(sharedtime.conflicts(cfg(), [entry()]), [])
        self.assertEqual(sharedtime.conflicts(cfg(2, [A]), [entry()]), [])
        self.assertEqual(sharedtime.conflicts(cfg(2, [A]), [entry(), entry(B, 2, alias="p2")]), [("double", "p2")])
        self.assertEqual(sharedtime.conflicts(cfg(1), [entry()]), [("double", "p1")])
        self.assertEqual(sharedtime.conflicts(cfg(2, [A]), [entry(place=3)]), [("order", "p1")])
        self.assertEqual(sharedtime.conflicts(cfg(2, [A]), [entry(place=None)]), [("unknown", "p1")])
        self.assertEqual(sharedtime.conflicts(cfg(2, [A]), []), [("gone", "")])
        self.assertEqual(sharedtime.conflicts(cfg(2), []), [("empty", "")])
        self.assertEqual(sharedtime.conflicts(cfg(2, [A], ntp_sources=[dict(SOURCES[0], host=A)]), [entry()]),
                         [("source", "")])

    def test_nach_dem_start_keine_voreilige_aussage(self):
        self.assertEqual(sharedtime.conflicts(cfg(2, [A]), [entry(place=None, age=None)]), [])
        self.assertEqual(sharedtime.conflicts(cfg(2, [A]), [entry(address=None, place=None, age=None)]), [])

    def test_hinweis_nur_mit_kuerzel(self):
        found = insights.shared_time_insights(cfg(2, [A]), [entry(place=3), entry(B, 2, alias="p2")])
        self.assertEqual([(h["level"], h["title"], h["key"]) for h in found],
                         [("warn", "Reihenfolge der Server prüfen", "shared_time_order")])
        self.assertIn("p1", found[0]["text"])
        self.assertIn("p2", found[0]["text"])
        self.assertNotIn("192.168.", found[0]["text"])
        self.assertEqual(insights.shared_time_insights(cfg(2, [A]), [entry()]), [])

    def test_ohne_platz_keine_partner(self):
        self.assertEqual(sharedtime.partner_addresses(cfg(0, [A])), frozenset())
        self.assertEqual(sharedtime.partner_addresses(cfg(1, [A])), frozenset())
        self.assertEqual(sharedtime.partner_addresses(cfg(2, [A])), {A})
        self.assertEqual([sharedtime.local_stratum(cfg(n)) for n in range(6)], [None, 10, 11, 12, 13, 14])


class PeerAddressTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.poller = peers.Poller(emit=lambda *_: None)
        for patch in (mock.patch.object(settings, "DATA_DIR", tmp.name),
                      mock.patch.object(settings, "SETTINGS_FILE", os.path.join(tmp.name, "settings.json")),
                      mock.patch.object(peers, "ensure_running", return_value=False),
                      mock.patch.object(peers, "POLLER", self.poller)):
            patch.start()
            self.addCleanup(patch.stop)
        store.close()
        self.addCleanup(store.close)
        peers._READY["db"] = None
        self.addCleanup(peers._READY.update, db=None)

    def save(self, **data):
        return peers.save_peer({"name": "Keller", "url": "https://zeit.example.org", "key": KEY, **data})

    def test_speichern(self):
        self.assertEqual(self.save()["ntp_address"], "")
        saved = self.save(ntp_address=" FD00::0:9 ")
        self.assertEqual(saved["ntp_address"], "fd00::9")
        kept = peers.save_peer({"id": saved["id"], "tolerance_ms": 3})
        self.assertEqual(kept["ntp_address"], "fd00::9", "fehlt das Feld, bleibt die Adresse")
        self.assertEqual(peers.save_peer({"id": saved["id"], "ntp_address": ""})["ntp_address"], "")

    def test_ablehnen(self):
        for bad in ("8.8.8.8", "zeit.example.org", "127.0.0.1", "169.254.169.254", "fe80::1", "2002:c0a8:010b::1", "192.168.1.0/24"):
            with self.subTest(bad), self.assertRaises(peers.PeerError):
                self.save(ntp_address=bad)
        self.save(ntp_address=A)
        with self.assertRaisesRegex(peers.PeerError, "anderen Eintrag"):
            self.save(ntp_address=A)

    def test_messung_geht_an_die_ntp_adresse(self):
        measured = []

        def fetcher(_url, _key, peer=None):
            if self.fail:
                raise peers.FetchError("Gegenstelle antwortet mit HTTP 500")
            peer["address"] = "192.168.1.2"   # der Reverse Proxy
            return {"ready": True, "own_source": True, "place": 1, "verdict": "good", "state": "good"}

        self.poller.fetcher = fetcher
        self.poller.measurer = lambda _url, address=None: measured.append(address) or {"offset_s": 0.001, "rtt_s": 0.001,
                                                                                         "stratum": 1}
        saved = self.save(ntp_address=A)
        self.fail = True
        self.poller.poke(saved["id"])
        self.poller.tick()
        self.assertEqual(measured, [], "ohne gültige Antwort des Dashboards keine Messung")
        self.assertEqual(peers.partner_entries(), [{"alias": "p1", "address": A, "age_s": None, "place": None, "offset_s": None}])
        self.fail = False
        self.poller.poke(saved["id"])
        self.poller.tick()
        self.assertEqual(measured, [A])
        found = peers.partner_entries()[0]
        self.assertEqual((found["address"], found["place"], found["offset_s"]), (A, 1, 0.001))
        self.assertLess(found["age_s"], 5)
        self.assertEqual(set(self.poller.partner_info()), {A})
        peers.save_peer({"id": saved["id"], "ntp_address": ""})
        self.assertIsNone(peers.partner_entries()[0]["address"], "neue Adresse: alte Antwort gilt nicht mehr")
        self.poller.poke(saved["id"])
        self.poller.tick()
        self.assertEqual((measured[-1], peers.partner_entries()[0]["address"]), ("192.168.1.2", "192.168.1.2"))

    def test_adresse_aus_der_url(self):
        self.save(url=f"http://{B}:8080")
        self.assertEqual(peers.partner_entries()[0]["address"], B)

    def test_altbestand_bekommt_die_spalte(self):
        store.migrate("peers", peers._SCHEMA[:2])
        store.execute("INSERT INTO federation_peers(id, name, url, key, created, updated, slot) VALUES "
                      "('00000000aa', 'Alt', 'http://192.168.1.12:8080', ?, 1, 1, 1)", (KEY,))
        self.assertEqual(peers.list_raw()[0]["ntp_address"], "")
        self.assertEqual(peers.partner_entries()[0]["address"], B)

    def test_eigene_adressen_der_ausgabepruefung(self):
        self.save(ntp_address=A)
        with mock.patch.dict(owndevices._OWN, {"t": None, "set": frozenset()}):
            self.assertIn(A, owndevices.own_addresses())

    def test_sicherung_auf_einem_zweiten_geraet(self):
        """Platz und Liste kommen mit, „Meine Server“ nicht: Der Hinweis nennt erst die fehlenden Einträge, dann den
        doppelten Platz."""
        raw = {"schema": settings.SCHEMA_VERSION, "values": {"shared_time_place": 2, "shared_time_servers": [A]}}
        plan = backup._settings_plan(raw)
        self.assertEqual((plan["values"], plan["skipped"]), (raw["values"], []))
        self.assertEqual({item["key"] for item in plan["security"]}, set(sharedtime.KEYS))
        settings.save(plan["values"])
        self.assertEqual(sharedtime.conflicts(settings.values(), peers.partner_entries()), [("gone", "")])
        first, twin = self.save(ntp_address=A), self.save(ntp_address=B)
        for made, address, place in ((first, A, 1), (twin, B, 2)):
            self.poller.replies[made["id"]] = {"mono": self.poller.clock(), "address": address, "ready": True,
                                               "own_source": True, "place": place, "offset_s": 0.0}
        self.assertEqual(sharedtime.conflicts(settings.values(), peers.partner_entries()), [("double", "p2")])

    def test_diagnose_ohne_adressen(self):
        settings.save({"shared_time_place": 2, "shared_time_servers": [A]})
        self.save(ntp_address=A)
        values = settings.values()
        text = json.dumps(diagnostics._collect_settings(values, {}), ensure_ascii=False, default=str) \
            + confgen.render_chrony(values, {}, warn=lambda *_: None)
        clean = egress.Sanitizer("diagnostics", diagnostics._known_names(values), diagnostics._known_values(values)).text(text)
        self.assertIn(A, text)
        self.assertNotIn(A, clean)


class ApiTest(unittest.TestCase):
    """Speichern und Vorschau über HTTP – Aufbau aus test_einstellungen, ohne dessen Tests zu wiederholen."""

    setUpClass = classmethod(einst.VorschauEndpunktTest.setUpClass.__func__)
    tearDownClass = classmethod(einst.VorschauEndpunktTest.tearDownClass.__func__)
    basic, state = einst.VorschauEndpunktTest.basic, einst.VorschauEndpunktTest.state

    def post(self, path, changes):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", path, body=json.dumps({"changes": changes}).encode(),
                     headers={"Content-Type": "application/json", **self.basic()})
        reply = conn.getresponse()
        status, payload = reply.status, json.loads(reply.read())
        conn.close()
        return status, payload

    def test_ablehnung_speichert_nichts(self):
        before = self.state()
        for path in ("/api/settings", "/api/settings/preview"):
            status, payload = self.post(path, {"shared_time_place": 2, "shared_time_servers": [A]})
            self.assertEqual(status, 422, payload)
            self.assertIn("Meine Server", payload["fields"]["shared_time_servers"])
        self.assertEqual(self.state(), before)

    def test_anderes_speichern_fragt_die_partner_nicht(self):
        """Weder eine kaputte Tabelle noch eine hängende Namensauflösung hält das Speichern anderer Werte auf."""
        with mock.patch.object(peers, "partner_entries", return_value=[entry()]):
            status, payload = self.post("/api/settings", {"shared_time_place": 2, "shared_time_servers": [A]})
        self.assertEqual(status, 200, payload)
        try:
            with mock.patch.object(peers, "partner_entries", side_effect=OSError("nicht lesbar")) as entries, \
                    mock.patch.object(server, "host_addresses", side_effect=OSError("nicht lesbar")) as own:
                for path in ("/api/settings/preview", "/api/settings"):
                    status, payload = self.post(path, {"local_stratum": 9})
                    self.assertEqual(status, 200, payload)
            entries.assert_not_called()
            own.assert_not_called()
        finally:
            self.assertEqual(self.post("/api/settings", {"shared_time_place": 0, "shared_time_servers": [],
                                                         "local_stratum": 10})[0], 200)

    def test_vorschau_mit_partner(self):
        with mock.patch.object(peers, "partner_entries", return_value=[entry()]):
            status, payload = self.post("/api/settings/preview", {"shared_time_place": 2, "shared_time_servers": [A],
                                                                  "ntp_minsources": 2})
        self.assertEqual(status, 200, payload)
        self.assertIn(f"+server {A} iburst", payload["files"][0]["diff"])
        self.assertIn("+local stratum 11 activate 0.5", payload["files"][0]["diff"])
        self.assertTrue(any("größer als 1" in note for note in payload["notes"]))


if __name__ == "__main__":
    unittest.main()
