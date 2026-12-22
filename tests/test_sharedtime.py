"""Woher die Zeit wirklich kommt (sharedtime.py): jeder Zustand, seine Wirkung und die Partner als Nicht-Referenz.

* reference_state: jede Zeile der Reihenfolge, Grenze 180 s, ohne Quellenliste keine Aussage.
* /readyz, Kurzzustand, Verlauf, Tagesbericht, Hinweise und PTP je Zustand – alle lesen denselben Wert.
* Partner sind keine Messreferenz (GPS-Prüfung, Kalibrierung, Freilauf-Test, NTS-Abstand) und keine Schleife.
* Zusatzfelder nur in GET /api/v1/summary; alte und neue Version verstehen sich.
* Name und Host eines eigenen Servers fehlen in Diagnosepaket und Benachrichtigung.
"""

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

import autocal  # noqa: E402
import backup  # noqa: E402
import chrony  # noqa: E402
import diagnostics  # noqa: E402
import egress  # noqa: E402
import gnssguard  # noqa: E402
import gpsquality  # noqa: E402
import history  # noqa: E402
import holdover  # noqa: E402
import insights  # noqa: E402
import loopguard  # noqa: E402
import notify  # noqa: E402
import peers  # noqa: E402
import ptp  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import sharedtime  # noqa: E402
import store  # noqa: E402
import summary  # noqa: E402
import timeline  # noqa: E402

PARTNER = "192.168.1.20"
OTHER = "192.0.2.10"
KEY = "ntpg_" + "A" * 8 + "b" * 24
SHARED = {"shared_time_servers": [PARTNER], "shared_time_place": 2}
ORPHAN = {"local_orphan": True, "serve_unsynced": True, "local_stratum": 10}
SYNCED = {"ref_id": "C0A80114", "ref_name": PARTNER, "stratum": 3, "leap_status": "Normal", "synchronised": True,
          "local_reference": False, "system_time_offset": 0.0004, "root_delay": 0.010, "root_dispersion": 0.002,
          "ref_time": 1_790_000_000.0}
LOCAL = dict(SYNCED, ref_id="7F7F0101", stratum=10, synchronised=False, local_reference=True)
UNSYNCED = dict(SYNCED, ref_id="00000000", stratum=0, synchronised=False, leap_status="Not synchronised")
PEER_NEW = {"schema_version": 1, "verdict": "good", "state": "good", "hints": 0, "stratum": 1, "offset_s": 1.2e-6,
            "error_bound_s": 3.4e-5, "reference": "PPS", "gps_fix": True, "holdover": False, "version": "1.17.0",
            "generated": 1790000000, "ready": True, "own_source": True, "place": 1}
PEER_OLD = {k: v for k, v in PEER_NEW.items() if k not in summary.PEER_FIELDS}


def src(name, state="*", mode="^", partner=False, **extra):
    out = {"name": name, "state": state, "mode": mode, "reach": 0o377, "offset": 0.0001, **extra}
    if partner:
        out["partner"] = True
    return out


FOLLOWS = [src(PARTNER, partner=True)]


def info(age=10.0, ready=True, own=True):
    return {PARTNER: {"age_s": age, "ready": ready, "own_source": own}}


class ReferenceStateTest(unittest.TestCase):
    def state(self, tracking=SYNCED, sources=FOLLOWS, cfg=SHARED, partner=None):
        return sharedtime.reference_state(tracking, sources, cfg, partner)

    def test_ohne_partner(self):
        own = [src(OTHER)]
        self.assertIsNone(self.state({}, own, {}))
        self.assertIsNone(self.state(None, own, {}))
        self.assertEqual(self.state(LOCAL, own, {}), "island")
        self.assertEqual(self.state(UNSYNCED, own, {}), "none")
        self.assertEqual(self.state(SYNCED, [src(OTHER, "-"), src("GPS", "?", "#")], {}), "holdover")
        self.assertEqual(self.state(SYNCED, own, {}), "own")
        self.assertEqual(self.state(dict(SYNCED, stratum=12), own, {}), "own", "ohne Orphan wie bisher")

    def test_ohne_quellenliste_keine_aussage(self):
        for sources in ([], None, ["kaputt", None]):
            self.assertIsNone(self.state(SYNCED, sources, {}))
        self.assertEqual(self.state(LOCAL, [], {}), "island", "dafür genügt tracking")

    def test_orphan_folgender_ist_insel(self):
        own = [src(OTHER)]
        self.assertEqual(self.state(dict(SYNCED, stratum=11), own, ORPHAN), "island")
        self.assertEqual(self.state(dict(SYNCED, stratum=11), [], ORPHAN), "island")
        self.assertEqual(self.state(dict(SYNCED, stratum=10), own, ORPHAN), "own", "Grenze: größer, nicht gleich")
        self.assertEqual(self.state(dict(SYNCED, stratum=11), own, dict(ORPHAN, serve_unsynced=False)), "own")
        self.assertEqual(self.state(dict(SYNCED, stratum=11), own, dict(ORPHAN, local_orphan=False)), "own")

    def test_eigene_quelle_neben_dem_partner(self):
        for state in ("+", "-"):
            self.assertEqual(self.state(sources=FOLLOWS + [src("GPS", state, "#")]), "own")
        for state in ("?", "x", "~"):
            self.assertEqual(self.state(sources=FOLLOWS + [src(OTHER, state)], partner=info()), "partner")
        self.assertEqual(self.state(sources=[src(PARTNER, "+", partner=True), src(OTHER)]), "own")

    def test_partner_mit_hohem_stratum_ist_insel(self):
        self.assertEqual(self.state(dict(SYNCED, stratum=10), partner=info()), "island")
        self.assertEqual(self.state(dict(SYNCED, stratum=9), partner=info()), "partner")

    def test_freilaufender_partner_neben_eigenen_quellen(self):
        """Gewählt zählt: Folgt die Uhr der Freilaufzeit, ändern erreichbare eigene Quellen daran nichts."""
        free = dict(SYNCED, stratum=11)
        for state in ("+", "-"):
            self.assertEqual(self.state(free, FOLLOWS + [src(OTHER, state)]), "island")
        self.assertEqual(self.state(dict(SYNCED, stratum=9), FOLLOWS + [src(OTHER, "-")]), "own")
        elsewhere = dict(free, ref_name=OTHER, ref_id="C000020A")
        self.assertEqual(self.state(elsewhere, [src(PARTNER, "-", partner=True), src(OTHER)]), "own", "hohes eigenes Stratum")
        self.assertEqual(self.state(free, []), "island", "tracking nennt den Partner")
        self.assertEqual(self.state(dict(free, ref_name="server1.example.org"), []), "island", "über die Referenz-ID")
        self.assertIsNone(self.state(elsewhere, []))
        self.assertIsNone(self.state(dict(free, ref_id="", ref_name=""), []))
        self.assertEqual(self.state(free, [src(PARTNER, "-"), src(OTHER, "-")]), "holdover")

    def test_auskunft_des_partners(self):
        for ready, own, want in ((True, True, "partner"), (False, True, "partner"), (True, False, "partner"),
                                 (True, None, "partner"), (None, True, "partner"), (False, False, "partner_lost"),
                                 (None, None, "partner_unknown"), (False, None, "partner_unknown"),
                                 (None, False, "partner_unknown")):
            with self.subTest(ready=ready, own=own):
                self.assertEqual(self.state(partner=info(ready=ready, own=own)), want)
        self.assertEqual(self.state(), "partner_unknown")
        self.assertEqual(self.state(partner={OTHER: info()[PARTNER]}), "partner_unknown")

    def test_frisch_bis_180_sekunden(self):
        self.assertEqual(self.state(partner=info(180.0)), "partner")
        self.assertEqual(self.state(partner=info(180.1)), "partner_unknown")
        self.assertEqual(self.state(partner=info(180.0, False, False)), "partner_lost")
        self.assertEqual(self.state(partner=info(181.0, False, False)), "partner_unknown")
        for age in (-1.0, None, True, "10", float("nan")):
            self.assertEqual(self.state(partner=info(age)), "partner_unknown")

    def test_adressen(self):
        self.assertEqual(sharedtime.partner_addresses({}), frozenset())
        self.assertEqual(sharedtime.partner_addresses(None), frozenset())
        self.assertEqual(sharedtime.partner_addresses({"shared_time_servers": PARTNER}), frozenset())
        cfg = {"shared_time_servers": [PARTNER, "::ffff:10.0.0.5", "FD00::1", "zeit.example.org", None]}
        self.assertEqual(sharedtime.partner_addresses(cfg), {PARTNER, "10.0.0.5", "fd00::1"})
        self.assertEqual([sharedtime.place({"shared_time_place": v}) for v in (0, 1, 5, 6, True, "1", None)],
                         [None, 1, 5, None, None, None, None])

    def test_kennzeichen_aus_chronyc(self):
        text = f"^,*,{PARTNER},2,6,377,12,0.0001,0.0001,0.001\n^,-,{OTHER},2,6,377,12,0.0001,0.0001,0.001\n"
        with mock.patch.object(chrony, "run", lambda *a, **k: text if "sources" in a else ""):
            with mock.patch.object(settings, "values", return_value=SHARED):
                self.assertEqual([s.get("partner") for s in chrony.merged_sources()], [True, None])
                self.assertEqual([s.get("partner") for s in chrony.detailed_sources()], [True, None])
            with mock.patch.object(settings, "values", return_value={}):
                self.assertFalse(any("partner" in s for s in chrony.sources()))
            with mock.patch.object(settings, "values", side_effect=OSError("kaputt")):
                self.assertEqual(len(chrony.sources()), 2)


class EffectTest(unittest.TestCase):
    """Ein Wert, viele Leser: der Messthread legt den Zustand ab, alle anderen lesen ihn."""

    # Zustand: (tracking, Quellen, Einstellungen, Auskunft, /readyz, source_selected, holdover, own_source)
    CASES = {
        "own": (SYNCED, [src(OTHER)], {}, None, True, True, False, True),
        "partner": (SYNCED, FOLLOWS, SHARED, info(), True, True, False, False),
        "partner_unknown": (SYNCED, FOLLOWS, SHARED, {}, False, False, None, False),
        "partner_lost": (SYNCED, FOLLOWS, SHARED, info(ready=False, own=False), False, False, True, False),
        "holdover": (SYNCED, [src(OTHER, "?")], {}, None, False, False, True, False),
        "island": (dict(SYNCED, stratum=11), [src(OTHER)], ORPHAN, None, False, False, True, False),
    }

    def setUp(self):
        self.saved = dict(server._CLOCK_EXTRA)
        self.addCleanup(server._CLOCK_EXTRA.update, self.saved)
        for patch in (mock.patch.object(server.ptp, "status", return_value={"enabled": False}),
                      mock.patch.object(server.holdover.TEST, "running", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)

    def observe(self, name, **extra):
        tracking, sources, cfg, partner = self.CASES[name][:4]
        server._CLOCK_EXTRA.update(t=None, lost=None, since=None, lost_t=None, ref_state=None, ref_t=None)
        for patch in (mock.patch.object(settings, "values", return_value={"history_interval": 10.0, **cfg, **extra}),
                      mock.patch.object(peers, "partner_info", return_value=partner or {}),
                      mock.patch.object(server, "_clock_tracking", return_value=tracking),
                      mock.patch.object(server, "current_insights", return_value=[])):
            patch.start()
            self.addCleanup(patch.stop)
        server.note_clock_extra(tracking, sources)
        return tracking, sources

    def test_bereit_und_kurzzustand(self):
        for name, (*_rest, ready, selected, hold, own) in self.CASES.items():
            with self.subTest(state=name):
                tracking, _sources = self.observe(name)
                self.assertEqual(server.reference_state_now(tracking), name)
                state = server.readiness(tracking, 100.0, server.ready_holdover(), server.ready_reference_state())
                self.assertEqual((state["status"] == "ready", state["source_selected"]), (ready, selected))
                out = server.peer_summary_payload(now=1)
                self.assertIs(out["holdover"], hold)
                self.assertIs(out["ready"], ready)
                self.assertIs(out["own_source"], own)
                self.assertEqual(out["place"], 2 if name.startswith("partner") else None)
                self.assertEqual(out["state"] == "island", name == "island")
                self.assertEqual(server.check_payload(now=1)["state"] == "island", name == "island")

    def test_ohne_beobachtung_wie_bisher(self):
        tracking, _sources = self.observe("own")
        server._CLOCK_EXTRA.update(t=None, lost_t=None)
        self.assertIsNone(server.reference_state_now(tracking))
        out = server.peer_summary_payload(now=1)
        self.assertEqual((out["ready"], out["own_source"], out["holdover"]), (True, None, None))

    def test_alter_zustand_gilt_nicht_nach_einem_wechsel(self):
        self.observe("own")
        server.note_clock_extra(LOCAL, [src(OTHER, "?")])
        self.assertEqual(server.reference_state_now(LOCAL), "island")
        self.assertIsNone(server.reference_state_now(SYNCED), "inzwischen wieder synchron: noch keine Aussage")
        self.assertEqual(server.reference_state_now(UNSYNCED), "none")
        self.assertIsNone(server.reference_state_now({}))

    def ready(self, tracking):
        """(/readyz bereit, „ready“ im Kurzzustand) zum frischen Stand von chronyd."""
        with mock.patch.object(server, "_clock_tracking", return_value=tracking):
            state = server.readiness(tracking, 100.0, server.ready_holdover(), server.ready_reference_state(tracking))
            return state["status"] == "ready", server.peer_summary_payload(now=1)["ready"]

    def test_nicht_bereit_schon_vor_der_naechsten_messung(self):
        """chronyd folgt seit eben einem Server ohne Quelle – das gilt sofort, nicht erst nach einem Messintervall."""
        follows = dict(SYNCED, stratum=11)
        self.observe("own", **ORPHAN)
        self.assertEqual(self.ready(SYNCED), (True, True))
        self.assertEqual(self.ready(follows), (False, False), "vorher eigene Quelle")
        server.note_clock_extra(UNSYNCED, [src(OTHER, "?")])
        self.assertEqual(self.ready(follows), (False, False), "vorher nicht synchron")
        server._CLOCK_EXTRA.update(t=None, lost_t=None, ref_t=None)
        self.assertEqual(self.ready(follows), (False, False), "nach einem Neustart")
        self.observe("partner")
        self.assertEqual(self.ready(SYNCED), (True, True))
        self.assertEqual(server.reference_state_now(follows), "island")
        self.assertEqual(self.ready(follows), (False, False), "Partner hat seine Quelle verloren")

    def test_wechsel_zum_freilaufenden_partner_gilt_sofort(self):
        """Zuletzt trug eine eigene Quelle, jetzt nennt tracking den Partner mit Stratum 10 als Referenz."""
        self.observe("own", **SHARED)
        self.assertEqual(server.reference_state_now(dict(SYNCED, stratum=11)), "island")
        self.assertEqual(server.reference_state_now(dict(SYNCED, ref_name=OTHER, ref_id="C000020A")), "own")

    def test_ohne_aussage_nur_ohne_partner_bereit(self):
        self.observe("partner")
        for step in ("gerade erst synchron", "nie beobachtet"):
            with self.subTest(step):
                if step == "nie beobachtet":
                    server._CLOCK_EXTRA.update(t=None, lost_t=None, ref_t=None)
                else:
                    server.note_clock_extra(UNSYNCED, FOLLOWS)
                self.assertEqual(self.ready(SYNCED), (False, False))
                self.assertIsNone(server.reference_state_now(SYNCED))
                with mock.patch.object(settings, "values", return_value={"history_interval": 10.0}):
                    self.assertEqual(self.ready(SYNCED), (True, True), "ohne Partner wie bisher")

    def test_partner_nur_mit_eintrag_gefragt(self):
        with mock.patch.object(settings, "values", return_value={}), \
                mock.patch.object(peers, "partner_info", side_effect=AssertionError("nicht fragen")):
            self.assertEqual(server.reference_state(SYNCED, [src(OTHER)]), "own")

    def test_unbekannt_beendet_den_freilauf(self):
        self.observe("holdover")
        self.assertIs(server.clock_extra()["holdover"], True)
        with mock.patch.object(settings, "values", return_value=SHARED):
            server.note_clock_extra(SYNCED, FOLLOWS)
        self.assertEqual((server.clock_extra()["holdover"], server.clock_extra()["holdover_seconds"]), (None, None))

    def test_verlauf(self):
        free = {"partner_lost", "holdover", "island"}
        for name, (tracking, sources, cfg, partner, *_rest) in self.CASES.items():
            with self.subTest(state=name), mock.patch.object(chrony, "tracking", return_value=tracking), \
                    mock.patch.object(chrony, "merged_sources", return_value=sources), \
                    mock.patch.object(chrony, "serverstats", return_value={}), \
                    mock.patch.object(chrony, "clients", return_value=[]), \
                    mock.patch.object(server, "reference_state",
                                      side_effect=lambda t, s, c=cfg, p=partner: sharedtime.reference_state(t, s, c, p)):
                sample = server.collect_sample()
                self.assertEqual(sample.get("hold"), 1 if name in free else None)
                self.assertEqual(timeline.sample_state(sample), "holdover" if name in free else "good")
                self.assertEqual(json.loads(backup.sample_json(json.dumps(sample))).get("hold"), sample.get("hold"))
        self.assertEqual(timeline.sample_state({"offset": 0.1, "hold": 1, "sources": {OTHER: {"s": "*"}}}), "crit")

    def test_tagesbericht_zaehlt_freilauf_nicht_als_synchron(self):
        start = 1_790_000_100
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(settings, "DATA_DIR", tmp):
            stores = {"sqlite": history.History(None, path=os.path.join(tmp, "history.json.gz")),
                      "memory": history.History(100, path=None)}
            self.assertEqual([h.backend for h in stores.values()], ["sqlite", "memory"])
            for name, hist in stores.items():
                with self.subTest(backend=name):
                    for i in range(4):
                        sample = {"t": start + i * 10, "offset": 1e-5, "sources": {PARTNER: {"o": 0, "s": "*", "k": "^"}}}
                        hist.add({**sample, "hold": 1} if i < 2 else sample)
                    rows = hist.report_rows(start, start + 60)
                    self.assertEqual([bool(row[2]) for row in rows], [False, False, True, True])

    def test_ptp(self):
        for name, (tracking, sources, cfg, partner, *_rest) in self.CASES.items():
            with self.subTest(state=name):
                props = ptp.grandmaster_properties(tracking, sources, state=name)
                proven = name in ("own", "partner")
                self.assertEqual(props["timeTraceable"], 1 if proven else 0)
                self.assertEqual(props["reason"], "ntp" if proven else "unsynced")
                if not proven:
                    self.assertEqual(props, ptp.grandmaster_properties(UNSYNCED, []))
        self.assertEqual(ptp.grandmaster_properties(SYNCED, FOLLOWS, state=None)["timeTraceable"], 1)

    def test_hinweise(self):
        def keys(state, tracking=SYNCED):
            status = {"chrony_running": True, "tracking": dict(tracking, reference_state=state), "sources": FOLLOWS}
            return {i["key"]: i for i in insights.build(status, {})}
        self.assertEqual(keys("partner_lost")["partner_lost"]["level"], "warn")
        self.assertEqual(keys("partner_lost")["partner_lost"]["title"], "Kein Server hat eine Quelle")
        self.assertNotIn("synced", keys("partner_lost"))
        self.assertEqual(keys("partner_unknown")["partner_unknown"]["level"], "info")
        self.assertEqual(keys("partner_unknown")["partner_unknown"]["title"], "Status des Partners unbekannt")
        self.assertEqual(keys("island")["island"]["level"], "warn")
        self.assertNotIn("synced", keys("island"))
        for state in (None, "own", "partner", "holdover"):
            self.assertIn("synced", keys(state))
            self.assertFalse({"partner_lost", "partner_unknown", "island"} & set(keys(state)))


class NoReferenceTest(unittest.TestCase):
    """Partner zählen nie als Messreferenz."""

    def test_gps_pruefung(self):
        gps = src("GPS", "*", "#", offset=0.2)
        obs = gnssguard.observation(1.0, None, [gps, src(PARTNER, "+", partner=True, offset=0.0)], {}, "GPS")
        self.assertEqual(obs["refs"], [])
        self.assertEqual(obs["gps_offset"], 0.2)
        obs = gnssguard.observation(1.0, None, [src(PARTNER, "+"), src(OTHER, "+", offset=0.003)], {}, "GPS")
        self.assertEqual(len(obs["refs"]), 2)
        count = gnssguard.Guard.count_others
        self.assertEqual(count({}, FOLLOWS, set()), 0)
        self.assertEqual(count({}, FOLLOWS + [src(OTHER, "-")], set()), 1)

    def test_kalibrierung(self):
        nts = {"mode": "NTS"}
        rows = [src(PARTNER, partner=True, auth=nts), src(OTHER, "+", auth=nts)]
        self.assertEqual(autocal.summarize_sources(rows, "GPS"),
                         {"current_network": 1, "current_nts": 1, "gps_used": False})
        ntp = {"root_delay": 0.001, "peer_delay": 0.001}
        self.assertIsNone(gpsquality.nts_distance([src(PARTNER, partner=True, auth=nts, ntp=ntp)]))
        self.assertIsNotNone(gpsquality.nts_distance([src(PARTNER, auth=nts, ntp=ntp)]))

    def test_verlauf_ohne_partner(self):
        point = {"t": 100, "sources": {"GPS": {"o": 0.1, "s": "+", "k": "#"}, PARTNER: {"o": 0.0, "s": "*", "k": "^"},
                                       OTHER: {"o": 0.05, "s": "+", "k": "^"}}}
        samples = [point, None, {"t": 1}]
        self.assertIs(sharedtime.without_partners(samples, {}), samples)
        clean = sharedtime.without_partners(samples, SHARED)
        self.assertEqual(set(clean[0]["sources"]), {"GPS", OTHER})
        self.assertIn(PARTNER, point["sources"], "das Original bleibt")

        class Hist:
            @staticmethod
            def snapshot(_since):
                return [point] * 5
        get = autocal.make_calibration_getter(Hist, lambda: dict(SHARED, gps_refid="GPS"), clock=lambda: 200.0)
        self.assertEqual(get(3600)["reference"]["window_median"], 1)
        get = autocal.make_calibration_getter(Hist, lambda: {"gps_refid": "GPS"}, clock=lambda: 200.0)
        self.assertEqual(get(3600)["reference"]["window_median"], 2)

    def test_eigene_quellen_zaehlen_auch_ohne_mitteln(self):
        """combinelimit 0 führt gute eigene Quellen als „-“. Für das GPS bleiben sie Vergleich, zu weit entfernte nicht."""
        nts = {"authenticated": True, "ntp": {"root_delay": 0.01, "peer_delay": 0.01}}
        rows = [src(OTHER, error=0.018), src("192.0.2.11", "-", error=0.020, **nts), src("192.0.2.12", "-", error=0.2),
                src(PARTNER, "-", error=0.0005), src("GPS", "-", "#", error=0.06)]
        sharedtime.mark(rows, SHARED)
        self.assertEqual([r.get("alternate") for r in rows], [None, True, None, None, None])
        self.assertEqual(autocal.summarize_sources(rows, "GPS"), {"current_network": 2, "current_nts": 1, "gps_used": False})
        self.assertAlmostEqual(gpsquality.nts_distance(rows), 0.01)
        alone = [src(OTHER, error=0.018), src("192.0.2.11", "-", error=0.020)]
        self.assertFalse(any("alternate" in r for r in sharedtime.mark(alone, {})), "ohne Partner mittelt chrony selbst")
        follows = [src(PARTNER, error=0.0005), src(OTHER, "-", error=0.018)]
        self.assertFalse(any("alternate" in r for r in sharedtime.mark(follows, SHARED)))

    def test_verlauf_zaehlt_eigene_quellen_ohne_mitteln(self):
        def sample(chosen):
            states = {name: "*" if name == chosen else "-" for name in (OTHER, "192.0.2.11", PARTNER, "GPS")}
            return {"t": 1, "sources": {n: {"o": 0.001, "s": s, "k": "#" if n == "GPS" else "^"} for n, s in states.items()}}

        def states(chosen, cfg=SHARED):
            return {n: v["s"] for n, v in sharedtime.without_partners([sample(chosen)], cfg)[0]["sources"].items()}
        self.assertEqual(states(OTHER), {OTHER: "*", "192.0.2.11": "+", "GPS": "-"})
        self.assertEqual(states("GPS"), {OTHER: "-", "192.0.2.11": "-", "GPS": "*"})
        self.assertEqual(states(PARTNER), {OTHER: "-", "192.0.2.11": "-", "GPS": "-"})
        self.assertEqual(states(OTHER, {})["192.0.2.11"], "-")
        original = sample(OTHER)
        sharedtime.without_partners([original], SHARED)
        self.assertEqual(original["sources"]["192.0.2.11"]["s"], "-", "der Verlauf selbst bleibt")

    def test_freilauf_test(self):
        rows = [src(PARTNER, partner=True), src(OTHER, "+")]
        self.assertEqual(set(holdover.references(rows)), {OTHER})
        check = holdover.TEST.check({PARTNER: {}, OTHER: {}}, rows)
        self.assertEqual((check["references"], check["network"]), (1, 2), "abgewählt wird der Partner trotzdem")


class LoopTest(unittest.TestCase):
    PPS = {"ref_id": "50505300", "stratum": 1, "synchronised": True, "ref_time": 1793607617.2}

    def source(self, ref_id, stratum, partner=True):
        ntp = {"remote": PARTNER, "local": "192.168.1.10", "remote_port": 123, "stratum": stratum,
               "reference_id": ref_id, "reference_time": "Mon Nov 02 08:20:17 2026", "total_valid_rx": 12}
        return src(PARTNER, "+", partner=partner, poll=6, ntp=ntp)

    def test_zwei_pps_server(self):
        own = {"192.168.1.10"}
        plain = self.source("50505300", 1, partner=False)
        self.assertIsNotNone(loopguard.assess(plain, own, self.PPS), "die Gleichheit allein sähe wie eine Schleife aus")
        self.assertIsNone(loopguard.assess(self.source("50505300", 1), own, self.PPS))
        self.assertIsNone(loopguard.assess(self.source("50505300", 1), own, self.PPS, {PARTNER: True}))

    def test_eigene_adresse_bleibt_schleife(self):
        verdict = loopguard.assess(self.source("50505300", 1), {PARTNER}, self.PPS, {PARTNER: True})
        self.assertEqual(verdict["evidence"], ["address"])

    def test_kein_alarm_und_keine_gegenprobe(self):
        for tracking, source in ((self.PPS, self.source("50505300", 1)),
                                 ({"ref_id": "00000000", "stratum": 0, "synchronised": False}, self.source("00000000", 0))):
            events, probes = [], []
            guard = loopguard.LoopGuard(lambda *a, **k: events.append(a), prober=lambda *a: probes.append(a) or {})
            for _ in range(4):
                self.assertEqual(guard.check([source], tracking, ["192.168.1.10"]), [])
            self.assertEqual((events, probes), ([], []))


class PeerFieldsTest(unittest.TestCase):
    @staticmethod
    def raw(data):
        return json.dumps(data).encode()

    def test_neu_und_alt(self):
        new = peers.parse_summary(self.raw(PEER_NEW))
        self.assertEqual((new["ready"], new["own_source"], new["place"]), (True, True, 1))
        old = peers.parse_summary(self.raw(PEER_OLD))
        self.assertEqual((old["ready"], old["own_source"], old["place"]), (None, None, None))
        self.assertEqual(old["verdict"], "good")
        # Ältere Versionen verwerfen Unbekanntes, solange Schema und Zahl der Felder stimmen.
        self.assertEqual(summary.SCHEMA_VERSION, 1)
        self.assertLessEqual(len(PEER_NEW) + 1, peers.MAX_KEYS_IN_ANSWER)

    def test_streng(self):
        for bad in ({"ready": 1}, {"ready": "true"}, {"own_source": 0}, {"place": 0}, {"place": 6}, {"place": True},
                    {"place": "1"}, {"place": 1.0}):
            with self.subTest(bad=bad), self.assertRaises(peers.FetchError):
                peers.parse_summary(self.raw({**PEER_NEW, **bad}))

    def test_mqtt_und_check_unveraendert(self):
        self.assertFalse(set(summary.PEER_FIELDS) & set(summary.FIELDS))
        self.assertEqual(tuple(egress.MQTT_STATE_FIELDS), tuple(summary.FIELDS))
        source = (Path(server.__file__)).read_text(encoding="utf-8")
        self.assertNotIn("mqtt.start(peer_summary_payload", source)

    def test_auskunft_altert_und_ueberlebt_fehler(self):
        now, fail = [1000.0], [False]

        def fetcher(_url, _key, peer=None):
            if fail[0]:
                raise peers.FetchError("nicht erreichbar")
            peer["address"] = "::ffff:" + PARTNER
            return peers.parse_summary(self.raw(dict(PEER_NEW, ready=False)))
        entry = {"id": "0123456789", "name": "Keller", "url": "http://192.168.1.20:8080", "key": KEY, "slot": 1}
        poll = peers.Poller(load=lambda: [entry], fetcher=fetcher, clock=lambda: now[0], wall=lambda: 5e8,
                            measurer=None, emit=lambda *a: None)
        self.assertEqual(poll.partner_info(), {})
        poll.tick()
        self.assertEqual(poll.partner_info(), {PARTNER: {"age_s": 0.0, "ready": False, "own_source": True}})
        now[0], fail[0] = 1100.0, True
        poll.tick()
        self.assertEqual(poll.status_of(entry["id"])["state"], "error")
        self.assertEqual(poll.partner_info()[PARTNER]["age_s"], 100.0)
        poll.reset(entry["id"])
        self.assertEqual(poll.partner_info(), {}, "neues Ziel: alte Auskunft gilt nicht")


class PrivacyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.object(settings, "DATA_DIR", tmp.name),
                      mock.patch.object(settings, "SETTINGS_FILE", os.path.join(tmp.name, "settings.json")),
                      mock.patch.object(peers, "ensure_running", return_value=False),
                      mock.patch.dict(notify._KNOWN, {"t": 0.0, "names": [], "values": {}, "ok": False})):
            patch.start()
            self.addCleanup(patch.stop)
        store.close()
        self.addCleanup(store.close)
        peers._READY["db"] = None
        self.addCleanup(peers._READY.update, db=None)

    def test_name_und_host_fehlen(self):
        notify._known()   # Liste schon gemerkt: Ein neuer Eintrag muss trotzdem sofort gelten.
        peers.save_peer({"name": "Oma Erna", "url": "http://ferienhaus:8080", "key": KEY})
        cfg = settings.values()
        text = "^* ferienhaus                    2   6   377    12   +100us\nOma Erna antwortet nicht\n"
        sanitizer = egress.Sanitizer("diagnostics", diagnostics._known_names(cfg), diagnostics._known_values(cfg))
        clean = sanitizer.text(text)
        self.assertNotIn("ferienhaus", clean)
        self.assertNotIn("Oma Erna", clean)
        out = notify.outgoing({"kind": "source", "level": "warn", "title": "ferienhaus und Oma Erna fehlen", "time": 1.79e9})
        self.assertNotIn("ferienhaus", json.dumps(out, ensure_ascii=False))
        self.assertNotIn("Oma Erna", json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
