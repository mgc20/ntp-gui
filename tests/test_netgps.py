"""GPS im Netz (app/netgps.py, Karte auf der GPS-Seite).

* Prüfen: nur das eigene Netz, gespeichert wird die geprüfte IP; keine Antwort, keine gültige Zeit, zu große Abweichung und
  Schleife lassen sich nicht übernehmen. Ohne Aufruf geht kein Paket hinaus.
* Übernehmen: Start mit „nur beobachten“, nie „prefer“ oder „trust“; „require“ nur neben mitzählenden Quellen mit NTS.
* Zustand aus dem, was chronyd weiß; Hinweise und Diagnosepaket ohne Adresse.
* Kein unabhängiger Zeuge für Autopilot, Störungserkennung und Kalibrierung.
Das Verhalten eines echten chronyd prüft tests/lab/netgps/driver.py, die Bedienung tests/ui/netgps.sh.
"""

import http.client
import ipaddress
import json
import os
import re
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import test_einstellungen as einst  # noqa: E402
from fake_ntp import FakeNtp  # noqa: E402

import autocal  # noqa: E402
import autopilot  # noqa: E402
import chrony  # noqa: E402
import clientinfo  # noqa: E402
import confgen  # noqa: E402
import diagnostics  # noqa: E402
import gnssguard  # noqa: E402
import gpsquality  # noqa: E402
import insights  # noqa: E402
import loopguard  # noqa: E402
import netgps  # noqa: E402
import owndevices  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import sharedtime  # noqa: E402

IP, OWN = "192.168.1.30", "192.168.1.10"
NOW = 1_800_000_000.0
STATIC = ROOT / "app" / "static"


def source(host, **extra):
    return {"type": "server", "host": host, "nts": False, "prefer": False, "noselect": False, "options": "", **extra}


NTS, PLAIN = source("nts.example.net", nts=True), source("192.0.2.1")


def cfg(*sources, device=True, link="lan", counting=False, **extra):
    base = {key: field["default"] for key, field in settings.FIELDS.items()}
    rows = list(sources) + ([netgps.source_entry(IP, "ntpgui", counting)] if device else [])
    return {**base, "ntp_sources": rows, netgps.KEY: [{"address": IP, "kind": "ntpgui", "link": link}] if device else [], **extra}


def reply(stratum=1, offset=0.0002, rtt=0.001, refid="47505300", age=1.0, leap=0):
    now = time.time()
    return {"offset": offset, "rtt": rtt, "stratum": stratum, "leap": leap, "refid": refid, "ref_time": now + offset - age}


def live(state="?", offset=0.0002, stratum=1, reach=255, age=1.0, tx=40, rx=40, leap="Normal", refid="47505300", name=IP):
    text = time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(NOW - age))
    return {"name": name, "mode": "^", "state": state, "offset": offset, "stratum": stratum, "reach": reach,
            "ntp": {"remote": name, "stratum": stratum, "reference_id": refid, "reference_time": text, "leap": leap, "total_tx": tx, "total_rx": rx}}


class CheckTest(unittest.TestCase):
    def check(self, answer=None, address=IP, own=(OWN,), tracking=None, resolver=None, conf=None, kind="ntpgui", link="lan"):
        self.asked = []

        def query(ip, *_args, **_kw):
            self.asked.append(str(ip))
            return answer(len(self.asked)) if callable(answer) else answer
        return netgps.check(address, kind, link, conf or cfg(device=False), {"synchronised": True} if tracking is None else tracking,
                            frozenset(own), query=query, resolver=resolver, pause=0)

    def setUp(self):
        patch = mock.patch.object(netgps, "CHECK_GAP", 0)
        patch.start()
        self.addCleanup(patch.stop)

    def test_gut(self):
        out = self.check(reply())
        self.assertEqual((out["ok"], out["code"], out["address"], out["stratum"]), (True, "ok", IP, 1))
        self.assertEqual(len(self.asked), netgps.QUERIES)

    def test_kuerzeste_laufzeit_zaehlt_und_ein_verlorenes_paket_nicht(self):
        out = self.check(lambda n: None if n == 1 else reply(offset=0.001 * n, rtt=0.01 / n))
        self.assertEqual((out["code"], round(out["offset_s"], 6)), ("ok", 0.003))

    def test_nicht_uebernehmbar(self):
        for answer, code in ((None, "no_answer"), ({"stratum": 0, "leap": 3, "kod": ""}, "unsynced"), (reply(leap=3), "unsynced"),
                             (reply(offset=1.2), "far"), (reply(offset=-1.2), "far"), (reply(2, refid="C0A8010A"), "loop")):
            with self.subTest(code=code):
                out = self.check(answer)
                self.assertEqual((out["ok"], out["code"]), (False, code))

    def test_server_ohne_zeit_darf_uebernehmen(self):
        """Ohne andere Quelle ist das Gerät die einzige: Die Abweichung sagt dann nichts über das Gerät."""
        for tracking in ({"synchronised": False}, {}, {"synchronised": True, "local_reference": True}):
            out = self.check(reply(offset=7200), tracking=tracking)
            self.assertEqual((out["ok"], out["code"]), (True, "server_off"))
        self.assertEqual(self.check(reply(offset=7200, age=400), tracking={"synchronised": False})["code"], "lost")

    def test_abweichung_schon_beim_pruefen(self):
        for offset, link, code in ((0.082, "lan", "off"), (-0.9, "wlan", "off"), (0.03, "wlan", "ok"), (0.009, "lan", "ok")):
            with self.subTest(offset=offset, link=link):
                out = self.check(reply(offset=offset), link=link)
                self.assertEqual((out["ok"], out["code"]), (True, code))

    def test_alter_der_referenzzeit(self):
        """Uralt bleibt „kein GPS mehr“, nur ohne Dauer; bei freier Uhr sagt das Alter nichts."""
        day = 86400
        for age, code, shown in ((29 * day, "lost", True), (31 * day, "lost", False), (4000 * day, "lost", False), (-3600, "ok", False)):
            with self.subTest(age=age):
                out = self.check(reply(age=age))
                self.assertEqual((out["code"], out["ref_age_s"] is not None), (code, shown))
        self.assertEqual(self.check({**reply(), "ref_time": None})["code"], "ok")
        self.assertIsNone(self.check(reply(10, refid="7F7F0101"))["ref_age_s"])

    def test_nicht_jedes_stratum_1_ist_gps(self):
        for name, code, gps in (("GPS", "ok", True), ("PPS", "ok", True), ("DCF", "ok", False), ("LOCL", "lost", False)):
            with self.subTest(name=name):
                out = self.check(reply(refid=name.encode().ljust(4, b"\0").hex().upper()))
                self.assertEqual((out["code"], out["gps"], out["refid"]), (code, gps, name))

    def test_tippfehler_wird_nicht_aufgeloest(self):
        out = self.check(reply(), address="192.168.1.300", resolver=lambda _h: self.fail("Namensauflösung"))
        self.assertEqual((out["code"], self.asked), ("address", []))

    def test_schleife_nur_mit_bekannter_adresse_ausgeschlossen(self):
        follows = reply(2, refid="C0A8010A")
        out = self.check(follows, own=("172.18.0.2",))
        self.assertEqual((out["code"], out["loop_checked"]), ("no_gps", False))
        self.assertEqual(self.check(follows)["code"], "loop")
        self.assertTrue(self.check(reply())["loop_checked"])

    def test_keine_antwort_nach_zwei_versuchen(self):
        self.check(None)
        self.assertEqual(len(self.asked), netgps.MISSED)

    def test_ohne_gps_geht_mit_hinweis(self):
        for answer, code in ((reply(2, refid="C0000201"), "no_gps"), (reply(age=400), "lost"), (reply(10, refid="7F7F0101"), "lost"),
                             (reply(1, refid="7F7F0101"), "lost")):
            with self.subTest(code=code):
                out = self.check(answer)
                self.assertEqual((out["ok"], out["code"]), (True, code))

    def test_dieser_server_selbst(self):
        for address in (OWN, "127.0.0.1", "::1"):
            self.assertEqual(self.check(reply(), address=address)["code"], "self")
            self.assertEqual(self.asked, [])
        answer = reply()   # hinter Docker: fremde Adresse, aber dieselbe Antwort
        tracking = {"synchronised": True, "stratum": 1, "ref_id": "47505300", "ref_time": answer["ref_time"]}
        self.assertEqual(self.check(answer, tracking=tracking)["code"], "self")
        self.assertEqual(self.check(answer, tracking={**tracking, "ref_time": answer["ref_time"] - 1})["code"], "ok")

    def test_nur_eigenes_netz_auch_nach_der_namensaufloesung(self):
        for address in ("8.8.8.8", "", "kein name", "http://192.168.1.30", "169.254.169.254"):
            with self.subTest(address=address):
                out = self.check(reply(), address=address)
                self.assertFalse(out["ok"])
                self.assertIn(out["code"], ("address", "blocked", "name"))
                self.assertEqual(self.asked, [])
        out = self.check(reply(), address="pi.example.net", resolver=lambda _h: [ipaddress.ip_address("8.8.8.8"), ipaddress.ip_address("8.8.4.4")])
        self.assertEqual((out["code"], self.asked), ("name", []))

    def test_name_wird_zur_adresse(self):
        out = self.check(reply(), address="pi.example.net", resolver=lambda _h: [ipaddress.ip_address(IP)])
        self.assertEqual((out["address"], set(self.asked)), (IP, {IP}))

    def test_partner_der_gemeinsamen_zeit(self):
        out = self.check(reply(), conf=cfg(device=False, shared_time_place=2, shared_time_servers=[IP]))
        self.assertEqual((out["code"], self.asked), ("partner", []))

    def test_unsinn_abgelehnt(self):
        for kind, link in (("gpsd", "lan"), ("chrony", "lora"), (None, None), (["chrony"], "lan")):
            with self.assertRaises(netgps.NetGpsError):
                self.check(reply(), kind=kind, link=link)

    def test_echtes_paket(self):
        with FakeNtp(offset=0.02, stratum=1, refid=b"GPS\0") as ntp, mock.patch.dict(os.environ, {owndevices.NTP_PORT_ENV: str(ntp.port),
                                                                                "OUTBOUND_TARGETS": "loopback"}):
            out = netgps.check("127.0.0.1", "other", "wlan", cfg(device=False), {"synchronised": True}, pause=0)
        self.assertEqual((out["code"], ntp.hits), ("ok", netgps.QUERIES))
        self.assertAlmostEqual(out["offset_s"], 0.02, delta=0.01)
        self.assertLess(out["ref_age_s"], 5)


class SettingsTest(unittest.TestCase):
    def test_feld(self):
        for good in ([{"address": IP, "kind": "chrony", "link": "wlan"}], [{"address": IP, "kind": "chrony", "link": "wlan", "server": OWN}]):
            self.assertEqual(settings.validate({netgps.KEY: good})[netgps.KEY], good)
        self.assertEqual(settings.FIELDS[netgps.KEY]["default"], [])
        for bad in ("x", [IP], [{"address": "8.8.8.8"}], [{"address": "pi.example.net"}], [{"address": IP, "kind": "gpsd"}],
                    [{"address": IP, "server": "8.8.8.8"}], [{"address": IP, "server": "127.0.0.1"}], [{"address": IP, "server": "pi"}],
                    [{"address": f"192.168.1.{n}"} for n in range(5)]):
            with self.subTest(bad=bad), self.assertRaises(settings.ValidationError):
                settings.validate({netgps.KEY: bad})

    def test_beginnt_mit_nur_beobachten(self):
        for kind, xleave in (("ntpgui", True), ("chrony", True), ("other", False)):
            changes = netgps.adopt(cfg(PLAIN, device=False), IP, kind, "lan")
            entry = settings.validate(changes)["ntp_sources"][-1]
            self.assertEqual((entry["host"], entry["noselect"], entry["prefer"], entry["nts"]), (IP, True, False, False))
            self.assertEqual("xleave" in entry["options"], xleave)
            self.assertFalse({"trust", "prefer", "require"} & set(entry["options"].split()))
            self.assertEqual(changes["ntp_sources"][0], PLAIN)

    def test_vorhandener_eintrag_wird_ersetzt(self):
        old = [source(IP, prefer=True, options="trust"), PLAIN, source("Pi.example.net.")]
        changes = netgps.adopt(cfg(*old, device=False), IP, "chrony", "lan", ["pi.example.net", None])
        self.assertEqual([s["host"] for s in changes["ntp_sources"]], [IP, "192.0.2.1"])
        self.assertFalse(changes["ntp_sources"][0]["prefer"])

    def test_hoechstens_vier(self):
        conf = cfg(device=False)
        for n in range(4):
            conf.update(netgps.adopt(conf, f"192.168.1.{40 + n}", "other", "lan"))
        with self.assertRaises(netgps.NetGpsError):
            netgps.adopt(conf, IP, "other", "lan")
        self.assertEqual(len(netgps.adopt(conf, "192.168.1.40", "chrony", "lan")[netgps.KEY]), 4)

    def test_mitzaehlen_und_entfernen(self):
        conf = cfg(PLAIN)
        conf.update(netgps.set_counting(conf, IP, True))
        self.assertEqual([s["noselect"] for s in conf["ntp_sources"]], [False, False])
        self.assertFalse(conf["ntp_sources"][1]["prefer"])
        self.assertEqual(netgps.remove(conf, IP), {"ntp_sources": [PLAIN], netgps.KEY: []})
        with self.assertRaises(netgps.NetGpsError):
            netgps.set_counting(conf, OWN, True)

    def test_von_hand_geloeschte_quelle(self):
        conf = {**cfg(PLAIN), "ntp_sources": [PLAIN]}
        self.assertEqual((netgps.devices(conf), netgps.status(conf, [], {}), netgps.addresses(conf)), ([], [], frozenset()))

    def test_require(self):
        """Nur für ein mitzählendes Gerät neben einer mitzählenden Quelle mit NTS (tests/lab/netgps/driver.py)."""
        def options(*others, counting=True, device=True):
            conf = cfg(*others, counting=counting, device=device)
            return [confgen.source_options(s, conf) for s in conf["ntp_sources"]]
        self.assertIn("require", options(NTS)[-1])
        self.assertIn("require", options(PLAIN, NTS)[-1])
        self.assertNotIn("require", options(PLAIN)[-1])
        self.assertNotIn("require", options(NTS, counting=False)[-1])
        self.assertNotIn("require", options({**NTS, "noselect": True})[-1])
        self.assertTrue(all("require" not in row for row in options(PLAIN, NTS)[:-1]))
        self.assertEqual(options(PLAIN, NTS, device=False), options(PLAIN, NTS)[:-1])
        lines = confgen.render_chrony(cfg(NTS, counting=True), {}, warn=lambda *_a: None)
        self.assertRegex(lines, rf"(?m)^server {IP} .*minpoll 2 maxpoll 4 xleave require$")

    def test_gemeinsame_optionen_gelten_nicht(self):
        conf = cfg(PLAIN, counting=True, ntp_source_options="iburst nts prefer trust noselect require")
        self.assertEqual(confgen.source_options(conf["ntp_sources"][-1], conf), "iburst minpoll 2 maxpoll 4 xleave".split())
        self.assertIn("noselect", confgen.source_options(conf["ntp_sources"][0], conf))

    def test_mitzaehlen_trotz_noselect_im_optionsfeld(self):
        conf = cfg(PLAIN)
        conf["ntp_sources"][-1]["options"] += " noselect"
        conf.update(netgps.set_counting(conf, IP, True))
        self.assertNotIn("noselect", confgen.source_options(conf["ntp_sources"][-1], conf))

    def test_als_peer_bleibt_es_das_geraet(self):
        conf = cfg(PLAIN, counting=True)
        conf["ntp_sources"][-1]["type"] = "peer"
        self.assertEqual(netgps.addresses(conf), {IP})
        self.assertTrue(sharedtime.is_own(sharedtime.mark([{**live(), "mode": "="}], conf)[0]))

    def test_folgen(self):
        def found(before, address=IP):
            return netgps.effects(before, {**before, **netgps.adopt(before, address, "ntpgui", "lan")}, True)
        self.assertEqual(found(cfg(source(IP, nts=True), device=False)), ["replaced", "nts_lost", "none_left"])
        self.assertEqual(found(cfg(source(IP), PLAIN, device=False)), ["replaced"])
        self.assertEqual(found(cfg(PLAIN, device=False)), [])
        self.assertEqual(found(cfg(device=False)), [])
        for sources, extra, want in (((), {}, ["none_left"]), ((PLAIN,), {}, []), ((), {"gps_enable": True}, []),
                                     ((), {"gps_enable": True, "gps_select": "noselect"}, ["none_left"])):
            conf = cfg(*sources, counting=True, **extra)
            self.assertEqual(netgps.effects(conf, {**conf, **netgps.set_counting(conf, IP, False)}), want)

    def test_hinweise_zur_lage(self):
        self.assertEqual(netgps.hints(cfg(PLAIN, source("192.0.2.2"))), [])
        self.assertEqual(netgps.hints(cfg(PLAIN, {**NTS, "noselect": True})), ["few"])
        self.assertEqual(netgps.hints(cfg(NTS, PLAIN, ntp_minsources=2)), ["minsources", "nts"])
        self.assertEqual(netgps.hints(cfg({**source("pool.example.org"), "type": "pool"})), [])


class StatusTest(unittest.TestCase):
    def setUp(self):
        netgps._SEEN.clear()

    def state(self, row, synced=True, link="lan", **conf):
        sources = [row] if row else []
        return netgps.status(cfg(PLAIN, link=link, **conf), sources, {"synchronised": synced}, NOW, frozenset({OWN}))[0]

    def test_zustaende(self):
        for want, row in (("ok", live()), ("waiting", None), ("waiting", live(reach=0, tx=1, rx=0)),
                          ("no_answer", live(reach=0, tx=2, rx=0)), ("no_answer", {**live(reach=0), "ntp": None}),
                          ("unsynced", live(reach=0, stratum=0, leap="Not synchronised")), ("no_gps", live(stratum=2, refid="C0000201")),
                          ("loop", live(stratum=2, refid="C0A8010A")), ("lost", live(age=360)), ("lost", live(stratum=10, refid="7F7F0101")),
                          ("ok", live(age=299)), ("false", live(state="x", offset=0.4)), ("off", live(offset=-0.02))):
            with self.subTest(want=want, row=row):
                netgps._SEEN.clear()
                got = self.state(row)
                self.assertEqual(got["state"], want)
                self.assertEqual(got["can_count"], want == "ok")
        self.assertEqual(self.state(live(offset=0.02), link="wlan")["state"], "ok")
        self.assertEqual(self.state(live(offset=0.06), link="wlan")["state"], "off")

    def test_unsynchroner_server_urteilt_nicht(self):
        for offset in (0.4, 7200, -7200):       # die Referenzzeit zählt nach der Uhr des Geräts
            out = self.state(live(offset=offset, age=1 + offset), synced=False)
            self.assertEqual((out["state"], out["can_count"]), ("server_off", True), offset)
        self.assertEqual(self.state(live(offset=0.001), synced=False)["state"], "ok")
        self.assertEqual(round(self.state(live(age=360))["age_s"]), 360)

    def test_uhr_ohne_stellrecht(self):
        """chronyd misst gegen seine eigene, schon berichtigte Zeit. Um den Rest geht die Systemuhr nach."""
        row = netgps.status(cfg(PLAIN), [live(age=-3599)], {"synchronised": True, "system_time_offset": 3600.0}, NOW, frozenset())[0]
        self.assertEqual((row["state"], round(row["age_s"], 2)), ("ok", 1.0))

    def test_sehr_alte_referenzzeit(self):
        for days, shown in ((29, True), (31, False), (400, False)):
            out = self.state(live(age=days * 86400))
            self.assertEqual((out["state"], out["can_count"], out["age_s"] is not None), ("lost", False, shown))
        self.assertIsNone(self.state(live(stratum=10, refid="7F7F0101"))["age_s"])

    def test_schleife_im_docker_netz(self):
        """Der Container kennt nur 172.x: Es zählt die beim Einrichten gemerkte Adresse oder die der Anfrage."""
        row, conf = live(state="*", stratum=2, refid="C0A8010A"), cfg(PLAIN, counting=True)
        bridge = {"return_value": ["172.18.0.2"]}
        with mock.patch.object(loopguard, "interface_addresses", **bridge), mock.patch.object(owndevices, "server_ip", return_value=""):
            def state(host=""):
                return [(d["state"], d["loop_checked"]) for d in netgps.status(conf, [row], {"synchronised": True}, NOW, host=host)]
            self.assertEqual(state(), [("no_gps", False)])
            self.assertEqual(state(OWN), [("loop", True)])
            conf[netgps.KEY][0]["server"] = OWN
            self.assertEqual(state(), [("loop", True)])
            self.assertEqual([h["key"] for h in netgps.insights(conf, [row], {"synchronised": True})], ["netgps:loop"])

    def test_synchron_und_metriken_ohne_adresse(self):
        conf = cfg(PLAIN, counting=True)
        rows = sharedtime.mark([live(state="*"), live(state="-", name="192.0.2.1")], conf)
        out = insights.build({"chrony_running": True, "sources": rows, "tracking": {"synchronised": True, "stratum": 2, "ref_name": IP}}, conf)
        self.assertEqual([r["title"] for r in out if r["key"] == "synced"], ["Synchron mit GPS im Netz"])
        self.assertNotIn(IP, json.dumps(out))
        with mock.patch.object(chrony, "detailed_sources", return_value=rows):
            text = server.build_metrics()
        self.assertIn('ntpgui_source_selected{source="netgps"', text)
        self.assertIn('source="192.0.2.1"', text)
        self.assertNotIn(IP, text)

    def test_ausfall_nach_zwei_anfragen(self):
        states = [self.state(live(tx=tx, rx=rx))["state"] for tx, rx in ((40, 40), (41, 40), (42, 40), (43, 41), (1, 1), (3, 1))]
        self.assertEqual(states, ["ok", "ok", "no_answer", "ok", "ok", "no_answer"])

    def test_hinweise_ohne_adresse(self):
        rows = netgps.insights(cfg(PLAIN, counting=True), [live(tx=9, rx=0, reach=0)], {"synchronised": True})
        self.assertEqual([(r["key"], r["level"]) for r in rows], [("netgps:no_answer", "warn")])
        self.assertNotIn(IP, json.dumps(rows))
        self.assertEqual(netgps.insights(cfg(PLAIN), [{**live(), "ntp": None}], {"synchronised": True}), [])
        self.assertEqual({s for s in netgps.PROBLEMS}, set(netgps._INSIGHT))

    def test_kein_zweiter_hinweis_mit_adresse(self):
        conf = cfg(PLAIN)
        for device, count in ((live(reach=0), 0), (live(reach=0, name="192.0.2.1"), 1)):
            status = {"chrony_running": True, "sources": sharedtime.mark([device], conf), "tracking": {"synchronised": True}}
            self.assertEqual(json.dumps(insights.build(status, conf), ensure_ascii=False).count(f"{device['name']} antwortet nicht"), count)

    def test_ohne_geraet_keine_abfrage(self):
        with mock.patch.object(clientinfo, "ntp_query") as query, mock.patch.object(chrony, "detailed_sources") as sources:
            before = threading.active_count()
            self.assertEqual(server.netgps_payload(None)["devices"], [])
            self.assertEqual(netgps.insights(cfg(device=False), [], {}), [])
            query.assert_not_called()
            sources.assert_not_called()
            self.assertEqual(threading.active_count(), before)


class WitnessTest(unittest.TestCase):
    """Beide Empfänger hören denselben Störsender: Das Gerät bestätigt das örtliche GPS nie."""

    def rows(self, conf):
        good = {"state": "+", "auth": {"mode": "NTS"}, "authenticated": True, "samples": 8}
        gps, other = {**live(), **good}, {**live(name="192.0.2.1", stratum=2, refid="C0000205"), **good}
        for row in (gps, other):
            row["ntp"].update(root_delay=0.001, peer_delay=0.001, root_dispersion=0.0001, peer_dispersion=0.0001)
        return sharedtime.mark([gps, other], conf)

    def test_stoerungserkennung_und_fehlergrenze(self):
        gps, other = self.rows(cfg(PLAIN, counting=True))
        self.assertTrue(gps["netgps"] and sharedtime.is_own(gps))
        self.assertFalse(sharedtime.is_own(other))
        self.assertIsNone(gpsquality.nts_distance([gps]))
        self.assertIsNotNone(gpsquality.nts_distance([other]))
        self.assertEqual([gnssguard.Guard().count_others({}, rows, set()) for rows in ([gps], [gps, other])], [0, 1])

    def test_stoerungserkennung_vergleicht_nicht(self):
        gps, other = self.rows(cfg(PLAIN, counting=True))
        with_gps, alone = (json.dumps(gnssguard.observation(NOW, {}, rows, {}, "GPS", None), default=str, sort_keys=True)
                           for rows in ([gps, other], [other]))
        self.assertEqual(with_gps, alone)

    def test_kalibrierung(self):
        conf = cfg(PLAIN, counting=True)
        sample = {"t": 1, "sources": {IP: {"k": "^", "s": "+", "o": 0.0}, "192.0.2.1": {"k": "^", "s": "-", "o": 0.0}}}
        out = sharedtime.without_partners([sample], conf)
        self.assertEqual(out[0]["sources"], {"192.0.2.1": {"k": "^", "s": "-", "o": 0.0}})
        self.assertIn(IP, sample["sources"])
        same = [sample]
        self.assertIs(sharedtime.without_partners(same, cfg(device=False)), same)
        gps, other = self.rows(conf)
        self.assertEqual(autocal.summarize_sources([gps, other], "GPS"), autocal.summarize_sources([other], "GPS"))

    def test_kalibrierung_wenn_das_geraet_gewaehlt_ist(self):
        """chrony führt fremde Quellen dann als „-“, weil sie weiter weg sind. Zum Vergleich taugen sie trotzdem."""
        conf = cfg(PLAIN, counting=True)
        def row(state, name, error, **extra):
            return {**live(state=state, name=name), "error": error, **extra}
        rows = sharedtime.mark([row("*", IP, 0.0002), row("-", "192.0.2.1", 0.01), row("-", "192.0.2.2", 0.02), row("-", "192.0.2.3", 0.2),
                                row("x", "192.0.2.4", 0.01)], conf)
        self.assertEqual([sharedtime.is_used(r) and not sharedtime.is_own(r) for r in rows], [False, True, True, False, False])
        self.assertEqual(autocal.summarize_sources(rows, "GPS")["current_network"], 2)
        plain = sharedtime.mark([row("+", IP, 0.0002), row("*", "192.0.2.1", 0.01), row("-", "192.0.2.2", 0.02)], conf)
        self.assertFalse(any("alternate" in r for r in plain))
        def values(state):
            return {IP: {"k": "^", "s": state, "o": 0.0}, "192.0.2.1": {"k": "^", "s": "-", "o": 0.0}, "192.0.2.4": {"k": "^", "s": "x", "o": 9.0},
                    "GPS": {"k": "#", "s": "-", "o": 0.1}}
        for state, want in (("*", "+"), ("+", "-")):
            out = sharedtime.without_partners([{"t": 1, "sources": values(state)}], conf)[0]["sources"]
            self.assertEqual({n: v["s"] for n, v in out.items()}, {"192.0.2.1": want, "192.0.2.4": "x", "GPS": "-"})

    def test_autopilot(self):
        conf = cfg(PLAIN, counting=True)
        with mock.patch("peers.list_raw", return_value=[]):
            self.assertIn(IP, autopilot.own_servers(conf))
        out = autopilot.judge_sources(conf, {"status": "ok", "sources": []}, {}, [], set())
        self.assertEqual(out[autopilot.subject_of(conf["ntp_sources"][-1])], {"propose": False, "expire": True})

    def test_gleiche_quelle_ist_keine_schleife(self):
        gps, _other = self.rows(cfg(PLAIN, counting=True))
        tracking = {"stratum": 1, "ref_id": "47505300", "ref_time": NOW - 1, "synchronised": True}
        self.assertIsNone(loopguard.assess(gps, {OWN}, tracking))
        self.assertIsNotNone(loopguard.assess(gps, {IP}, tracking))


class SnippetTest(unittest.TestCase):
    def test_nur_gps_und_nur_dieser_server(self):
        for pps in (False, True):
            conf = netgps.chrony_conf(OWN, pps)
            self.assertEqual(re.findall(r"(?m)^allow.*$", conf), [f"allow {OWN}"])
            self.assertNotRegex(conf, r"(?m)^(server|pool|peer|local|sourcedir|confdir)")
            self.assertEqual("/dev/pps0" in conf, pps)
            block = netgps.snippet(OWN, pps)
            self.assertIn(conf, block)
            self.assertLess(block.index("cp -n /etc/chrony/chrony.conf"), block.index("tee /etc/chrony/chrony.conf"))
            self.assertNotRegex(block, r"-G|0\.0\.0\.0")     # gpsd bleibt lokal

    def test_adresse_aus_der_anfrage(self):
        for host, want in ((f"{OWN}:8080", OWN), ("ntp.example.net", ""), ("8.8.8.8", ""), ("localhost:8080", ""), ("127.0.0.1", ""),
                           ("[fd00::3]:8080", "fd00::3"), ("[kaputt", ""), (None, ""), ("$(reboot)", "")):
            self.assertEqual(netgps.host_address(host), want, host)


class DiagnosticsTest(unittest.TestCase):
    def test_nur_die_anzahl(self):
        with mock.patch.object(settings, "values", return_value=cfg(PLAIN)):
            out = diagnostics._collect_settings(cfg(PLAIN), {})
        self.assertEqual(out["values"][netgps.KEY], {"anzahl": 1})


class ApiTest(unittest.TestCase):
    setUpClass = classmethod(einst.VorschauEndpunktTest.setUpClass.__func__)
    tearDownClass = classmethod(einst.VorschauEndpunktTest.tearDownClass.__func__)
    basic = einst.VorschauEndpunktTest.basic

    def setUp(self):
        self.good = {"address": IP, "kind": "ntpgui", "link": "lan", "ok": True, "code": "ok"}
        self.row = live()
        self.events = []
        for patch in (mock.patch.object(netgps, "check", side_effect=lambda *_a, **_k: dict(self.good)),
                      mock.patch.object(chrony, "detailed_sources", side_effect=lambda: [self.row]),
                      mock.patch.object(chrony, "tracking", return_value={"synchronised": True}),
                      mock.patch.object(netgps, "own_addresses", return_value=frozenset({OWN})),
                      mock.patch.object(netgps, "_age", return_value=1.0),
                      mock.patch.object(server, "trigger_reload", return_value=True),
                      mock.patch.object(server.events, "emit", side_effect=lambda *a, **k: self.events.append((a, k)))):
            patch.start()
            self.addCleanup(patch.stop)
        netgps._SEEN.clear()
        netgps.forget()
        settings.save({}, list(netgps.KEYS))
        self.addCleanup(lambda: settings.save({}, list(netgps.KEYS)))

    def call(self, method="POST", want=200, **body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, "/api/netgps", body=json.dumps(body).encode() if method == "POST" else None,
                     headers={"Content-Type": "application/json", **self.basic()})
        answer = conn.getresponse()
        status, payload = answer.status, json.loads(answer.read())
        conn.close()
        self.assertEqual(status, want, payload)
        return payload

    def send(self, action, **extra):
        return self.call(action=action, address=IP, kind="ntpgui", link="lan", **extra)

    def test_ganzer_weg(self):
        before = settings.saved_values()
        out = self.send("check")
        self.assertIn(f"+server {IP} iburst minpoll 2 maxpoll 4 xleave noselect", out["preview"]["files"][0]["diff"])
        self.assertEqual(settings.saved_values(), before)
        self.assertTrue(self.send("apply")["restart"])
        data = self.call("GET")
        self.assertEqual([(d["address"], d["state"], d["counting"], d["can_count"]) for d in data["devices"]], [(IP, "ok", False, True)])
        self.assertTrue(data["undo"])
        self.assertTrue(self.send("count", preview=True)["preview"]["files"][0]["diff"])
        self.assertFalse(self.call("GET")["devices"][0]["counting"])
        self.send("count")
        self.assertTrue(self.call("GET")["devices"][0]["counting"])
        self.call(action="undo")
        self.assertFalse(self.call("GET")["devices"][0]["counting"])
        self.assertEqual(self.call(want=409, action="undo")["reason"], "undo_gone")
        self.send("remove")
        self.assertEqual(self.call("GET")["devices"], [])
        self.assertEqual(settings.values()["ntp_sources"], settings.FIELDS["ntp_sources"]["default"])
        self.assertNotIn(IP, json.dumps(self.events, default=str))

    def test_rueckgaengig_stellt_den_standard_her(self):
        self.send("apply")
        self.assertIn("ntp_sources", settings.saved_values())
        self.call(action="undo")
        self.assertFalse(set(netgps.KEYS) & set(settings.saved_values()))

    def test_rueckgaengig_nur_auf_den_eigenen_stand(self):
        self.send("apply")
        settings.save({"ntp_sources": [*settings.values()["ntp_sources"], PLAIN]})
        self.assertFalse(self.call("GET")["undo"])
        self.call(want=409, action="undo")
        self.assertIn(PLAIN, settings.values()["ntp_sources"])

    def test_rueckgaengig_umgeht_die_pruefung_nicht(self):
        for action in ("apply", "count", "observe"):
            self.send(action)
        self.row = live(state="x", offset=0.4)
        self.assertEqual(self.call(want=409, action="undo")["reason"], "not_ready")
        self.assertFalse(self.call("GET")["devices"][0]["counting"])
        self.row = live()
        self.assertEqual(self.call(action="undo")["effects"], [])
        self.assertTrue(self.call("GET")["devices"][0]["counting"])

    def test_entferntes_geraet_kommt_nur_beobachtet_zurueck(self):
        for action in ("apply", "count", "remove"):
            self.send(action)
        self.assertEqual(self.call(action="undo")["effects"], ["held"])
        self.assertFalse(self.call("GET")["devices"][0]["counting"])

    def test_warnung_vor_der_letzten_quelle(self):
        settings.save({"ntp_sources": [source(IP, nts=True)]})
        self.assertEqual(self.send("check")["effects"], ["replaced", "nts_lost", "none_left"])
        self.send("apply")
        self.send("count")
        self.assertEqual(self.send("observe", preview=True)["effects"], ["none_left"])
        self.assertEqual(self.send("remove", preview=True)["effects"], ["none_left"])

    def test_adresse_dieses_servers_wird_gemerkt(self):
        self.assertEqual(self.call(want=409, action="check", address=IP, kind="ntpgui", link="lan", server="pi")["reason"], "server")
        self.send("apply", server=OWN)
        self.assertEqual(settings.values()[netgps.KEY][0]["server"], OWN)
        self.assertEqual(self.call("GET")["server_ip"], OWN)

    def test_von_hand_geloeschtes_geraet_ist_vergessen(self):
        self.send("apply")
        before = settings.values()["ntp_sources"]
        result = settings.save({"ntp_sources": [PLAIN]})
        self.assertEqual((settings.saved_values().get(netgps.KEY), result["changed"], "warnings" in result),
                         (None, ["ntp_sources", netgps.KEY], False))
        settings.save({"ntp_sources": [PLAIN, source(IP)]})
        self.assertEqual(self.call("GET")["devices"], [])
        settings.save({"ntp_sources": before, netgps.KEY: [{"address": IP}]})
        settings.reset(["ntp_sources"])
        self.assertNotIn(netgps.KEY, settings.saved_values())

    def test_name_statt_adresse_wird_gemeldet(self):
        self.send("apply")
        rows = settings.values()["ntp_sources"]
        out = settings.save({"ntp_sources": [{**s, "host": "gps-pi.example.net"} if s["host"] == IP else s for s in rows]})
        self.assertEqual(len(out["warnings"]), 1)
        self.assertNotIn(IP, out["warnings"][0])

    def test_nur_die_geraeteliste_startet_auch_neu(self):
        """Von ihr hängt „require“ in der chrony.conf ab."""
        self.send("apply")
        self.assertTrue(settings.save({}, [netgps.KEY])["restart"])

    def test_nicht_uebernommen(self):
        before = settings.saved_values()
        self.good.update(ok=False, code="unsynced")
        self.assertIsNone(self.send("check")["preview"])
        out = self.call(want=409, action="apply", address=IP, kind="ntpgui", link="lan")
        self.assertEqual((out["reason"], settings.saved_values()), ("unsynced", before))

    def test_mitzaehlen_nur_mit_gps(self):
        self.send("apply")
        self.row = live(stratum=2, refid="C0000201")
        self.assertEqual(self.call(want=409, action="count", address=IP)["reason"], "not_ready")
        self.assertEqual(self.call(want=409, action="count", address=OWN)["reason"], "gone")
        self.assertEqual(self.call(want=400, action="trust", address=IP)["reason"], "input")

    def test_zwischendurch_geaendert(self):
        def meanwhile(*_a, **_k):
            settings.save({"ntp_sources": [PLAIN]})
            return dict(self.good)
        with mock.patch.object(netgps, "check", side_effect=meanwhile):
            self.assertEqual(self.call(want=409, action="apply", address=IP)["reason"], "changed")
        self.assertEqual(settings.values()["ntp_sources"], [PLAIN])

    def test_eigene_chrony_conf(self):
        with mock.patch.object(confgen, "CUSTOM_CHRONY", __file__):
            self.assertEqual(self.call("GET")["blocked"], "custom")
            self.assertEqual(self.call(want=409, action="apply", address=IP)["reason"], "custom")


def flat(node, prefix=""):
    for key, value in node.items():
        if isinstance(value, dict):
            yield from flat(value, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}", value


class TextTest(unittest.TestCase):
    def test_jede_kennung_in_beiden_sprachen(self):
        want = [f"state.{s}" for s in (*netgps.PROBLEMS, "ok", "waiting", "lost_plain", "server_off")]
        want += [f"result.{c}" for c in ("address", "blocked", "name", "self", "partner", "unsynced", "no_answer", "loop", "far", "server_off", "off", "ok_other",
                                         "no_gps", "lost", "lost_plain", "ok")]
        want += [f"error.{r}" for r in ("custom", "changed", "full", "gone", "not_ready", "undo_gone", "unknown", "offline", "server")]
        want += [f"effect.{e}" for e in ("replaced", "nts_lost", "none_left", "held")]
        want += [f"hint.{h}" for h in ("few", "minsources", "nts")] + [f"kind.{k}" for k in netgps.KINDS] + [f"link.{k}" for k in netgps.LINKS]
        catalogs = [dict(flat(json.loads((STATIC / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["pages"]["netgps"])) for lang in ("de", "en")]
        for texts in catalogs:
            for key in want:
                with self.subTest(key=key):
                    self.assertTrue(texts.get(key))
        self.assertEqual(set(catalogs[0]), set(catalogs[1]))

    def test_kein_schluessel_fehlt_oder_bleibt_uebrig(self):
        code = (STATIC / "js" / "pages" / "netgps.js").read_text(encoding="utf-8")
        texts = dict(flat(json.loads((STATIC / "i18n" / "de.json").read_text(encoding="utf-8"))["pages"]["netgps"]))
        for key in texts:
            head = key.rsplit(".", 1)[0]
            used = f'"{key}"' in code or f"`{head}." in code or f'steps("{head}"' in code or head in ("kind", "link", "error")
            with self.subTest(key=key):
                self.assertTrue(used)
        for key in re.findall(r'\bk\("([\w.]+)"', code):
            with self.subTest(key=key):
                self.assertIn(key, texts)


if __name__ == "__main__":
    unittest.main()
