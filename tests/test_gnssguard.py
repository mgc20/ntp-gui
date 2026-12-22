"""GNSS-Störungen erkennen (1.5, Thema 1), GPS-Sperre per selectopts (Thema 2) und echter
Holdover-Test (Thema 8): gnssguard.py, selectctl.py, holdover.py.

Replays (Abnahme): (a) C/N0-Einbruch, (b) Zeitsprung 50 ms, (c) Positionssprung, (d) langsamer
Abfall wie Schneefall → (a)–(c) in ≤ 60 s erkannt, (d) kein Alarm. Dazu „VK-162 schwacher
Empfang“ aus tests/fixtures/gps_vk162_indoor.jsonl (realistische Messreihe,
anonymisiert: Fix-Art, Satellitenzahl, GPS- und Netz-Offsets realistisch) → höchstens
„Hinweis“, nie „Störung“. Die C/N0 je Satellit und die Position hat der Datenschutzfilter
entfernt; sie werden hier deterministisch synthetisiert (Startwert fest, Ort erfunden).

chronyd wird durch eine Attrappe ersetzt, die selectopts wie chrony 4.6 behandelt
(effektive Optionen, Neustart vergisst sie, konfiguriertes noselect bleibt).
"""

import copy
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import _gpsreplay  # noqa: E402

import apiv1  # noqa: E402
import chrony  # noqa: E402
import egress  # noqa: E402
import gnssguard  # noqa: E402
import gps  # noqa: E402
import holdover  # noqa: E402
import notify  # noqa: E402
import selectctl  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "gps_vk162_indoor.jsonl"
HOME = (45.0, 10.0)                      # erfundener Ort, nur für die Rechnung
SKY = [44, 42, 41, 39, 38, 36, 34, 31, 28]  # draußen: 9 Satelliten, natürlich gestaffelt


def offset_pos(metres_north: float, metres_east: float = 0.0) -> tuple[float, float]:
    import math
    lat = HOME[0] + metres_north / 111_195.0
    lon = HOME[1] + metres_east / (111_195.0 * math.cos(math.radians(HOME[0])))
    return lat, lon


def outdoor(t: float, rng: random.Random, cn0_shift: float = 0.0, time_shift: float = 0.0,
            pos_shift: float = 0.0) -> dict:
    """Eine Beobachtung „draußen“: 3D-Fix, 9 genutzte Satelliten (HDOP 1), GPS ± 2 ms um drei NTS-Quellen."""
    sats = {f"GPS:{i + 1}": max(0.0, v + rng.uniform(-1.0, 1.0) + cn0_shift) for i, v in enumerate(SKY)}
    pos = offset_pos(rng.gauss(0, 3) + pos_shift, rng.gauss(0, 3))
    return {"t": t, "mode": 3, "used": len(SKY), "hdop": 1.0, "sats": sats, "pos": (pos[0], pos[1], 6.0),
            "gps_offset": 0.001 + rng.uniform(-0.002, 0.002) + time_shift, "gps_state": "+",
            "refs": [0.0005, 0.001, 0.0015], "ref_kind": "nts"}


def run_scenario(disturb, baseline_s=2400.0, after_s=600.0, step=10.0, seed=7):
    """Grundlinie, dann ab T Störung. Gibt (Detektor, Stufen [(t, stage)], T) zurück."""
    rng = random.Random(seed)
    det = gnssguard.Detector()
    stages = []
    t = 0.0
    while t < baseline_s + after_s:
        obs = outdoor(t, rng, **(disturb(t - baseline_s) if t >= baseline_s else {}))
        stages.append((t, det.update(obs)["stage"]))
        t += step
    return det, stages, baseline_s


def first(stages, since, wanted):
    for t, stage in stages:
        if t >= since and gnssguard.stage_rank(stage) >= gnssguard.stage_rank(wanted):
            return t - since
    return None


def vk162_observations(seed=3):
    """Echte VK-162-Aufzeichnung (drinnen) als Beobachtungen; C/N0 je Satellit und Position synthetisiert."""
    rng = random.Random(seed)
    rows = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines()]
    rows = [r for r in rows if "_" not in r]
    out = []
    spread = [3.0, 1.5, 0.0, -1.0, -2.5, -4.0, -6.0, -8.0]   # 8 Satelliten um die vier stärksten
    for row in rows:
        mode = row.get("mode") or 0
        cn4 = row.get("cn4")
        sats = None
        if cn4 is not None:
            sats = {}
            for i, d in enumerate(spread):
                value = cn4 + d + rng.uniform(-3.0, 3.0)
                if value < 12 or rng.random() < 0.12:   # schwache Satelliten kommen und gehen
                    continue
                sats[f"GPS:{i + 1}"] = round(value)
        obs = {"t": row["t"], "mode": mode, "sats": sats}
        if mode == 3:
            eph = rng.uniform(25.0, 70.0)
            pos = offset_pos(rng.gauss(0, eph / 2), rng.gauss(0, eph / 2))
            obs["pos"] = (pos[0], pos[1], eph)
        if row.get("gps_o") is not None and row.get("net_o"):
            obs.update(gps_offset=row["gps_o"], gps_state="-", refs=row["net_o"], ref_kind="nts")
        out.append(obs)
    return out


# =========================================================================================
class ReplayTest(unittest.TestCase):
    """Abnahme Thema 1: (a)–(c) in ≤ 60 s, (d) kein Alarm, VK-162 höchstens „Hinweis“."""

    def test_quiet_outdoor_never_alarms(self):
        _det, stages, _t = run_scenario(lambda dt: {}, after_s=3600.0)
        self.assertEqual({s for _t, s in stages}, {"ok"})

    def test_a_cn0_drop_detected_within_60s(self):
        det, stages, t0 = run_scenario(lambda dt: {"cn0_shift": -12.0})
        delay = first(stages, t0, "hinweis")
        self.assertIsNotNone(delay)
        self.assertLessEqual(delay, 60.0)
        self.assertTrue(det.signals["cn0_drop"].active)
        # Reines Jamming ist ein schwaches Signal: Hinweis, keine Störung.
        self.assertEqual(max((s for _t, s in stages), key=gnssguard.stage_rank), "hinweis")
        self.assertGreaterEqual(det.signals["cn0_drop"].detail["drop_db"], 6)

    def test_b_time_jump_50ms_detected_within_60s(self):
        det, stages, t0 = run_scenario(lambda dt: {"time_shift": 0.050})
        delay = first(stages, t0, "stoerung")
        self.assertIsNotNone(delay)
        self.assertLessEqual(delay, 60.0)
        self.assertTrue(det.signals["time"].active)
        self.assertAlmostEqual(det.signals["time"].detail["deviation_ms"], 50.0, delta=4.0)
        self.assertIn("NTS-Quellen", det.signals["time"].text)

    def test_c_position_jump_detected_within_60s(self):
        det, stages, t0 = run_scenario(lambda dt: {"pos_shift": 800.0})
        delay = first(stages, t0, "stoerung")
        self.assertIsNotNone(delay)
        self.assertLessEqual(delay, 60.0)
        sig = det.signals["position"]
        self.assertTrue(sig.active)
        self.assertEqual(sig.detail["deviation_m"] % 10, 0)       # auf 10 m gerundet
        self.assertAlmostEqual(sig.detail["deviation_m"], 800, delta=30)
        self.assertNotRegex(sig.text, r"\d+\.\d{3}")               # keine Koordinaten im Text

    def test_d_slow_snow_like_decline_no_alarm(self):
        # 12 dB in 2 h auf allen Satelliten, wie Schnee auf der Antenne.
        _det, stages, t0 = run_scenario(lambda dt: {"cn0_shift": -12.0 * min(1.0, dt / 7200.0)}, after_s=9000.0)
        self.assertEqual({s for t, s in stages if t >= t0}, {"ok"})

    def test_vk162_weak_reception_at_most_hint(self):
        stages = []
        for seed in (1, 2, 3, 4, 5):
            det = gnssguard.Detector()
            for obs in vk162_observations(seed):
                stages.append(det.update(obs)["stage"])
        self.assertNotIn("stoerung", stages)
        self.assertNotIn("warnung", stages)

    def test_vk162_through_guard_emits_no_crit(self):
        emitted = []
        guard = gnssguard.Guard(emit=lambda *a: emitted.append(a), clock=lambda: 0.0, wall=lambda: 0.0)
        guard.state = dict(locked=False, since=None, manual=False, auto_release=False, reason="", targets=[],
                           repeats=0, series_t=None, auto_releases=0, suppress=False)
        for obs in vk162_observations(2):
            guard.tick({"gps_enable": True, "gnss_guard": "lock"}, obs=obs, select={})
        self.assertFalse([e for e in emitted if e[1] in {"warn", "crit"}], emitted)
        self.assertFalse(guard.state["locked"])

    def test_returns_to_ok_after_hold(self):
        _det, stages, t0 = run_scenario(lambda dt: {"time_shift": 0.050} if dt < 120 else {}, after_s=1200.0)
        self.assertIsNotNone(first(stages, t0, "stoerung"))
        self.assertEqual(stages[-1][1], "ok")


class WeakGeometryTest(unittest.TestCase):
    """1.5.4: „GNSS-Störung: Position um … m gesprungen“ bei einem USB-GPS drinnen
    (2D/3D im Wechsel, 3–6 Satelliten, HDOP oft 5–20) war ein Fehlalarm. Nur verlässliche
    Fixe zählen, und ein Sprung muss anhalten (Replay: tests/_gpsreplay.py)."""

    def stoerungen(self, observations):
        det = gnssguard.Detector()
        count, prev = 0, "ok"
        for obs in observations:
            stage = det.update(obs)["stage"]
            count += stage == "stoerung" and prev != "stoerung"
            prev = stage
        return det, count

    def test_bundle_replay_gives_no_stoerung(self):
        for seed in (1, 2, 3, 4, 5):
            observations = _gpsreplay.observations(seed)
            self.assertGreater(len(observations), 30_000)          # gut 4 Tage
            det, count = self.stoerungen(observations)
            self.assertEqual(count, 0, seed)
            self.assertTrue(det.last.get("position_learned"))   # die Prüfung lief (gute Fixe gab es)

    def test_bundle_replay_would_alarm_on_every_3d_fix(self):
        # Gegenprobe: ohne Satellitenzahl/HDOP/eph (jeder 3D-Fix zählt) und mit den Werten für guten
        # Empfang (50 s / 5 Fixe) schlägt dieselbe Folge an – die Replay-Daten sind also nicht zu brav.
        stripped = []
        for obs in _gpsreplay.observations(1):
            obs = {k: v for k, v in obs.items() if k not in ("used", "hdop")}
            if "pos" in obs:
                obs["pos"] = (obs["pos"][0], obs["pos"][1], None)
            stripped.append(obs)
        with mock.patch.object(gnssguard.Detector, "strict", new_callable=mock.PropertyMock, return_value=False):
            _det, count = self.stoerungen(stripped)
        self.assertGreater(count, 0)

    def test_real_jump_with_good_geometry_still_detected(self):
        # Schwacher Empfang (1.12.1): strengere Prüfung, der Sprung muss 120 s anhalten.
        start = 2 * 86400.0
        jump = lambda t: (500.0, 8, 1.2) if start <= t < start + 1800 else None  # noqa: E731
        det = gnssguard.Detector()
        hit = None
        for obs in _gpsreplay.observations(2, jump=jump):
            if det.update(obs)["stage"] == "stoerung" and hit is None and obs["t"] >= start:
                hit = obs["t"] - start
                self.assertEqual(det.reception, "schwach")
                self.assertTrue(det.signals["position"].detail["strict"])
        self.assertIsNotNone(hit)
        self.assertGreaterEqual(hit, gnssguard.POS_STRICT_PERSIST_S)
        self.assertLessEqual(hit, 130.0)
        self.assertAlmostEqual(det.signals["position"].detail["deviation_m"], 500, delta=60)

    def test_poor_fixes_ignored_for_jump_and_reference(self):
        rng = random.Random(5)
        det = gnssguard.Detector()
        t = 0.0
        while t < 2400.0:
            det.update(dict(outdoor(t, rng), used=8, hdop=1.1))
            t += 10.0
        # 10 min lang 800 m daneben, aber nur 4 Satelliten bzw. HDOP 9: kein Signal, nichts gelernt.
        learned = len(det._positions)
        for i in range(60):
            bad = dict(outdoor(t, rng, pos_shift=800.0), used=4 if i % 2 else 7, hdop=1.5 if i % 2 else 9.0)
            self.assertEqual(det.update(bad)["stage"], "ok")
            t += 10.0
        self.assertEqual(len(det._positions), learned)
        self.assertEqual(det.last["position_quality"], "schwach")

    def test_short_jump_does_not_count(self):
        rng = random.Random(6)
        det = gnssguard.Detector()
        t = 0.0
        while t < 2400.0:
            det.update(dict(outdoor(t, rng), used=8, hdop=1.1))
            t += 10.0
        for i in range(60):   # 40 s daneben (4 gute Fixe), dann 60 s wieder da – mehrmals
            shift = 300.0 if i % 10 < 4 else 0.0
            self.assertEqual(det.update(dict(outdoor(t, rng, pos_shift=shift), used=8, hdop=1.1))["stage"], "ok")
            t += 10.0

    def test_good_geometry_rule(self):
        self.assertTrue(gnssguard.good_geometry(None, None, None))     # unbekannt zählt nicht dagegen
        self.assertTrue(gnssguard.good_geometry(5, 4.0, 200.0))         # HDOP entscheidet vor eph
        self.assertFalse(gnssguard.good_geometry(4, 1.0, 5.0))
        self.assertFalse(gnssguard.good_geometry(9, 4.5, 5.0))
        self.assertFalse(gnssguard.good_geometry(9, None, 80.0))
        self.assertTrue(gnssguard.good_geometry(9, None, 30.0))

    def test_observation_carries_used_and_hdop(self):
        status = gps.parse_reports({"TPV": {"mode": 3, "lat": 1.0, "lon": 2.0},
                                    "SKY": {"hdop": 7.5, "uSat": 4, "satellites": []}})
        obs = gnssguard.observation(5.0, dict(status, running=True), [], {}, "GPS", (1.0, 2.0, 8.0))
        self.assertEqual((obs["used"], obs["hdop"]), (4, 7.5))

    def test_observation_zero_used_counts_as_unknown(self):
        # Kein SKY im Abfragefenster (oder NMEA ohne GSA): gps.parse liefert 0 benutzte Satelliten.
        # Das darf die Positionsprüfung nicht still abschalten.
        status = gps.parse_reports({"TPV": {"mode": 3, "lat": 1.0, "lon": 2.0, "eph": 8.0}})
        self.assertEqual(status["satellites_used"], 0)
        obs = gnssguard.observation(5.0, dict(status, running=True), [], {}, "GPS", (1.0, 2.0, 8.0))
        self.assertIsNone(obs["used"])
        self.assertTrue(gnssguard.good_geometry(obs["used"], obs.get("hdop"), 8.0))

    def test_active_jump_stays_active_on_weak_fixes(self):
        rng = random.Random(7)
        det = gnssguard.Detector()
        t = 0.0
        while t < 2400.0:
            det.update(dict(outdoor(t, rng), used=8, hdop=1.1))
            t += 10.0
        for _ in range(30):   # 5 min gut und 800 m daneben: Störung
            stage = det.update(dict(outdoor(t, rng, pos_shift=800.0), used=8, hdop=1.1))["stage"]
            t += 10.0
        self.assertEqual(stage, "stoerung")
        for _ in range(180):  # 30 min weiter 800 m daneben, nur schwache Geometrie: bleibt aktiv
            det.update(dict(outdoor(t, rng, pos_shift=800.0), used=4, hdop=9.0))
            t += 10.0
        self.assertTrue(det.signals["position"].active)


def multipath(seed):
    """Kurze Mehrwege-Phasen eines schwachen Empfängers: alle 5 h für 60–110 s 150–230 m daneben,
    dabei 5 Satelliten und HDOP 3–4 (jede vierte Phase: 6 Satelliten, HDOP 1,9, 80 s)."""
    period = 5 * 3600.0

    def jump(t):
        n, into = divmod(t + 1800.0, period)
        rng = random.Random(seed * 1000 + int(n))
        metres = rng.uniform(150.0, 230.0)
        if int(n) % 4 == 3:
            return (metres, 6, 1.9) if into < 80.0 else None
        length = rng.uniform(60.0, 110.0)
        return (metres, 5, round(rng.uniform(3.0, 4.0), 1)) if into < length else None
    return jump


def weak_obs(t, rng, shift=0.0):
    """Schwacher Empfänger: 4 Satelliten, HDOP 5–12, 2D/3D im Wechsel."""
    mode = 3 if rng.random() < 0.6 else 2
    pos = offset_pos(shift + rng.gauss(0, 40.0), rng.gauss(0, 40.0))
    obs = {"t": t, "mode": mode, "used": 4, "hdop": round(rng.uniform(5.0, 12.0), 1)}
    if mode == 3:
        obs["pos"] = (pos[0], pos[1], 30.0)
    return obs


def clean_obs(t, rng, shift=0.0):
    """Sauberes, starkes Signal (wie ein Spoofer es liefert): 8 Satelliten, HDOP 1,0."""
    pos = offset_pos(shift + rng.gauss(0, 3.0), rng.gauss(0, 3.0))
    return {"t": t, "mode": 3, "used": 8, "hdop": 1.0, "pos": (pos[0], pos[1], 6.0)}


class AdaptivePositionTest(unittest.TestCase):
    """1.12.1: Die Positionsprüfung richtet sich nach der Empfangsgüte. Ein schwacher Empfänger
    (wenige Satelliten, hoher HDOP, Fix-Verluste) bekommt strengere Kriterien; ein guter behält
    seine Empfindlichkeit. Ein Spoofer mit sauberem Signal fällt weiter auf."""

    def test_weak_receiver_multipath_no_stoerung(self):
        for seed in (1, 2, 3):
            det = gnssguard.Detector()
            hits, prev, phases = 0, "ok", 0
            for obs in _gpsreplay.observations(seed, jump=multipath(seed)):
                stage = det.update(obs)["stage"]
                hits += stage == "stoerung" and prev != "stoerung"
                prev = stage
                phases += obs.get("used") == 5 and "pos" in obs
            self.assertGreater(phases, 100, seed)                  # die Ausreißer kamen wirklich vor
            self.assertEqual(det.reception, "schwach", seed)
            self.assertEqual(hits, 0, seed)

    def test_weak_receiver_multipath_would_alarm_with_normal_rules(self):
        # Gegenprobe: mit den Werten für guten Empfang wären dieselben Phasen „Störungen“.
        det = gnssguard.Detector()
        hits, prev = 0, "ok"
        with mock.patch.object(gnssguard.Detector, "strict", new_callable=mock.PropertyMock, return_value=False):
            for obs in _gpsreplay.observations(1, jump=multipath(1)):
                stage = det.update(obs)["stage"]
                hits += stage == "stoerung" and prev != "stoerung"
                prev = stage
        self.assertGreater(hits, 3)

    def baseline_good(self, det, rng, seconds=2400.0):
        t = 0.0
        while t < seconds:
            det.update(dict(outdoor(t, rng), used=9, hdop=1.0))
            t += 10.0
        return t

    def test_good_receiver_keeps_sensitivity(self):
        rng = random.Random(11)
        det = gnssguard.Detector()
        t = self.baseline_good(det, rng)
        self.assertEqual(det.reception, "normal")
        self.assertFalse(det.strict)
        start, hit = t, None
        while t < start + 300:
            if det.update(dict(outdoor(t, rng, pos_shift=500.0), used=9, hdop=1.0))["stage"] == "stoerung":
                hit = t - start if hit is None else hit
            t += 10.0
        self.assertIsNotNone(hit)
        self.assertGreaterEqual(hit, gnssguard.POS_PERSIST_S)
        self.assertLessEqual(hit, 60.0)
        self.assertFalse(det.signals["position"].detail["strict"])

    def test_good_receiver_still_sees_200m_with_moderate_geometry(self):
        # Was beim schwachen Empfänger als Mehrwegeempfang durchgeht (5 Satelliten, HDOP 3,5, 90 s),
        # bleibt beim guten Empfänger ein Befund.
        rng = random.Random(12)
        det = gnssguard.Detector()
        t = self.baseline_good(det, rng)
        stages = []
        for _ in range(9):
            stages.append(det.update(dict(outdoor(t, rng, pos_shift=200.0), used=5, hdop=3.5))["stage"])
            t += 10.0
        self.assertIn("stoerung", stages)

    def weak_baseline(self, det, rng, seconds=4 * 3600.0):
        t = 0.0
        while t < seconds:
            det.update(weak_obs(t, rng))
            t += 10.0
        return t

    def test_spoofer_with_clean_signal_detected_on_weak_receiver(self):
        rng = random.Random(13)
        det = gnssguard.Detector()
        # Damit es eine Referenz gibt: gelegentlich ein sauberer Fix am richtigen Ort.
        t = 0.0
        while t < 4 * 3600.0:
            det.update(clean_obs(t, rng) if int(t // 10) % 6 == 0 else weak_obs(t, rng))
            t += 10.0
        self.assertEqual(det.reception, "schwach")
        self.assertTrue(det.last.get("position_learned"))
        start, hit = t, None
        while t < start + 180.0:   # 3 min sauberes Signal, 500 m daneben
            if det.update(clean_obs(t, rng, shift=500.0))["stage"] == "stoerung" and hit is None:
                hit = t - start
            t += 10.0
        self.assertIsNotNone(hit)
        self.assertGreaterEqual(hit, gnssguard.POS_STRICT_PERSIST_S)
        self.assertLessEqual(hit, 130.0)
        self.assertTrue(det.signals["position"].detail["strict"])
        self.assertTrue(det.signals["position"].detail["strict_geometry"])
        # Der Angriff hält 3 h an: Einstufung bleibt eingefroren, der Befund aktiv.
        while t < start + 3 * 3600.0:
            det.update(clean_obs(t, rng, shift=500.0))
            self.assertTrue(det.signals["position"].active)
            self.assertEqual(det.reception, "schwach")
            t += 10.0

    def test_reception_hysteresis(self):
        rng = random.Random(14)
        det = gnssguard.Detector()
        self.assertEqual(det.reception, "unbekannt")
        self.assertTrue(det.strict)                      # vor der Einstufung: Sprung muss länger anhalten …
        self.assertFalse(det.strict_geometry)            # … aber die Geometrie-Schwellen bleiben 5 / 4
        t = 0.0
        while t < 3 * 3600.0:
            det.update(clean_obs(t, rng))
            if t >= gnssguard.RECEPTION_MIN_S + 10:
                self.assertEqual(det.reception, "normal")
            t += 10.0
        # Schwacher Empfang: erst wenn das Fenster schwach ist (Median, nach rund 1,5 h) und 1 h so bleibt.
        weak_from, seen = t, []
        while t < weak_from + 4 * 3600.0:
            det.update(weak_obs(t, rng))
            seen.append((t - weak_from, det.reception))
            t += 10.0
        down = next(dt for dt, rec in seen if rec == "schwach")
        self.assertGreaterEqual(down, 1.5 * 3600.0 + gnssguard.RECEPTION_DEGRADE_S - 60.0)
        self.assertLessEqual(down, 2.6 * 3600.0)
        self.assertTrue(det.strict)
        self.assertFalse(det.strict_geometry)            # war vorher „normal“: Geometrie bleibt 5 / 4
        # Wieder guter Empfang: sobald das Fenster nicht mehr schwach ist und 30 min so bleibt.
        good_from, seen = t, []
        while t < good_from + 5 * 3600.0:
            det.update(clean_obs(t, rng))
            seen.append((t - good_from, det.reception))
            t += 10.0
        switch = next(dt for dt, rec in seen if rec == "normal")
        self.assertGreaterEqual(switch, 1.5 * 3600.0)   # die Mediane über 3 h kippen erst nach der Hälfte
        self.assertLessEqual(switch, 2.2 * 3600.0)
        self.assertTrue(all(rec == "normal" for dt, rec in seen if dt >= switch))

    def test_fix_losses_do_not_downgrade_good_receiver(self):
        # Kurzes Jamming (Fix weg, ohne C/N0-Werte) darf einen guten Empfänger nicht herabstufen:
        # Danach fällt ein Spoofer mit mäßiger Geometrie weiter nach 50 s auf.
        rng = random.Random(21)
        det = gnssguard.Detector()
        t = self.baseline_good(det, rng, seconds=2.5 * 3600.0)
        self.assertEqual(det.reception, "normal")
        for _ in range(6):
            end = t + 30.0
            while t < end:
                det.update({"t": t, "mode": 1, "used": 0, "hdop": None})
                t += 10.0
            end = t + 600.0
            while t < end:
                det.update(dict(outdoor(t, rng), used=9, hdop=1.0))
                t += 10.0
        self.assertEqual(det.reception, "normal")
        for used, hdop in ((5, 3.0), (9, 2.5)):
            probe = copy.deepcopy(det)
            start, hit, u = t, None, t
            while u < start + 300.0:
                if probe.update(dict(outdoor(u, rng, pos_shift=500.0), used=used, hdop=hdop))["stage"] == "stoerung":
                    hit = u - start if hit is None else hit
                u += 10.0
            self.assertIsNotNone(hit, (used, hdop))
            self.assertLessEqual(hit, 60.0, (used, hdop))

    def test_downgraded_good_receiver_keeps_geometry(self):
        # Selbst wenn ein guter Empfänger wirklich herabgestuft wird (lange schwache Phase – oder ein
        # Angreifer, der sie vortäuscht), zählen für den Sprung weiter Fixe mit 5 Satelliten / HDOP 4:
        # Ein Spoofer mit mäßiger Geometrie fällt nach 120 s auf, nicht nie.
        rng = random.Random(22)
        det = gnssguard.Detector()
        t = self.baseline_good(det, rng, seconds=3 * 3600.0)
        while det.reception != "schwach":
            det.update(dict(outdoor(t, rng), used=5, hdop=3.0))
            t += 10.0
        self.assertTrue(det.strict)
        self.assertFalse(det.strict_geometry)
        for used, hdop in ((5, 3.0), (9, 2.5), (9, 1.0)):
            probe = copy.deepcopy(det)
            start, hit, u = t, None, t
            while u < start + 6 * 3600.0 and hit is None:
                if probe.update(dict(outdoor(u, rng, pos_shift=500.0), used=used, hdop=hdop))["stage"] == "stoerung":
                    hit = u - start
                u += 10.0
            self.assertIsNotNone(hit, (used, hdop))
            self.assertGreaterEqual(hit, gnssguard.POS_STRICT_PERSIST_S, (used, hdop))
            self.assertLessEqual(hit, 130.0, (used, hdop))
            self.assertFalse(probe.signals["position"].detail["strict_geometry"])

    def test_seven_satellite_receiver_stays_and_returns_normal(self):
        # Nur-GPS-Empfänger mit freier Sicht nutzt oft nur 7 Satelliten: „normal“, auch nach Fix-Verlusten,
        # und nach einer echten schwachen Phase wieder „normal“.
        rng = random.Random(23)
        det = gnssguard.Detector()
        t = 0.0
        while t < 3 * 3600.0:
            det.update(dict(outdoor(t, rng), used=7, hdop=1.3))
            t += 10.0
        self.assertEqual(det.reception, "normal")
        for _ in range(3):
            end = t + 30.0
            while t < end:
                det.update({"t": t, "mode": 1, "used": 0, "hdop": None})
                t += 10.0
            end = t + 600.0
            while t < end:
                det.update(dict(outdoor(t, rng), used=7, hdop=1.3))
                t += 10.0
        self.assertEqual(det.reception, "normal")
        end = t + 4 * 3600.0
        while t < end:
            det.update(weak_obs(t, rng))
            t += 10.0
        self.assertEqual(det.reception, "schwach")
        end = t + 4 * 3600.0
        while t < end:
            det.update(dict(outdoor(t, rng), used=7, hdop=1.3))
            t += 10.0
        self.assertEqual(det.reception, "normal")

    def test_weak_receiver_without_six_satellites_learns_reference(self):
        # Ein schwacher Empfänger erreicht nie 6 Satelliten / HDOP 2. Die Referenz lernt er trotzdem
        # (aus den Phasen mit 5 Satelliten), und ein sauberer Spoofer wird nicht selbst zur Referenz.
        rng = random.Random(24)
        det = gnssguard.Detector()
        t = 0.0
        while t < 6 * 3600.0:
            used = rng.choice((4, 4, 4, 5))
            hdop = round(rng.uniform(2.5, 4.0) if used == 5 else rng.uniform(4.5, 8.0), 1)
            pos = offset_pos(rng.gauss(0, 15.0), rng.gauss(0, 15.0))
            det.update({"t": t, "mode": 3, "used": used, "hdop": hdop, "pos": (pos[0], pos[1], 20.0)})
            t += 10.0
        self.assertEqual(det.reception, "schwach")
        self.assertTrue(det.strict_geometry)
        self.assertTrue(det.last.get("position_learned"))
        start, hit = t, None
        while t < start + 20 * 60.0:
            if det.update(clean_obs(t, rng, shift=500.0))["stage"] == "stoerung" and hit is None:
                hit = t - start
            t += 10.0
        self.assertIsNotNone(hit)
        self.assertLessEqual(hit, 130.0)
        self.assertAlmostEqual(det.signals["position"].detail["deviation_m"], 500, delta=30)

    def test_frozen_time_does_not_count_for_recovery(self):
        rng = random.Random(25)
        det = gnssguard.Detector()
        t = self.weak_baseline(det, rng, seconds=2 * 3600.0)
        self.assertEqual(det.reception, "schwach")
        while det._reception_good_since is None:
            det.update(clean_obs(t, rng))
            t += 10.0
        # 1 h eingefroren (starkes Signal aktiv), danach ein guter Fix: noch keine 30 min am Stück.
        det.signals["time"].active = True
        end = t + 3600.0
        while t < end:
            det.update(clean_obs(t, rng))
            t += 10.0
        det.signals["time"].active = False
        det.update(clean_obs(t, rng))
        self.assertEqual(det.reception, "schwach")
        self.assertEqual(det._reception_good_since, t)

    def test_cn0_drop_freezes_reception(self):
        rng = random.Random(26)
        det = gnssguard.Detector()
        t = self.baseline_good(det, rng)
        n = len(det._reception)
        det.signals["cn0_drop"].active = True
        det.update(weak_obs(t + 10.0, rng))
        self.assertEqual(len(det._reception), n)

    def test_short_clean_phase_does_not_switch_to_normal(self):
        rng = random.Random(15)
        det = gnssguard.Detector()
        t = self.weak_baseline(det, rng)
        self.assertEqual(det.reception, "schwach")
        end = t + 40 * 60.0                # 40 min sauberes Signal am richtigen Ort
        while t < end:
            det.update(clean_obs(t, rng))
            self.assertEqual(det.reception, "schwach")
            t += 10.0

    def test_good_geometry_strict_rule(self):
        self.assertTrue(gnssguard.good_geometry(5, 4.0, None))
        self.assertFalse(gnssguard.good_geometry(5, 1.5, None, strict=True))
        self.assertFalse(gnssguard.good_geometry(8, 3.0, None, strict=True))
        self.assertTrue(gnssguard.good_geometry(6, 2.0, None, strict=True))
        self.assertFalse(gnssguard.good_geometry(8, None, 40.0, strict=True))
        self.assertTrue(gnssguard.good_geometry(8, None, 20.0, strict=True))

    def test_relearn_forgets_reception(self):
        rng = random.Random(16)
        det = gnssguard.Detector()
        self.weak_baseline(det, rng, seconds=3600.0)
        self.assertEqual(det.reception, "schwach")
        det.reset_baselines()
        self.assertEqual(det.reception, "unbekannt")
        self.assertEqual(len(det._reception), 0)


class RecurringShadowTest(unittest.TestCase):
    """Ein Fensterrahmen schattet jeden Sterntag (86164 s) dieselben Satelliten ab.
    Das wiederholt sich auf Sekunden genau zur selben Konstellation – kein Jamming, kein GNSS-Hinweis."""

    SHADOWED = {"GPS:1", "GPS:2", "GPS:3", "GPS:4", "GPS:5", "GPS:6"}

    def feed(self, det, rng, start, event, seconds=3600.0, length=300.0, step=10.0, missing_after=None,
             recurring=None):
        """Eine Stunde Beobachtungen ab start; von event bis event+length sind SHADOWED 10 dB schwächer.
        missing_after: ab dann fehlen die abgeschatteten Satelliten ganz in der Liste (untergegangen).
        recurring: Liste, in die je Schritt (t, Vermerk cn0_recurring) kommt."""
        stages = []
        t = start
        while t < start + seconds:
            obs = outdoor(t, rng)
            if event <= t < event + length:
                obs["sats"] = {k: (v - 10.0 if k in self.SHADOWED else v) for k, v in obs["sats"].items()}
            if missing_after is not None and t >= missing_after:
                obs["sats"] = {k: v for k, v in obs["sats"].items() if k not in self.SHADOWED}
            stages.append((t, det.update(obs)["stage"], det.signals["cn0_drop"].active))
            if recurring is not None:
                recurring.append((t, det.last.get("cn0_recurring")))
            t += step
        return stages

    def test_same_shadow_one_sidereal_day_later_is_no_hint(self):
        rng = random.Random(11)
        det = gnssguard.Detector()
        first_day = self.feed(det, rng, 0.0, 2400.0)
        self.assertTrue(any(active for _t, _s, active in first_day))          # beim ersten Mal: Hinweis
        later = gnssguard.SIDEREAL_DAY
        noted = []
        event = later + 2400.0 + 20.0
        second_day = self.feed(det, rng, later, event, recurring=noted)
        self.assertFalse(any(active for _t, _s, active in second_day), "wiederkehrende Abschattung")
        self.assertEqual({s for _t, s, _a in second_day}, {"ok"})
        during = [t for t, note in noted if note]
        self.assertTrue(during)                                       # während des Einbruchs vermerkt …
        self.assertTrue(all(event <= t < event + 300.0 + gnssguard.CN0_WINDOW for t in during), during[-3:])
        # … danach nicht mehr: status() zeigte sonst bis zum nächsten Reset einen längst vorbeigegangenen Einbruch.
        self.assertIsNone(det.last.get("cn0_recurring"))

    def test_same_time_next_solar_day_still_hints(self):
        # Ein Störsender, der jeden Tag zur selben Uhrzeit läuft, liegt 236 s neben dem Sterntag.
        rng = random.Random(12)
        det = gnssguard.Detector()
        self.feed(det, rng, 0.0, 2400.0)
        second_day = self.feed(det, rng, 86400.0, 86400.0 + 2400.0)
        self.assertTrue(any(active for _t, _s, active in second_day))

    def test_vanished_satellites_do_not_hold_the_signal(self):
        # Nach dem Einbruch fehlen die betroffenen Satelliten ganz: In der Hysterese zählen sie nicht als
        # 0 dB und halten das Signal nicht fest (Paket: 1955 s aktiv).
        rng = random.Random(13)
        det = gnssguard.Detector()
        stages = self.feed(det, rng, 0.0, 2400.0, length=3600.0, missing_after=2500.0)
        active = [t for t, _s, a in stages if a]
        self.assertTrue(active)
        # Das Verschwinden selbst zählt in der Erkennung (60-s-Fenster) noch als Einbruch – ein Jammer, der
        # die Signale ganz wegnimmt, soll auffallen –, danach höchstens noch die Haltezeit.
        self.assertLess(max(active), 2500.0 + gnssguard.CN0_WINDOW + gnssguard.HOLD["weak"] + 30.0, max(active))

    def test_satellites_lost_with_the_drop_still_hold(self):
        # Prüfbefund: Ein Teil-Störsender nimmt 6 von 9 Satelliten den Lock ganz weg – sie fehlen ab dem
        # Einbruch in der Liste. Sie verschwinden mit dem Einbruch, nicht danach: Sie zählen in der Hysterese
        # als 0 dB, der Hinweis bleibt, solange die Störung läuft (nicht nach 2,5 min vorbei).
        rng = random.Random(5)
        det = gnssguard.Detector()
        stages = self.feed(det, rng, 0.0, 99999.0, seconds=4000.0, missing_after=2400.0)
        active = [t for t, _s, a in stages if a]
        self.assertTrue(active)
        self.assertLess(min(active), 2400.0 + gnssguard.CN0_WINDOW)
        self.assertGreaterEqual(max(active), 3980.0, max(active))


class SignalTest(unittest.TestCase):
    def test_uniform_cn0_is_hint(self):
        det = gnssguard.Detector()
        for i in range(5):
            det.update({"t": i * 10.0, "sats": {f"GPS:{k}": 45.0 + (k % 3) * 0.2 for k in range(8)}})
        self.assertTrue(det.signals["uniform"].active)
        self.assertEqual(det.stage(), "hinweis")

    def test_natural_sky_not_uniform(self):
        det = gnssguard.Detector()
        for i in range(10):
            det.update({"t": i * 10.0, "sats": {f"GPS:{k}": v for k, v in enumerate(SKY)}})
        self.assertFalse(det.signals["uniform"].active)

    def test_two_weak_signals_are_warning(self):
        det = gnssguard.Detector()
        for i in range(5):
            det.update({"t": i * 10.0, "gps_state": "x", "sats": {f"GPS:{k}": 40.0 for k in range(8)}})
        self.assertEqual(det.stage(), "warnung")

    def test_time_needs_references(self):
        det = gnssguard.Detector()
        for i in range(10):
            det.update({"t": i * 10.0, "gps_offset": 5.0, "gps_state": "-", "refs": [0.0], "ref_kind": "nts"})
        self.assertFalse(det.signals["time"].active)   # nur eine NTS-Quelle: kein Urteil
        for i in range(10, 15):
            det.update({"t": i * 10.0, "gps_offset": 5.0, "gps_state": "-", "refs": [0.0, 0.001], "ref_kind": "nts"})
        self.assertTrue(det.signals["time"].active)    # ohne Grundlinie: grober Fehler > 1 s zählt

    def test_plain_ntp_needs_three(self):
        obs = gnssguard.observation(0.0, {}, [
            {"name": "GPS", "mode": "#", "state": "-", "reach": 255, "offset": 0.01},
            {"name": "a", "mode": "^", "state": "*", "reach": 255, "offset": 0.001},
            {"name": "b", "mode": "^", "state": "+", "reach": 255, "offset": 0.002},
            {"name": "c", "mode": "^", "state": "?", "reach": 0, "offset": 0.002}],
            {"a": {"authenticated": True}}, "GPS")
        self.assertEqual(obs["ref_kind"], "ntp")
        self.assertEqual(len(obs["refs"]), 2)
        det = gnssguard.Detector()
        det.update(dict(obs, t=0.0))
        self.assertIsNone(det.last["ref_kind"])        # 2 < 3 normale Netzquellen

    def test_noselect_sources_still_count(self):
        # chrony 4.6 meldet abgewählte Quellen mit „?“ – bei reach ≠ 0 sind sie trotzdem gemessen.
        obs = gnssguard.observation(0.0, {}, [
            {"name": "GPS", "mode": "#", "state": "?", "reach": 255, "offset": 0.01},
            {"name": "a", "mode": "^", "state": "?", "reach": 255, "offset": 0.001},
            {"name": "b", "mode": "^", "state": "?", "reach": 255, "offset": 0.002},
            {"name": "c", "mode": "^", "state": "?", "reach": 0, "offset": 0.5}],
            {"a": {"authenticated": True}, "b": {"authenticated": True}}, "GPS")
        self.assertEqual(obs["gps_state"], "-")
        self.assertEqual((obs["ref_kind"], sorted(obs["refs"])), ("nts", [0.001, 0.002]))
        self.assertEqual(sorted(holdover.references([
            {"name": "a", "mode": "^", "state": "?", "reach": 255, "offset": 0.001},
            {"name": "c", "mode": "^", "state": "?", "reach": 0, "offset": 0.5}])), ["a"])

    def test_observation_from_gps_status(self):
        status = gps.parse_reports({"TPV": {"mode": 3, "lat": 1.0, "lon": 2.0}, "SKY": {"satellites": [
            {"PRN": 3, "ss": 41, "used": True, "el": 40, "az": 100}, {"PRN": 7, "ss": 0}]}})
        obs = gnssguard.observation(5.0, dict(status, running=True), [], {}, "GPS", (1.0, 2.0, 8.0))
        self.assertEqual(obs["sats"], {"GPS:3": 41.0, "GPS:7": 0.0})
        self.assertEqual(obs["pos"], (1.0, 2.0, 8.0))

    def test_relearn_forgets_position(self):
        det, _stages, _t = run_scenario(lambda dt: {"pos_shift": 800.0})
        self.assertTrue(det.signals["position"].active)
        det.reset_baselines()
        self.assertFalse(det.signals["position"].active)
        self.assertEqual(len(det._positions), 0)


# =========================================================================================
class FakeChrony:
    """selectdata/sources/selectopts wie chrony 4.6 – Neustart vergisst die Laufzeitschalter."""

    def __init__(self, gps=True, pps=False, network=3, nts=True, gps_configured_noselect=False):
        self.rows = {}
        if gps:
            self.rows["GPS"] = {"mode": "#", "auth": False, "conf": gps_configured_noselect, "offset": 0.002}
        if pps:
            self.rows["PPS"] = {"mode": "#", "auth": False, "conf": False, "offset": 0.0}
        for i in range(network):
            self.rows[f"192.0.2.{i + 1}"] = {"mode": "^", "auth": nts, "conf": False, "offset": 0.0001 * i}
        self.effective = {n for n, r in self.rows.items() if r["conf"]}
        self.calls = []
        self.down = False
        self.fail = False

    def restart(self):
        self.effective = {n for n, r in self.rows.items() if r["conf"]}

    def selectdata(self):
        if self.down:
            return []
        # Wie chrony 4.6: Nach selectopts steht die Option auch in der Spalte „konfiguriert“.
        return [{"name": n, "authenticated": r["auth"], "select_state": "noselect" if n in self.effective else "best",
                 "configured_options": ["noselect"] if n in self.effective else [],
                 "effective_options": ["noselect"] if n in self.effective else []} for n, r in self.rows.items()]

    def sources(self):
        if self.down:
            return []
        # Wie chrony 4.6: abgewählte Quellen stehen mit „?“ da, werden aber weiter gemessen (reach 377).
        return [{"name": n, "mode": r["mode"], "state": "?" if n in self.effective else "+",
                 "reach": r.get("reach", 255), "offset": r["offset"]} for n, r in self.rows.items()]

    def selectopts(self, name, sign):
        self.calls.append((name, sign))
        if self.fail or self.down or name not in self.rows or name in getattr(self, "refuse", ()):
            raise selectctl.SelectError("506 Cannot talk to daemon")
        if sign == "+":
            self.effective.add(name)
        else:
            self.effective.discard(name)

    def select(self):
        return selectctl.by_name(self.selectdata())


class StoreCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = settings.DATA_DIR
        settings.DATA_DIR = os.path.join(self.tmp, "data")
        self.chrony = FakeChrony(**getattr(self, "fake_args", {}))
        self.addCleanup(selectctl.set_port(self.chrony))
        selectctl.reset_for_tests()
        self.addCleanup(self._cleanup)
        self.events = []
        self.mono = [0.0]
        self.wall = [1_800_000_000.0]

    def _cleanup(self):
        selectctl.reset_for_tests()
        gnssguard._READY["for"] = None
        holdover._READY["for"] = None
        store.close_all()
        settings.DATA_DIR = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def guard(self):
        return gnssguard.Guard(emit=lambda *a: self.events.append(a), clock=lambda: self.mono[0],
                               wall=lambda: self.wall[0])


CFG = {"gps_enable": True, "gps_refid": "GPS", "gnss_guard": "lock", "gnss_notify": "stoerung"}


def jump_obs(t, rng, jump=True):
    return outdoor(t, rng, time_shift=0.08 if jump else 0.0)


class LockCase(StoreCase):
    """Hilfen: Beobachtungen im 10-s-Takt einspeisen (ohne eigene Tests)."""

    def feed(self, guard, seconds, jump, cfg=CFG, rng=None, step=10.0):
        rng = rng or random.Random(5)
        end = self.mono[0] + seconds
        while self.mono[0] < end:
            self.mono[0] += step
            self.wall[0] += step
            guard.tick(cfg, obs=jump_obs(self.mono[0], rng, jump), select=self.chrony.select())
        return guard

    def baseline(self, guard, cfg=CFG):
        return self.feed(guard, 2400, False, cfg)


class LockTest(LockCase):

    def test_report_mode_only_reports(self):
        guard = self.baseline(self.guard(), dict(CFG, gnss_guard="report"))
        self.feed(guard, 60, True, dict(CFG, gnss_guard="report"))
        self.assertEqual(guard.stage, "stoerung")
        self.assertEqual(self.chrony.calls, [])
        crit = [e for e in self.events if e[1] == "crit"]
        self.assertEqual(len(crit), 1)
        self.assertTrue(crit[0][2].startswith("GNSS-Störung: GPS-Zeit weicht"))
        self.assertTrue(crit[0][3]["notify"])
        self.assertEqual(crit[0][3]["subject"], "gnss")

    def test_auto_lock_and_release_after_30_min(self):
        guard = self.baseline(self.guard())
        self.feed(guard, 60, True)
        self.assertIn("GPS", self.chrony.effective)
        self.assertEqual(self.chrony.calls, [("GPS", "+")])
        self.assertTrue(any(e[2].startswith("GPS automatisch gesperrt") for e in self.events))
        # Neuer Prozess liest den Zustand aus SQLite.
        self.assertTrue(gnssguard.load("lock")["locked"])
        # Störung vorbei: Hysterese (5 min) + 30 min Ruhe → Freigabe.
        self.feed(guard, 300 + 1700, False)
        self.assertIn("GPS", self.chrony.effective)
        self.feed(guard, 400, False)
        self.assertNotIn("GPS", self.chrony.effective)
        self.assertTrue(any(e[2].startswith("GPS-Sperre aufgehoben – 30 min") for e in self.events))
        self.assertTrue(any(e[2] == "GNSS wieder unauffällig" for e in self.events))

    def test_fourth_lock_needs_manual_release(self):
        guard = self.baseline(self.guard())
        for _ in range(3):
            self.feed(guard, 60, True)
            self.assertIn("GPS", self.chrony.effective)
            self.feed(guard, 2400, False)
            self.assertNotIn("GPS", self.chrony.effective)
        self.feed(guard, 60, True)
        self.assertIn("GPS", self.chrony.effective)
        self.assertFalse(guard.lock_status()["auto_release"])
        self.feed(guard, 4000, False)
        self.assertIn("GPS", self.chrony.effective)       # bleibt bis zur Freigabe von Hand
        guard.action(CFG, {"action": "unlock"})
        self.assertNotIn("GPS", self.chrony.effective)
        self.assertEqual(guard.lock_status()["auto_releases"], 0)

    def test_pure_jamming_never_locks(self):
        guard = self.guard()
        rng = random.Random(9)
        for i in range(400):
            self.mono[0] += 10
            shift = -15.0 if i > 240 else 0.0
            guard.tick(CFG, obs=outdoor(self.mono[0], rng, cn0_shift=shift), select=self.chrony.select())
        self.assertEqual(guard.stage, "hinweis")
        self.assertEqual(self.chrony.calls, [])
        info = [e for e in self.events if e[2].startswith("GNSS-Hinweis")]
        self.assertEqual(len(info), 1)
        self.assertEqual(info[0][1], "info")
        self.assertFalse(info[0][3]["notify"])

    def test_manual_lock_survives_chronyd_restart_and_new_process(self):
        guard = self.guard()
        status = guard.action(CFG, {"action": "lock"})
        self.assertTrue(status["lock"]["locked"])
        self.assertIn("GPS", self.chrony.effective)
        self.chrony.restart()                              # Einstellungen gespeichert → chronyd neu
        guard.tick(dict(CFG, gnss_guard="report"), obs={"t": 1.0}, select=self.chrony.select())
        self.assertIn("GPS", self.chrony.effective)
        self.assertTrue(any("nach Neustart von chronyd erneuert" in e[2] for e in self.events))
        # ntp-gui neu gestartet und chronyd auch: neue Instanz setzt die Sperre aus SQLite neu.
        selectctl.reset_for_tests()
        self.chrony.restart()
        fresh = self.guard()
        fresh.tick(dict(CFG, gnss_guard="off"), obs={"t": 1.0}, select=self.chrony.select())
        self.assertIn("GPS", self.chrony.effective)        # von Hand gesperrt: bleibt auch bei „aus“
        fresh.action(CFG, {"action": "unlock"})
        self.assertNotIn("GPS", self.chrony.effective)
        with self.assertRaises(gnssguard.GuardError):
            fresh.action(CFG, {"action": "unlock"})

    def test_pps_locked_with_gps(self):
        self.chrony = FakeChrony(pps=True)
        selectctl.set_port(self.chrony)
        guard = self.guard()
        guard.action(CFG, {"action": "lock"})
        self.assertEqual(self.chrony.effective, {"GPS", "PPS"})

    def test_lock_errors(self):
        guard = self.guard()
        with self.assertRaises(gnssguard.GuardError):
            guard.action(dict(CFG, gps_enable=False), {"action": "lock"})
        with self.assertRaises(gnssguard.GuardError):
            guard.action(dict(CFG, gps_refid="NMEA"), {"action": "lock"})
        self.chrony.fail = True
        with self.assertRaises(gnssguard.GuardError):
            guard.action(CFG, {"action": "lock"})
        self.assertFalse(guard.lock_status()["locked"])
        with self.assertRaises(gnssguard.GuardError):
            guard.action(CFG, {"action": "kaputt"})

    def test_auto_lock_released_when_switched_to_report(self):
        guard = self.baseline(self.guard())
        self.feed(guard, 60, True)
        self.assertIn("GPS", self.chrony.effective)
        self.feed(guard, 10, True, dict(CFG, gnss_guard="report"))
        self.assertNotIn("GPS", self.chrony.effective)

    def test_manual_unlock_suppresses_relock_during_episode(self):
        guard = self.baseline(self.guard())
        self.feed(guard, 60, True)
        guard.action(CFG, {"action": "unlock"})
        self.feed(guard, 120, True)
        self.assertNotIn("GPS", self.chrony.effective)


class ConfiguredNoselectTest(StoreCase):
    fake_args = {"gps_configured_noselect": True}

    def test_never_unselects_configured_noselect(self):
        selectctl.hold("gps-lock", ["GPS"], self.chrony.select())
        self.assertEqual(self.chrony.calls, [])            # war schon noselect
        released, failed = selectctl.release("gps-lock", self.chrony.select())
        self.assertEqual((released, failed), ([], []))
        self.assertIn("GPS", self.chrony.effective)
        self.assertEqual(self.chrony.calls, [])

    def test_observe_only_set_during_lock_is_kept(self):
        # Gesperrt, dann Einstellung „nur beobachten“ (chrony.conf: refclock … refid GPS … noselect).
        self.chrony = FakeChrony()
        selectctl.set_port(self.chrony)
        selectctl.hold("gps-lock", ["GPS"], self.chrony.select())
        self.assertEqual(selectctl.added("gps-lock"), {"GPS"})
        conf = os.path.join(self.tmp, "chrony.conf")
        with open(conf, "w", encoding="utf-8") as handle:
            handle.write("server 192.0.2.1 iburst\nrefclock SHM 0 refid GPS offset 0 delay 0.2 noselect\n")
        saved = os.environ.get("CHRONY_CONF")
        os.environ["CHRONY_CONF"] = conf
        try:
            self.assertEqual(selectctl.conf_noselect_refids(), {"GPS"})
            selectctl.release("gps-lock", self.chrony.select())
        finally:
            if saved is None:
                os.environ.pop("CHRONY_CONF", None)
            else:
                os.environ["CHRONY_CONF"] = saved
        self.assertIn("GPS", self.chrony.effective)
        self.assertEqual(self.chrony.calls, [("GPS", "+")])

    def test_restart_forgets_what_conf_now_selects(self):
        # PPS war schon vor der Sperre noselect (Konfiguration), GPS hat ntp-gui abgewählt.
        self.chrony = FakeChrony(pps=True)
        self.chrony.rows["PPS"]["conf"] = True
        self.chrony.restart()
        selectctl.set_port(self.chrony)
        selectctl.hold("gps-lock", ["GPS", "PPS"], self.chrony.select())
        self.assertEqual(selectctl.added("gps-lock"), {"GPS"})
        self.chrony.restart()
        self.assertEqual(selectctl.reapply("gps-lock", self.chrony.select()), ["GPS"])
        selectctl.release("gps-lock", self.chrony.select())
        self.assertEqual(self.chrony.effective, {"PPS"})

    def test_invalid_names_rejected(self):
        with self.assertRaises(selectctl.SelectError):
            selectctl.hold("x", ["GPS; reboot"], {"GPS; reboot": {}})


# =========================================================================================
class HoldoverTest(StoreCase):
    fake_args = {"pps": True}

    def make(self):
        return holdover.HoldoverTest(emit=lambda *a: self.events.append(a), wall=lambda: self.wall[0])

    def run_for(self, test, seconds, drift_ppm=0.0, step=10.0):
        end = self.wall[0] + seconds
        while self.wall[0] < end:
            self.wall[0] += step
            for name, row in self.chrony.rows.items():
                if row["mode"] == "^":
                    row["offset"] += drift_ppm * 1e-6 * step
            result = test.tick({}, self.chrony.select())
            if result:
                return result
        return None

    def test_full_run_restores_and_reports(self):
        test = self.make()
        status = test.start({"action": "start", "hours": 1, "include_network": True, "limit_ms": 50})
        self.assertTrue(status["active"])
        self.assertEqual(self.chrony.effective, set(self.chrony.rows))   # alle abgewählt
        self.assertTrue(self.events[-1][3]["notify"] is False)
        self.run_for(test, 30, drift_ppm=1.0)
        self.assertEqual(test.status()["run"]["measured"], 3)       # abgewählt („?“), aber gemessen
        result = self.run_for(test, 3700, drift_ppm=1.0)
        self.assertEqual(result["outcome"], "done")
        self.assertEqual(self.chrony.effective, set())                    # alle wieder auswählbar
        self.assertRegex(result["sentence"], r"^Die Uhr hält 3,6 ms in 1 h$")
        self.assertAlmostEqual(result["drift_ppm"], 1.0, delta=0.05)
        stored = test.results()
        self.assertEqual(stored[0]["outcome"], "done")
        self.assertIn("Die Uhr hält", self.events[-1][2])

    def test_gps_only_keeps_network(self):
        test = self.make()
        test.start({"hours": 2, "include_network": False})
        self.assertEqual(self.chrony.effective, {"GPS", "PPS"})
        test.abort(self.chrony.select())
        self.assertEqual(self.chrony.effective, set())
        self.assertEqual(test.results()[0]["outcome"], "aborted")

    def test_limit_aborts(self):
        test = self.make()
        test.start({"hours": 24, "limit_ms": 10})
        result = self.run_for(test, 24 * 3600, drift_ppm=20.0)
        self.assertEqual(result["outcome"], "limit")
        self.assertLess(result["duration_s"], 900)
        self.assertEqual(self.chrony.effective, set())
        self.assertEqual(self.events[-1][1], "warn")

    def test_chronyd_restart_aborts_cleanly(self):
        test = self.make()
        test.start({"hours": 2})
        self.run_for(test, 120)
        self.chrony.restart()
        result = test.tick({}, self.chrony.select())
        self.assertEqual(result["outcome"], "restart")
        self.assertFalse(test.state()["active"])
        self.assertEqual(self.chrony.effective, set())
        self.assertIn("chronyd neu gestartet", self.events[-1][2])

    def test_deadline_persists_across_web_restart(self):
        test = self.make()
        test.start({"hours": 1})
        selectctl.reset_for_tests()
        self.wall[0] += 2 * 3600
        fresh = self.make()                                  # neuer Prozess: Zustand aus SQLite
        result = fresh.tick({}, self.chrony.select())
        self.assertEqual(result["outcome"], "done")
        self.assertEqual(self.chrony.effective, set())

    def test_needs_two_references(self):
        self.chrony = FakeChrony(network=1)
        selectctl.set_port(self.chrony)
        with self.assertRaises(holdover.HoldoverError) as ctx:
            self.make().start({"hours": 1})
        self.assertIn("mindestens 2", str(ctx.exception))
        self.assertEqual(self.chrony.calls, [])

    def test_validation(self):
        test = self.make()
        for bad in ({"hours": 0.5}, {"hours": 25}, {"hours": "x"}, {"limit_ms": 0}, {"include_network": "ja"},
                    {"hours": float("nan")}):
            with self.subTest(bad=bad), self.assertRaises(holdover.HoldoverError):
                test.start(bad)
        self.assertEqual(self.chrony.calls, [])
        test.start({"hours": 1})
        with self.assertRaises(holdover.HoldoverError):
            test.start({"hours": 1})

    def test_lock_survives_holdover(self):
        guard = self.guard()
        guard.action(CFG, {"action": "lock"})
        test = self.make()
        test.start({"hours": 1})
        self.assertEqual(self.chrony.effective, set(self.chrony.rows))
        test.abort(self.chrony.select())
        self.assertEqual(self.chrony.effective, {"GPS", "PPS"})     # Sperre bleibt
        guard.action(CFG, {"action": "unlock"})
        self.assertEqual(self.chrony.effective, set())

    def test_unlock_during_holdover_keeps_gps_off(self):
        test = self.make()
        test.start({"hours": 1})
        guard = self.guard()
        # Alle Netzquellen sind im Test abgewählt: Sperren nur mit ausdrücklicher Bestätigung.
        with self.assertRaises(gnssguard.GuardError) as ctx:
            guard.action(CFG, {"action": "lock"})
        self.assertIn("Trotzdem sperren", str(ctx.exception))
        guard.action(CFG, {"action": "lock", "force": True})
        guard.action(CFG, {"action": "unlock"})
        self.assertIn("GPS", self.chrony.effective)                  # Holdover hält es noch
        test.abort(self.chrony.select())
        self.assertEqual(self.chrony.effective, set())

    def test_release_retried_when_selectopts_fails(self):
        test = self.make()
        test.start({"hours": 1})
        self.assertIsNone(test.tick({}, {}))               # chronyd antwortet nicht: nichts tun
        self.chrony.fail = True
        self.wall[0] += 3700
        result = test.tick({}, self.chrony.select())
        self.assertEqual(result["outcome"], "done")
        self.assertTrue(test.state().get("release_pending"))
        self.assertIn("erneut versucht", self.events[-1][2])
        self.chrony.fail = False
        test.tick({}, self.chrony.select())
        self.assertEqual(self.chrony.effective, set())
        self.assertFalse(test.state().get("release_pending"))


# =========================================================================================
class PrivacyAndWiringTest(unittest.TestCase):
    def test_position_never_in_status(self):
        old = gps._setting
        gps._setting = lambda key: {"gps_enable": True, "gps_show_position": False, "gps_device": "/dev/x",
                                    "gps_pps_device": "", "gps_pps_shm": False}[key]
        saved_poll = gps.poll_gpsd
        gps.poll_gpsd = lambda timeout=4.0: {"TPV": {"mode": 3, "lat": 45.12345, "lon": 10.54321, "eph": 7.0},
                                             "SKY": {"satellites": [{"PRN": 1, "ss": 40, "used": True}]}}
        gps._CACHE.clear()
        try:
            state = gps.status()
        finally:
            gps._setting, gps.poll_gpsd = old, saved_poll
            gps._CACHE.clear()
        self.assertNotIn("lat", state)
        self.assertNotIn("45.12345", json.dumps(state))
        self.assertEqual(gps.private_position(), (45.12345, 10.54321, 7.0))

    def test_status_shows_reception_only_as_stage(self):
        tmp = tempfile.mkdtemp()
        saved = settings.DATA_DIR
        settings.DATA_DIR = os.path.join(tmp, "data")
        try:
            guard = gnssguard.Guard(emit=lambda *a: None, clock=lambda: 0.0, wall=lambda: 1.8e9)
            rng = random.Random(17)
            t = 0.0
            while t < 3600.0:
                guard.detector.update(weak_obs(t, rng))
                t += 10.0
            pos = guard.status(CFG)["position"]
        finally:
            gnssguard._READY["for"] = None
            store.close_all()
            settings.DATA_DIR = saved
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(pos["reception"], "schwach")
        self.assertIs(pos["strict"], True)
        self.assertIs(pos["strict_geometry"], True)
        self.assertEqual(set(pos), {"learned", "deviation_m", "reception", "strict", "strict_geometry"})

    def test_notification_without_coordinates(self):
        det, _stages, _t = run_scenario(lambda dt: {"pos_shift": 800.0})
        title = "GNSS-Störung: " + det.signals["position"].text
        out = egress.notify_message({"title": title, "level": "crit", "kind": "gps", "time": 1.8e9})
        self.assertIn("800 m", out["title"])
        self.assertEqual(egress.check_no_leaks(out), [])

    def test_router_respects_notify_false(self):
        router = notify.ChannelRouter({"min_level": "info", "kinds": [], "debounce_min": 0, "resolved": True},
                                      clock=lambda: 1.0, wall=lambda: 1.0)
        self.assertEqual(router.offer({"kind": "gps", "level": "warn", "title": "GNSS-Warnung: x",
                                       "data": {"subject": "gnss", "notify": False}}), [])
        sent = router.offer({"kind": "gps", "level": "crit", "title": "GNSS-Störung: x",
                             "data": {"subject": "gnss", "notify": True}})
        self.assertEqual(len(sent), 1)
        done = router.offer({"kind": "gps", "level": "info", "title": "GNSS wieder unauffällig",
                             "data": {"subject": "gnss", "resolves": True}})
        self.assertTrue(done and done[0]["resolved"])

    def test_notify_threshold_setting(self):
        emitted = []
        guard = gnssguard.Guard(emit=lambda *a: emitted.append(a), clock=lambda: 0.0, wall=lambda: 0.0)
        for i in range(5):
            guard.detector.update({"t": i * 10.0, "gps_state": "x", "sats": {f"GPS:{k}": 40.0 for k in range(8)}})
        guard._stage_event("warnung", {"gnss_notify": "warnung"})
        guard._stage_event("warnung", {"gnss_notify": "stoerung"})
        self.assertEqual([e[3]["notify"] for e in emitted], [True, False])
        self.assertEqual(emitted[0][1], "warn")

    def test_api_scopes(self):
        self.assertEqual(apiv1.required_scope("GET", "/api/v1/gnss"), "read")
        self.assertEqual(apiv1.required_scope("POST", "/api/gnss"), "admin")
        self.assertEqual(apiv1.required_scope("GET", "/api/v1/holdover"), "read")
        self.assertEqual(apiv1.required_scope("POST", "/api/v1/holdover"), "admin")

    def test_settings_fields(self):
        fields = {f["key"]: f for f in settings.SCHEMA}
        for key, default in (("gnss_guard", "report"), ("gnss_notify", "stoerung")):
            self.assertEqual(fields[key]["default"], default)
            self.assertTrue(fields[key]["env"])
            self.assertTrue(fields[key]["help"])
        with self.assertRaises(Exception):
            fields["gnss_guard"]["convert"]("immer")

    def test_selectopts_command_line(self):
        calls = []
        saved = chrony.run
        chrony.run = lambda *a, **k: calls.append(a) or "200 OK"
        try:
            selectctl.ChronyPort().selectopts("GPS", "+")
        finally:
            chrony.run = saved
        self.assertEqual(calls, [("selectopts", "GPS", "+noselect")])

    def test_insights(self):
        items = gnssguard.insights({"stage": "stoerung", "signals": [{"active": True, "text": "GPS-Zeit weicht 50 ms ab"}],
                                    "lock": {"locked": True, "manual": False, "auto_release": True}})
        self.assertEqual([i["key"] for i in items], ["gnss_stage", "gnss_lock"])
        self.assertEqual(items[0]["level"], "crit")
        run = {"active": True, "run": {"remaining_s": 3600, "deviation_ms": 1.5}}
        self.assertEqual(holdover.insights(run)[0]["key"], "holdover_running")
        self.assertEqual(holdover.insights({"active": False}), [])


# =========================================================================================
# Prüfbefunde (Review 1.5): feste Anker, eingefrorene Grundlinien, Daten fehlen, Übergaben
# =========================================================================================
def ramp(rate_ms_per_min):
    return lambda dt: {"time_shift": rate_ms_per_min / 1000.0 * dt / 60.0}


class AnchorReplayTest(unittest.TestCase):
    def test_constant_spoof_stays_stoerung_for_3h(self):
        det, stages, t0 = run_scenario(lambda dt: {"time_shift": 0.080}, after_s=3 * 3600.0)
        after = [s for t, s in stages if t >= t0 + 60.0]
        self.assertEqual(set(after), {"stoerung"})       # wird nie zur neuen Normalität
        self.assertAlmostEqual(det.signals["time"].detail["deviation_ms"], 80.0, delta=5.0)

    def test_slow_ramps_detected(self):
        # Langsames Wegziehen (carry-off): früher nie erkannt, jetzt gegen den Anker.
        for rate in (0.5, 1.0, 2.0):
            with self.subTest(rate=rate):
                _det, stages, t0 = run_scenario(ramp(rate), after_s=3 * 3600.0)
                delay = first(stages, t0, "stoerung")
                self.assertIsNotNone(delay, f"{rate} ms/min nicht erkannt")
                self.assertLess(delay, 3 * 3600.0)
                # erkannt, bevor die Zeit 150 ms weggezogen ist
                self.assertLess(rate * delay / 60.0, 150.0)

    def test_vk162_still_quiet_with_anchor(self):
        det = gnssguard.Detector()
        for obs in vk162_observations(4):
            det.update(obs)
        self.assertFalse(det.signals["time"].active)
        self.assertIsNotNone(det.time_anchor)

    def test_position_jump_stays_frozen(self):
        det, stages, t0 = run_scenario(lambda dt: {"pos_shift": 500.0}, after_s=2 * 3600.0)
        after = [s for t, s in stages if t >= t0 + 60.0]
        self.assertEqual(set(after), {"stoerung"})        # Referenz lernt den falschen Ort nicht
        self.assertTrue(det.signals["position"].active)

    def test_slow_position_drift_detected(self):
        _det, stages, t0 = run_scenario(lambda dt: {"pos_shift": 300.0 * dt / 3600.0}, after_s=3 * 3600.0)
        self.assertIsNotNone(first(stages, t0, "stoerung"))

    def test_persistent_falseticker_with_nts_is_strong(self):
        # GPS war 40 min brauchbar, dann „x“ ohne Einstellungsänderung: stark nach 5 min mit NTS –
        # auch ohne neue Abweichung im Zeitabgleich (ein langsamer Spoofer zieht den Anker mit).
        def run(seconds, ref_kind="nts", shift=0.015, seed=4):
            rng = random.Random(seed)
            det = gnssguard.Detector()
            t = 0.0
            while t < 2400.0:
                det.update(outdoor(t, rng))
                t += 10.0
            end = t + seconds
            while t < end:
                det.update(dict(outdoor(t, rng, time_shift=shift), gps_state="x", ref_kind=ref_kind))
                t += 10.0
            return det
        det = run(600.0)
        self.assertFalse(det.signals["time"].active)
        self.assertEqual(det.stage(), "stoerung")
        self.assertEqual(det.signals["falseticker"].strength, "strong")
        self.assertIn("NTS-Quellen", det.signals["falseticker"].text)
        # Ohne NTS bleibt es ein schwaches Signal (Hinweis).
        self.assertEqual(run(600.0, ref_kind="ntp").stage(), "hinweis")
        # Kurzzeitig (unter 5 min) auch mit NTS nur Hinweis.
        self.assertEqual(run(200.0).stage(), "hinweis")
        # Auch mit gleichem Abstand wie gelernt: Das GPS war brauchbar und ist es ohne Änderung nicht mehr.
        self.assertEqual(run(1800.0, shift=0.0).stage(), "stoerung")

    def test_falseticker_gross_error_is_strong_without_baseline(self):
        rng = random.Random(9)
        det = gnssguard.Detector()
        for i in range(60):
            det.update(dict(outdoor(i * 10.0, rng, time_shift=1.5), gps_state="x"))
        self.assertEqual(det.stage(), "stoerung")
        self.assertEqual(det.signals["falseticker"].strength, "strong")

    def test_active_signal_expires_without_data(self):
        det, _stages, _t0 = run_scenario(lambda dt: {"pos_shift": 500.0}, after_s=60.0)
        self.assertEqual(det.stage(), "stoerung")
        t = 2400.0 + 60.0
        changes = {}
        while t < 2400.0 + 6 * 3600.0:
            t += 10.0
            result = det.update({"t": t, "mode": 2, "sats": None, "gps_state": "?"})
            changes.update(result["changes"])
        self.assertEqual(det.stage(), "ok")
        self.assertEqual(changes.get("position"), "off")
        self.assertTrue(det.signals["position"].stale)


class _SlowSources(FakeChrony):
    """sources() blockiert, bis der Test es freigibt – wie ein chronyd im Neustart."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.entered = threading.Event()
        self.go = threading.Event()

    def sources(self):
        self.entered.set()
        self.go.wait(30.0)
        return super().sources()


class ReviewGuardTest(LockCase):
    def test_constant_spoof_keeps_lock_for_3h(self):
        guard = self.baseline(self.guard())
        self.feed(guard, 3 * 3600, True)
        self.assertEqual(guard.stage, "stoerung")
        self.assertIn("GPS", self.chrony.effective)
        self.assertFalse([e for e in self.events if "GPS-Sperre aufgehoben" in e[2]])
        self.assertFalse([e for e in self.events if e[2] == "GNSS wieder unauffällig"])

    def test_spoof_present_after_ntp_gui_restart(self):
        guard = self.baseline(self.guard(), dict(CFG, gnss_guard="report"))
        self.assertIsNotNone(gnssguard.load("time_anchor").get("value"))
        # Neustart von ntp-gui – der Spoofer ist schon da, bevor die neue Grundlinie entsteht.
        fresh = self.guard()
        self.feed(fresh, 900, True, dict(CFG, gnss_guard="report"))
        self.assertEqual(fresh.stage, "stoerung")
        self.assertTrue(fresh.detector.signals["time"].active)

    def test_gps_settings_change_relearns_time(self):
        guard = self.baseline(self.guard())
        self.assertIsNotNone(guard.detector.time_anchor)
        self.feed(guard, 10, False, dict(CFG, gps_offset=0.05))
        self.assertTrue(any("GPS-Einstellungen geändert" in e[2] for e in self.events))
        self.assertIsNone(guard.detector.time_anchor)
        self.assertIsNone(gnssguard.load("time_anchor").get("value"))
        self.feed(guard, 900, False, dict(CFG, gps_offset=0.05))
        self.assertEqual(guard.stage, "ok")
        self.assertIsNotNone(guard.detector.time_anchor)

    def test_relearn_forgets_stored_anchor(self):
        guard = self.baseline(self.guard())
        guard.action(CFG, {"action": "relearn"})
        self.assertIsNone(gnssguard.load("time_anchor").get("value"))
        self.assertIsNone(guard.detector.time_anchor)

    def test_relearn_time_is_kept_for_autocal(self):
        guard = self.baseline(self.guard())
        self.assertIsNone(guard.relearned_at())
        guard.action(CFG, {"action": "relearn"})
        self.assertEqual(guard.relearned_at(), self.wall[0])
        self.assertEqual(self.guard().relearned_at(), self.wall[0])   # übersteht einen Neustart

    def test_stale_episode_ends_and_lock_releases(self):
        guard = self.baseline(self.guard())
        self.feed(guard, 60, True)
        self.assertIn("GPS", self.chrony.effective)
        end = self.mono[0] + 3 * 3600
        while self.mono[0] < end:                     # danach: kein Fix, GPS unerreichbar
            self.mono[0] += 10
            self.wall[0] += 10
            guard.tick(CFG, obs={"t": self.mono[0], "mode": 2, "gps_state": "?"}, select=self.chrony.select())
        self.assertEqual(guard.stage, "ok")
        ends = [e for e in self.events if e[2] == "GNSS wieder unauffällig"]
        self.assertEqual(len(ends), 1)
        self.assertIn("keine Messwerte mehr", ends[0][3]["why"])
        self.assertNotIn("GPS", self.chrony.effective)    # 30 min Ruhe → automatische Freigabe

    def test_status_not_blocked_by_slow_chronyd(self):
        slow = _SlowSources()
        selectctl.set_port(slow)
        guard = self.guard()
        saved = gnssguard.live_observation
        gnssguard.live_observation = lambda cfg, now, select, sources=None: {"t": now}
        self.addCleanup(setattr, gnssguard, "live_observation", saved)
        worker = threading.Thread(target=guard.tick, args=(CFG,), kwargs={"select": slow.select()}, daemon=True)
        worker.start()
        self.assertTrue(slow.entered.wait(10.0))
        result = {}
        reader = threading.Thread(target=lambda: result.update(status=guard.status(CFG)), daemon=True)
        reader.start()
        reader.join(10.0)
        try:
            self.assertFalse(reader.is_alive(), "status() wartet auf chronyc")
            self.assertIn("stage", result["status"])
        finally:
            slow.go.set()
            worker.join(10.0)
        self.assertFalse(worker.is_alive())


class NoOtherSourceTest(LockCase):
    fake_args = {"network": 0}

    def test_auto_lock_skipped_without_other_sources(self):
        guard = self.baseline(self.guard())
        self.feed(guard, 600, True)
        self.assertEqual(guard.stage, "stoerung")
        self.assertNotIn("GPS", self.chrony.effective)
        self.assertEqual(self.chrony.calls, [])
        skipped = [e for e in self.events if e[2].startswith("GPS-Sperre ausgelassen")]
        self.assertEqual(len(skipped), 1)                  # einmal je Episode, nicht jede 10 s
        self.assertEqual(skipped[0][1], "warn")
        self.assertEqual(guard.lock_status()["other_sources"], 0)

    def test_skip_note_during_holdover_comes_again_after_test(self):
        """Prüfbefund 1.5.3: Während eines Holdover-Tests ist „Sperre ausgelassen“ nur ein Vermerk –
        besteht die Lage danach weiter, kommt die Warnung noch einmal (nicht „einmal je Episode verbraucht“)."""
        running = [True]
        with mock.patch.object(gnssguard, "_holdover_running", lambda: running[0]):
            guard = self.baseline(self.guard())
            self.feed(guard, 600, True)
            self.assertEqual(len([e for e in self.events if e[2].startswith("GPS-Sperre ausgelassen")]), 1)
            running[0] = False
            self.feed(guard, 60, True)
            self.feed(guard, 60, True)
        skipped = [e for e in self.events if e[2].startswith("GPS-Sperre ausgelassen")]
        self.assertEqual(len(skipped), 2)

    def test_manual_lock_needs_force(self):
        guard = self.guard()
        with self.assertRaises(gnssguard.GuardError) as ctx:
            guard.action(CFG, {"action": "lock"})
        self.assertTrue(ctx.exception.conflict)
        self.assertNotIn("GPS", self.chrony.effective)
        status = guard.action(CFG, {"action": "lock", "force": True})
        self.assertTrue(status["lock"]["locked"])
        self.assertIn("GPS", self.chrony.effective)
        items = gnssguard.insights(status)
        self.assertIn("läuft frei", [i for i in items if i["key"] == "gnss_lock"][0]["text"])


class SelectPersistenceTest(StoreCase):
    fake_args = {"pps": True}

    def make(self):
        return holdover.HoldoverTest(emit=lambda *a: self.events.append(a), wall=lambda: self.wall[0])

    def test_handover_lock_to_holdover_survives_restart(self):
        guard = self.guard()
        guard.action(CFG, {"action": "lock"})
        test = self.make()
        test.start({"hours": 1})
        guard.action(CFG, {"action": "unlock"})            # GPS/PPS gehen an den Holdover-Test über
        self.assertEqual(self.chrony.effective, set(self.chrony.rows))
        selectctl.reset_for_tests()                          # Neustart von ntp-gui
        fresh_test, fresh_guard = self.make(), self.guard()
        fresh_guard.status(CFG)
        fresh_test.abort(self.chrony.select())
        self.assertEqual(self.chrony.effective, set())

    def test_handover_holdover_to_lock_survives_restart(self):
        test = self.make()
        test.start({"hours": 1})
        guard = self.guard()
        guard.action(CFG, {"action": "lock", "force": True})   # GPS war schon abgewählt: added = []
        test.abort(self.chrony.select())                         # GPS/PPS gehen an die Sperre über
        self.assertEqual(self.chrony.effective, {"GPS", "PPS"})
        selectctl.reset_for_tests()
        fresh = self.guard()
        status = fresh.action(CFG, {"action": "unlock"})
        self.assertFalse(status["lock"]["locked"])
        self.assertEqual(self.chrony.effective, set())

    def test_runtime_file_lists_locked_sources_only(self):
        path = os.path.join(settings.DATA_DIR, "noselect.list")
        guard = self.guard()
        guard.action(CFG, {"action": "lock"})
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "GPS\nPPS\n")
        test = self.make()
        test.start({"hours": 1})
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "GPS\nPPS\n")      # Holdover-Quellen nicht (Test bricht ab)
        guard.action(CFG, {"action": "unlock"})
        self.assertFalse(os.path.exists(path))
        test.abort(self.chrony.select())

    def test_orphan_from_runtime_file_released(self):
        os.makedirs(settings.DATA_DIR, exist_ok=True)
        with open(os.path.join(settings.DATA_DIR, "noselect.list"), "w", encoding="utf-8") as handle:
            handle.write("GPS\n")
        # Supervisor hat GPS nach dem chronyd-Start abgewählt; jemand anders hat 192.0.2.1 abgewählt.
        self.chrony.effective = {"GPS", "192.0.2.1"}
        selectctl.reset_for_tests()
        guard = self.guard()
        guard.tick(dict(CFG, gnss_guard="report"), obs={"t": 1.0}, select=self.chrony.select())
        self.assertEqual(self.chrony.effective, {"192.0.2.1"})
        self.assertTrue(any("Übrig gebliebene Abwahl" in e[2] for e in self.events))

    def test_stale_hold_without_lock_released(self):
        selectctl.hold("gps-lock", ["GPS"], self.chrony.select())
        guard = self.guard()                                  # gespeicherter Zustand: nicht gesperrt
        guard.tick(dict(CFG, gnss_guard="report"), obs={"t": 1.0}, select=self.chrony.select())
        self.assertNotIn("GPS", self.chrony.effective)

    def test_reapply_keeps_added_when_only_some_missing(self):
        selectctl.hold("gps-lock", ["GPS", "PPS"], self.chrony.select())
        self.chrony.effective.discard("PPS")                 # jemand hat nur PPS wieder freigegeben
        self.assertEqual(selectctl.reapply("gps-lock", self.chrony.select()), ["PPS"])
        self.assertEqual(selectctl.added("gps-lock"), {"GPS", "PPS"})
        selectctl.release("gps-lock", self.chrony.select())
        self.assertEqual(self.chrony.effective, set())


class HoldoverReviewTest(StoreCase):
    fake_args = {"pps": True}

    def make(self):
        return holdover.HoldoverTest(emit=lambda *a: self.events.append(a), wall=lambda: self.wall[0])

    def run_for(self, test, seconds, step=10.0):
        end = self.wall[0] + seconds
        while self.wall[0] < end:
            self.wall[0] += step
            result = test.tick({}, self.chrony.select())
            if result:
                return result
        return None

    def spread_refs(self):
        for name, offset in zip(sorted(n for n in self.chrony.rows if n.startswith("192.")), (0.0, 0.006, 0.014)):
            self.chrony.rows[name]["offset"] = offset

    def test_reference_drop_causes_no_jump(self):
        self.spread_refs()
        test = self.make()
        test.start({"hours": 1, "limit_ms": 1})
        self.assertIsNone(self.run_for(test, 600))
        self.chrony.rows["192.0.2.3"]["reach"] = 0           # der Ausreißer (14 ms) fällt aus
        self.assertIsNone(self.run_for(test, 600))
        self.assertAlmostEqual(test.status()["run"]["deviation_ms"], 0.0, delta=0.001)
        self.chrony.rows["192.0.2.3"]["reach"] = 255          # und kommt zurück
        result = self.run_for(test, 3000)
        self.assertEqual(result["outcome"], "done")
        self.assertAlmostEqual(result["deviation_ms"], 0.0, delta=0.001)

    def test_too_few_common_references_skip_points(self):
        self.spread_refs()
        test = self.make()
        test.start({"hours": 1, "limit_ms": 1})
        self.chrony.rows["192.0.2.2"]["reach"] = 0
        self.chrony.rows["192.0.2.3"]["reach"] = 0
        self.chrony.rows["192.0.2.1"]["offset"] = 0.5        # nur noch eine Referenz: zählt nicht
        self.assertIsNone(self.run_for(test, 600))
        self.assertEqual(test.status()["run"]["measured"], 1)
        self.assertTrue(test.state()["active"])

    def test_new_source_during_test_is_deselected(self):
        test = self.make()
        test.start({"hours": 1})
        self.chrony.rows["192.0.2.9"] = {"mode": "^", "auth": False, "conf": False, "offset": 0.0}
        self.assertIsNone(self.run_for(test, 30))
        self.assertIn("192.0.2.9", self.chrony.effective)
        self.assertTrue(any("neue Quelle 192.0.2.9" in e[2] for e in self.events))
        selectctl.reset_for_tests()                          # auch nach Neustart von ntp-gui bekannt
        result = self.run_for(self.make(), 3700)
        self.assertEqual(result["outcome"], "done")
        self.assertEqual(self.chrony.effective, set())

    def test_new_source_not_deselectable_invalidates(self):
        test = self.make()
        test.start({"hours": 1})
        self.chrony.rows["192.0.2.9"] = {"mode": "^", "auth": False, "conf": False, "offset": 0.0}
        self.chrony.refuse = {"192.0.2.9"}
        result = self.run_for(test, 30)
        self.assertEqual(result["outcome"], "invalid")
        self.assertIn("ungültig", result["sentence"])
        self.assertEqual(self.chrony.effective, set())

    def test_gps_only_run_is_not_a_holdover_result(self):
        test = self.make()
        test.start({"hours": 1, "include_network": False})
        result = self.run_for(test, 3700)
        self.assertEqual(result["outcome"], "done")
        self.assertTrue(result["sentence"].startswith("Ohne GPS/PPS: Abweichung"), result["sentence"])
        self.assertNotIn("Die Uhr hält", result["sentence"])
        self.assertNotIn("Die Uhr hält", self.events[-1][2])


class NotifyHintTest(unittest.TestCase):
    def test_hint_reaches_channel_with_warn_minimum(self):
        router = notify.ChannelRouter({"min_level": "warn", "kinds": [], "debounce_min": 0, "resolved": True},
                                      clock=lambda: 1.0, wall=lambda: 1.0)
        # ohne Freigabe (notify fehlt/false) bleibt ein info-Ereignis unter der Mindeststufe
        self.assertEqual(router.offer({"kind": "gps", "level": "info", "title": "GNSS-Hinweis: x",
                                       "data": {"subject": "gnss", "notify": False}}), [])
        self.assertEqual(router.offer({"kind": "gps", "level": "info", "title": "irgendwas",
                                       "data": {"subject": "anders"}}), [])
        emitted = []
        guard = gnssguard.Guard(emit=lambda *a: emitted.append(a), clock=lambda: 0.0, wall=lambda: 0.0)
        for i in range(5):
            guard.detector.update({"t": i * 10.0, "sats": {f"GPS:{k}": 45.0 + (k % 3) * 0.2 for k in range(8)}})
        guard._stage_event("hinweis", {"gnss_notify": "hinweis"})
        kind, level, title, data = emitted[0]
        self.assertEqual(level, "info")
        sent = router.offer({"kind": kind, "level": level, "title": title, "data": data})
        self.assertEqual(len(sent), 1)
        done = router.offer({"kind": "gps", "level": "info", "title": "GNSS wieder unauffällig",
                             "data": {"subject": "gnss", "resolves": True}})
        self.assertTrue(done and done[0]["resolved"])
        # Die Art-Auswahl des Kanals gilt weiter.
        only_ptp = notify.ChannelRouter({"min_level": "warn", "kinds": ["ptp"], "debounce_min": 0},
                                        clock=lambda: 1.0, wall=lambda: 1.0)
        self.assertEqual(only_ptp.offer({"kind": kind, "level": level, "title": title, "data": data}), [])


if __name__ == "__main__":
    unittest.main()


# =========================================================================================
# 1.5.1: Kein Fehlalarm nach „Offset zurücksetzen“ (USB-GPS ohne PPS)
# =========================================================================================
class OffsetResetReplayTest(LockCase):
    """Nachgestellter Verlauf: GPS kalibriert (Offset 0,0526), dann setzt der Nutzer den Offset
    auf 0 zurück. Ab da liegt das GPS dauerhaft rund +51 ms neben 5 NTS-Quellen, chrony markiert
    es als Falseticker („x“). Früher: nach 5 min „GNSS-Störung“ (crit, Benachrichtigung), mit
    gnss_guard=lock sogar die Sperre. Jetzt: höchstens „Hinweis“ mit dem Rat zu kalibrieren."""

    def obs(self, t, rng, bias, state):
        # NMEA ohne PPS: einige ms Rauschen, gelegentlich Ausreißer um ± 30 ms.
        noise = rng.gauss(0, 0.004) + (rng.choice((-0.03, 0.03)) if rng.random() < 0.02 else 0.0)
        refs = [0.0002 * i + rng.gauss(0, 0.0005) for i in range(5)]
        return {"t": t, "mode": 3, "sats": None, "gps_offset": bias + noise, "gps_state": state,
                "refs": refs, "ref_kind": "nts"}

    def run_timeline(self, cfg_mode):
        guard = self.guard()
        rng = random.Random(11)
        before = dict(CFG, gnss_guard=cfg_mode, gnss_notify="stoerung", gps_offset=0.0526)
        after = dict(before, gps_offset=0.0)
        for cfg, bias, state, seconds in ((before, 0.0, "+", 3 * 3600), (after, 0.051, "x", 8 * 3600)):
            end = self.mono[0] + seconds
            while self.mono[0] < end:
                self.mono[0] += 10.0
                self.wall[0] += 10.0
                guard.tick(cfg, obs=self.obs(self.mono[0], rng, bias, state), select=self.chrony.select())
        return guard

    def test_constant_bias_after_offset_reset_is_no_alarm(self):
        guard = self.run_timeline("report")
        self.assertTrue(any("neu gelernt" in e[2] for e in self.events))
        self.assertFalse([e for e in self.events if e[1] == "crit"], self.events)
        self.assertFalse([e for e in self.events if (e[3] or {}).get("notify")])
        self.assertNotEqual(guard.stage, "stoerung")
        ft = guard.detector.signals["falseticker"]
        self.assertTrue(ft.active)
        self.assertEqual(ft.strength, "weak")
        self.assertIn("Kalibrierfehler", ft.text)
        self.assertRegex(ft.text, r"rund \+5[01] ms")
        hints = [e for e in self.events if e[2].startswith("GNSS-Hinweis")]
        self.assertTrue(hints and all(e[1] == "info" for e in hints))

    def test_constant_bias_never_locks(self):
        guard = self.run_timeline("lock")
        self.assertNotIn("GPS", self.chrony.effective)
        self.assertFalse([c for c in self.chrony.calls if c[1] == "+"])
        self.assertFalse(guard.lock_status()["locked"])

    def test_real_jump_after_relearn_still_detected(self):
        guard = self.run_timeline("report")
        rng = random.Random(12)
        cfg = dict(CFG, gnss_guard="report", gps_offset=0.0)
        end = self.mono[0] + 600
        while self.mono[0] < end:   # Spoofer zieht die Zeit um weitere 80 ms weg
            self.mono[0] += 10.0
            self.wall[0] += 10.0
            guard.tick(cfg, obs=self.obs(self.mono[0], rng, 0.131, "x"), select=self.chrony.select())
        self.assertEqual(guard.stage, "stoerung")
        self.assertTrue([e for e in self.events if e[1] == "crit"])


# =========================================================================================
class FalsetickerReviewTest(unittest.TestCase):
    """Prüfbefunde zu 1.5.1: Ausnahme „Kalibrierfehler“ nur für einen Versatz, der seit dem Start
    bzw. seit einer Änderung der GPS-Einstellungen besteht – kein Fehlalarm durch einen kleinen
    NMEA-Laufzeitsprung, aber ein langsamer Spoofer (< 10 ms/h) wird wieder erkannt."""

    @staticmethod
    def biased(t, rng, bias, state="x", ref_kind="nts", nrefs=5, pps_state=None):
        noise = rng.gauss(0, 0.004)
        refs = [0.0002 * i + rng.gauss(0, 0.0005) for i in range(nrefs)]
        obs = {"t": t, "mode": 3, "sats": None, "gps_offset": bias + noise, "gps_state": state,
               "refs": refs, "ref_kind": ref_kind}
        if pps_state is not None:
            obs["pps_state"] = pps_state
        return obs

    def run_bias(self, shift_ms, pps=False, after_reset=True, ref_kind="nts", pps_state=None, bias=0.051):
        """GPS +51 ms (Offset zurückgesetzt) und „x“; nach 2 h ein Laufzeitsprung für 15 min."""
        rng = random.Random(21)
        det = gnssguard.Detector()
        det.pps = pps
        t = 0.0
        if after_reset:     # vorher brauchbar, dann neue Einstellungen
            while t < 3 * 3600:
                det.update(self.biased(t, rng, 0.0, "+", ref_kind, pps_state=pps_state))
                t += 10.0
            det.reset_time()
        start, worst = t, "ok"
        while t < start + 2 * 3600 + 900:
            extra = shift_ms / 1000.0 if t >= start + 2 * 3600 else 0.0
            stage = det.update(self.biased(t, rng, bias + extra, "x", ref_kind, pps_state=pps_state))["stage"]
            worst = max(worst, stage, key=gnssguard.stage_rank)
            t += 10.0
        return det, worst

    def test_latency_step_during_constant_bias_is_no_alarm(self):
        for shift in (0, 8, 11, 13, 15):
            det, worst = self.run_bias(shift)
            self.assertEqual(worst, "hinweis", shift)
            self.assertFalse(det.signals["time"].active, shift)
            self.assertEqual(det.signals["falseticker"].strength, "weak", shift)

    def test_constant_bias_at_start_is_no_alarm(self):
        _det, worst = self.run_bias(0, after_reset=False)
        self.assertEqual(worst, "hinweis")

    def test_with_pps_constant_bias_is_stoerung(self):
        det, worst = self.run_bias(0, pps=True)
        self.assertEqual(worst, "stoerung")
        self.assertEqual(det.signals["falseticker"].strength, "strong")
        det, worst = self.run_bias(0, pps=True, pps_state="x")        # PPS selbst verworfen: Störung
        self.assertEqual(worst, "stoerung")

    def test_with_used_pps_nmea_latency_is_only_a_hint(self):
        """Prüfbefund 1.5.2: u-blox mit PPS, NMEA 120 ms spät – keine gegenseitige Blockade mit der Automatik."""
        for after_reset in (True, False):
            det, worst = self.run_bias(0, pps=True, pps_state="*", bias=0.120, after_reset=after_reset)
            self.assertEqual(worst, "hinweis", after_reset)
            self.assertEqual(det.signals["falseticker"].strength, "weak")
            self.assertIn("PPS", det.signals["falseticker"].text)
        det, worst = self.run_bias(0, pps=True, pps_state="+", bias=0.7)   # ≥ 0,5 s: Sekunde unsicher
        self.assertEqual(worst, "stoerung")

    def test_observation_reports_pps_state(self):
        obs = gnssguard.observation(0.0, {}, [
            {"name": "GPS", "mode": "#", "state": "x", "reach": 255, "offset": 0.12},
            {"name": "PPS", "mode": "#", "state": "*", "reach": 255, "offset": 0.00001}], {}, "GPS")
        self.assertEqual((obs["gps_state"], obs["pps_state"]), ("x", "*"))

    def test_hint_text_softened_and_nts_only(self):
        det, _ = self.run_bias(0)
        text = det.signals["falseticker"].text
        self.assertIn("Vermutlich ein Kalibrierfehler", text)
        self.assertIn("Antenne und Umgebung", text)
        self.assertNotIn("das ist ein Kalibrierfehler", text)
        self.assertRegex(text, r"rund \+5[01] ms")
        det, _ = self.run_bias(0, ref_kind="ntp")
        text = det.signals["falseticker"].text
        self.assertNotIn("Kalibrierfehler", text)
        self.assertIn("Offset kalibrieren", text)

    def test_wandering_away_from_excused_bias_is_stoerung(self):
        # In der Ausnahme: die GPS-Zeit wandert langsam (5 ms/h) vom gemessenen Abstand weg.
        rng = random.Random(22)
        det = gnssguard.Detector()
        t, worst = 0.0, "ok"
        while t < 10 * 3600:
            drift = 0.005 * max(0.0, t - 3600) / 3600
            stage = det.update(self.biased(t, rng, 0.051 + drift, "x"))["stage"]
            worst = max(worst, stage, key=gnssguard.stage_rank)
            if worst == "stoerung":
                break
            t += 10.0
        self.assertEqual(worst, "stoerung")
        self.assertLess(t, 10 * 3600)

    def test_slow_drag_below_anchor_rate_detected(self):
        # Befund: Spoofer zieht langsamer als der Anker (10 ms/h) – chrony macht das GPS ab ~20 ms „x“.
        for rate_ms_h in (5.0, 9.0):
            rng = random.Random(3)
            det = gnssguard.Detector()
            t = 0.0
            while t < 2400:
                det.update(outdoor(t, rng))
                t += 10.0
            start, found = t, None
            while t < start + 20 * 3600:
                shift = rate_ms_h / 1000.0 / 3600.0 * (t - start)
                state = "x" if shift > 0.02 else "+"
                if det.update(dict(outdoor(t, rng, time_shift=shift), gps_state=state))["stage"] == "stoerung":
                    found = shift
                    break
                t += 10.0
            self.assertIsNotNone(found, rate_ms_h)
            self.assertLess(found, 0.03, rate_ms_h)


class CalibrationHoldTest(LockCase):
    """autocal fragt gnssguard, bevor es den Offset ändert (Befund: Spoofer „wegkalibrieren“)."""

    def test_no_hold_when_quiet_or_weak_hint(self):
        guard = self.baseline(self.guard(), dict(CFG, gnss_guard="report"))
        self.assertIsNone(guard.calibration_hold(self.wall[0] - 3600))

    def test_hold_during_and_after_stoerung(self):
        cfg = dict(CFG, gnss_guard="report")
        guard = self.baseline(self.guard(), cfg)
        start = self.wall[0]
        self.feed(guard, 600, True, cfg)
        self.assertEqual(guard.stage, "stoerung")
        self.assertIn("Störung", guard.calibration_hold(start - 3600))
        self.feed(guard, 3600, False, cfg)
        self.assertEqual(guard.stage, "ok")
        # Die Störung lag im Messzeitraum → weiter nur vorschlagen …
        self.assertIn("Messzeitraum", guard.calibration_hold(start - 3600))
        # … ein Messzeitraum, der erst danach beginnt, ist frei.
        self.assertIsNone(guard.calibration_hold(self.wall[0]))
        # Uhr ging bei der Meldung 30 Tage vor und wurde zurückgestellt: kein Dauerstopp; einige Stunden zählen noch.
        self.wall[0] -= 30 * 86400
        self.assertIsNone(guard.calibration_hold(self.wall[0] - 3600))
        self.wall[0] += 30 * 86400 - 6 * 3600
        self.assertIn("Messzeitraum", guard.calibration_hold(self.wall[0] - 3600))
        self.wall[0] += 6 * 3600
        # Auch nach einem Neustart von ntp-gui (gespeichert).
        fresh = self.guard()
        self.assertIn("Messzeitraum", fresh.calibration_hold(start - 3600))

    def test_hold_while_locked(self):
        guard = self.baseline(self.guard())
        self.feed(guard, 600, True)
        self.assertTrue(guard.lock_status()["locked"])
        self.assertIsNotNone(guard.calibration_hold(self.wall[0]))


# =========================================================================================
# Zweite Prüfrunde 1.5.1: Neustart, sehr langsames Wegziehen, Sperre der Kalibrierung
# =========================================================================================
def slow_obs(t, d, state):
    return {"t": t, "gps_state": state, "gps_offset": d, "refs": [0.001, -0.001, 0.0], "ref_kind": "nts"}


def drive(det, t0, t1, shift, state, step=16.0):
    t, worst = t0, "ok"
    while t < t1:
        d = shift(t)
        worst = max(worst, det.update(slow_obs(t, d, state(d)))["stage"], key=gnssguard.stage_rank)
        t += step
    return worst


class RestartKeepsVerdictTest(unittest.TestCase):
    """Befund: Ein Neustart von ntp-gui stufte einen erkannten langsamen Spoofer zum „Kalibrierfehler“ herab."""

    RATE = 0.008 / 3600.0

    def spoofed(self):
        det = gnssguard.Detector()
        worst = drive(det, 0, 4 * 3600, lambda t: self.RATE * t if t > 1800 else 0.0, lambda d: "x" if abs(d) > 0.025 else "*")
        self.assertEqual(worst, "stoerung")
        return det

    def test_seeded_anchor_from_running_detector_keeps_stoerung(self):
        record = self.spoofed().anchor_record()
        self.assertIsNone(record["excuse"])
        self.assertGreaterEqual(record["epoch_good"], gnssguard.FALSETICKER_SETTLED_S)
        fresh = gnssguard.Detector()
        fresh.seed_time_anchor(record["value"], record["start"], record["epoch_good"], record["excuse"])
        t = 4 * 3600
        drive(fresh, t, t + 1800, lambda t: self.RATE * t, lambda d: "x" if abs(d) > 0.025 else "*")
        self.assertEqual(fresh.stage(), "stoerung")
        self.assertNotIn("Kalibrierfehler", fresh.signals["falseticker"].text)

    def test_legacy_anchor_without_epoch_counts_as_settled(self):
        anchor = self.spoofed().time_anchor
        fresh = gnssguard.Detector()
        fresh.seed_time_anchor(anchor)                 # Eintrag von vor dieser Prüfrunde: nur der Wert
        t = 4 * 3600
        drive(fresh, t, t + 1800, lambda t: self.RATE * t, lambda d: "x" if abs(d) > 0.025 else "*")
        self.assertEqual(fresh.stage(), "stoerung")

    def test_stored_excuse_survives_restart(self):
        # Fall: Offset zurückgesetzt, GPS gleichbleibend +51 ms und „x“ – nach einem Neustart
        # bleibt es beim Hinweis „vermutlich ein Kalibrierfehler“.
        det = gnssguard.Detector()
        worst = drive(det, 0, 2 * 3600, lambda t: 0.051, lambda d: "x")
        self.assertEqual(worst, "hinweis")
        record = det.anchor_record()
        self.assertAlmostEqual(record["excuse"], 0.051, delta=0.002)
        fresh = gnssguard.Detector()
        fresh.seed_time_anchor(record["value"], record["start"], record["epoch_good"], record["excuse"])
        worst = drive(fresh, 2 * 3600, 4 * 3600, lambda t: 0.051, lambda d: "x")
        self.assertEqual(worst, "hinweis")
        self.assertIn("Kalibrierfehler", fresh.signals["falseticker"].text)

    def test_no_excuse_after_stoerung_in_same_epoch(self):
        det = gnssguard.Detector()
        drive(det, 0, 3600, lambda t: 0.051, lambda d: "x")
        self.assertEqual(det.stage(), "hinweis")
        # Position springt (starkes Signal) → Störung; danach gilt die Ausnahme in diesem Abschnitt nicht mehr.
        det.signals["position"].active = True
        det.update(slow_obs(3600, 0.051, "x"))
        det.signals["position"].active = False
        self.assertIsNone(det.anchor_record()["excuse"])
        worst = drive(det, 3610, 3 * 3600, lambda t: 0.051, lambda d: "x")
        self.assertEqual(worst, "stoerung")


class SlowDragGrowingBoundTest(unittest.TestCase):
    """Befund: Ohne PPS wächst die Fehlerschranke vor einem langsamen Spoofer her, chrony meldet nie „x“,
    und der Anker wanderte mit – jetzt darf er höchstens 30 ms vom Startwert weg."""

    def test_drag_without_falseticker_detected(self):
        for rate_ms_h in (2.0, 6.0):
            with self.subTest(rate=rate_ms_h):
                rng = random.Random(4)
                det = gnssguard.Detector()
                t, found = 0.0, None
                while t < 60 * 3600:
                    shift = rate_ms_h / 1000.0 / 3600.0 * max(0.0, t - 2400)
                    if det.update(dict(outdoor(t, rng, time_shift=shift), gps_state="+"))["stage"] == "stoerung":
                        found = shift
                        break
                    t += 30.0
                self.assertIsNotNone(found, rate_ms_h)
                self.assertLess(found, 0.060, rate_ms_h)       # früher: unentdeckt bis ~500 ms
                self.assertIn("gewandert", det.signals["time"].text)

    def test_daily_swing_stays_quiet(self):
        import math
        rng = random.Random(6)
        det = gnssguard.Detector()
        t, worst = 0.0, "ok"
        while t < 72 * 3600:
            swing = 0.008 * math.sin(2 * math.pi * t / 86400)
            worst = max(worst, det.update(dict(outdoor(t, rng, time_shift=swing)))["stage"], key=gnssguard.stage_rank)
            t += 30.0
        self.assertEqual(worst, "ok")


class CalibrationHoldWarnungTest(LockCase):
    """Befund: „Warnung“ (zwei schwache Signale) erlaubte die Ein-Schritt-Korrektur."""

    def test_warnung_and_uniform_hold(self):
        cfg = dict(CFG, gnss_guard="report")
        guard = self.baseline(self.guard(), cfg)
        start = self.wall[0]
        self.assertIsNone(guard.calibration_hold(start - 3600))
        guard.detector.signals["uniform"].active = True
        self.assertIn("gleichmäßige", guard.calibration_hold(start - 3600))
        guard.detector.signals["falseticker"].active = True
        self.assertIn("Warnung", guard.calibration_hold(start - 3600))
        guard.stage = "warnung"
        guard._note_alarm()
        guard.detector.signals["uniform"].active = guard.detector.signals["falseticker"].active = False
        self.assertIn("eine Warnung", guard.calibration_hold(start - 3600))
        self.assertIsNone(guard.calibration_hold(self.wall[0] + 1))     # Messzeitraum danach: frei
        fresh = self.guard()                                           # gespeichert: gilt nach Neustart
        self.assertIn("eine Warnung", fresh.calibration_hold(start - 3600))

    def test_restart_mid_excuse_through_guard(self):
        guard = self.guard()
        rng = random.Random(11)
        cfg = dict(CFG, gnss_guard="report", gps_offset=0.0, gps_autocal="auto")
        for _ in range(int(2 * 3600 / 10)):
            self.mono[0] += 10.0
            self.wall[0] += 10.0
            guard.tick(cfg, obs=OffsetResetReplayTest.obs(None, self.mono[0], rng, 0.051, "x"), select=self.chrony.select())
        self.assertEqual(guard.stage, "hinweis")
        self.assertIn("automatische Kalibrierung", guard.detector.signals["falseticker"].text)
        fresh = self.guard()
        for _ in range(int(3600 / 10)):
            self.mono[0] += 10.0
            self.wall[0] += 10.0
            fresh.tick(cfg, obs=OffsetResetReplayTest.obs(None, self.mono[0], rng, 0.051, "x"), select=self.chrony.select())
        self.assertEqual(fresh.stage, "hinweis")
        self.assertFalse([e for e in self.events if e[1] == "crit"])


class ReceptionWithoutQualityTest(unittest.TestCase):
    """Ohne Satellitenzahl und HDOP (gpsd ohne SKY) lässt sich der Empfang nicht einstufen: Er bleibt
    „unbekannt“, und ein Positionssprung muss die längere Bestätigung durchlaufen."""

    def feed(self, extra: dict, seconds: float = 30 * 60.0) -> gnssguard.Detector:
        rng = random.Random(21)
        det = gnssguard.Detector()
        t = 0.0
        while t < seconds:
            obs = outdoor(t, rng)
            obs.pop("used", None)
            obs.pop("hdop", None)
            det.update(dict(obs, **extra))
            t += 10.0
        return det

    def test_fix_without_used_and_hdop_stays_unknown(self):
        det = self.feed({})
        self.assertEqual(det.reception, "unbekannt")
        self.assertTrue(det.strict)
        self.assertFalse(det.strict_geometry)

    def test_single_quality_value_still_classifies(self):
        self.assertEqual(self.feed({"used": 9}).reception, "normal")
        self.assertEqual(self.feed({"hdop": 1.0}).reception, "normal")
        self.assertEqual(self.feed({"used": 4}).reception, "schwach")
        self.assertEqual(self.feed({"hdop": 3.0}).reception, "schwach")

    def test_jump_without_used_and_hdop_needs_long_confirmation(self):
        det = self.feed({}, seconds=3600.0)
        self.assertTrue(det.last.get("position_learned"))
        rng = random.Random(22)
        t0 = t = 3600.0
        hit = None
        while t < t0 + 400.0:
            obs = outdoor(t, rng, pos_shift=1000.0)
            obs.pop("used", None)
            obs.pop("hdop", None)
            det.update(obs)
            if det.signals["position"].active:
                hit = t - t0
                break
            t += 10.0
        self.assertIsNotNone(hit)
        self.assertGreaterEqual(hit, gnssguard.POS_STRICT_PERSIST_S)
        self.assertLessEqual(hit, gnssguard.POS_STRICT_PERSIST_S + 30.0)

    @staticmethod
    def drive(det, t, seconds, used=None, hdop=None):
        rng = random.Random(int(t))
        end = t + seconds
        while t < end:
            obs = outdoor(t, rng)
            obs.pop("used", None)
            obs.pop("hdop", None)
            if used is not None:
                obs["used"] = used
            if hdop is not None:
                obs["hdop"] = hdop
            det.update(obs)
            t += 10.0
        return t

    def test_classification_lapses_without_quality_values(self):
        # Erst „normal“, danach über das ganze Fenster weder Satellitenzahl noch HDOP: Die alte
        # Einstufung gilt nicht weiter, der Sprung braucht wieder die längere Bestätigung.
        det = gnssguard.Detector()
        t = self.drive(det, 0.0, 1800.0, used=9, hdop=1.0)
        self.assertEqual(det.reception, "normal")
        t = self.drive(det, t, gnssguard.RECEPTION_WINDOW + 600.0)
        self.assertEqual(det.reception, "unbekannt")
        self.assertTrue(det.strict)
        self.assertFalse(det.strict_geometry)
        # Kommen die Messwerte zurück, wird erst nach der Mindestbeobachtung neu eingestuft.
        t = self.drive(det, t, 10.0, used=4, hdop=3.0)
        self.assertEqual(det.reception, "unbekannt")
        t = self.drive(det, t, gnssguard.RECEPTION_MIN_S + 60.0, used=9, hdop=1.0)
        self.assertEqual(det.reception, "normal")

    def assert_needs_min_observation(self, det, t):
        # Nach einer Strecke ohne Messwerte stuft ein einzelner Fix mit Werten nicht um; erst wenn
        # Messwerte die Mindestbeobachtung lang vorliegen, wird eingestuft.
        t = self.drive(det, t, 10.0, used=12, hdop=0.7)
        self.assertEqual(det.reception, "unbekannt")
        self.assertTrue(det.strict)
        t = self.drive(det, t, gnssguard.RECEPTION_MIN_S - 60.0, used=12, hdop=0.7)
        self.assertEqual(det.reception, "unbekannt")
        t = self.drive(det, t, 120.0, used=12, hdop=0.7)
        self.assertEqual(det.reception, "normal")

    def test_long_gap_after_lapse_needs_min_observation(self):
        det = gnssguard.Detector()
        t = self.drive(det, 0.0, 1800.0, used=9, hdop=1.0)
        t = self.drive(det, t, gnssguard.RECEPTION_WINDOW + 600.0)
        self.assertEqual(det.reception, "unbekannt")
        t = self.drive(det, t, 1800.0)
        self.assertEqual(det.reception, "unbekannt")
        self.assert_needs_min_observation(det, t)

    def test_start_without_quality_values_needs_min_observation(self):
        det = gnssguard.Detector()
        t = self.drive(det, 0.0, 7200.0)
        self.assertEqual(det.reception, "unbekannt")
        self.assert_needs_min_observation(det, t)

    def test_recovery_clock_restarts_after_gap_without_quality_values(self):
        # „schwach“, danach kurz gut, dann über 3 h ohne Messwerte: Während die schwachen Werte aus
        # dem Fenster fallen, beginnt die Erholungsuhr, ohne die volle Zeit zu erreichen. Ein guter
        # Fix nach der Lücke stuft nicht sofort hoch, die Erholung braucht wieder die volle Zeit.
        det = gnssguard.Detector()
        t = self.drive(det, 0.0, 1800.0, used=4, hdop=3.0)
        self.assertEqual(det.reception, "schwach")
        t = self.drive(det, t, 600.0, used=9, hdop=1.0)
        self.assertEqual(det.reception, "schwach")
        t = self.drive(det, t, gnssguard.RECEPTION_WINDOW + 600.0)
        self.assertEqual(det.reception, "schwach")
        t = self.drive(det, t, 10.0, used=9, hdop=1.0)
        self.assertEqual(det.reception, "schwach")
        t = self.drive(det, t, gnssguard.RECEPTION_RECOVER_S - 120.0, used=9, hdop=1.0)
        self.assertEqual(det.reception, "schwach")
        t = self.drive(det, t, 300.0, used=9, hdop=1.0)
        self.assertEqual(det.reception, "normal")


class DatelinePositionTest(unittest.TestCase):
    """Fixe beiderseits von ±180° Länge liegen nebeneinander, nicht eine Erdumrundung auseinander
    (synthetische Punkte am Äquator)."""

    EAST = (0.0, 179.99999)
    WEST = (0.0, -179.99999)

    def test_distance_across_dateline(self):
        self.assertLess(gnssguard.distance_m(self.EAST, self.WEST), 3.0)
        self.assertLess(gnssguard.distance_m(self.WEST, self.EAST), 3.0)
        self.assertLess(gnssguard.distance_m((0.0, 180.0), (0.0, -180.0)), 0.01)
        self.assertAlmostEqual(gnssguard.distance_m((0.0, 170.0), (0.0, -170.0)),
                               gnssguard.distance_m((0.0, 0.0), (0.0, 20.0)), delta=1.0)

    @staticmethod
    def fix(t: float, point: tuple[float, float]) -> dict:
        return {"t": t, "mode": 3, "used": 9, "hdop": 1.0, "pos": (point[0], point[1], 6.0)}

    def run_fixes(self, det, t, seconds, choose):
        stages = []
        end = t + seconds
        while t < end:
            stages.append(det.update(self.fix(t, choose(t)))["stage"])
            self.assertFalse(det.signals["position"].active, t)
            t += 10.0
        return t, stages

    def test_alternating_sides_learn_and_no_jump(self):
        det = gnssguard.Detector()
        t, stages = self.run_fixes(det, 0.0, 3600.0,
                                   lambda t: self.EAST if int(t // 10) % 2 else self.WEST)
        self.assertTrue(det.last.get("position_learned"))
        self.assertLess(det.last["position_deviation_m"], 3)
        t, more = self.run_fixes(det, t, 600.0, lambda _t: self.WEST)
        self.assertNotIn("stoerung", stages + more)
        self.assertLess(det.last["position_deviation_m"], 3)

    def test_reference_follows_across_dateline(self):
        # Referenz östlich gelernt, danach liegen die Fixe über Stunden westlich: Die Nachführung
        # wandert über die Datumsgrenze, nicht einmal um die Erde.
        det = gnssguard.Detector()
        t, stages = self.run_fixes(det, 0.0, 1800.0, lambda _t: self.EAST)
        self.assertTrue(det.last.get("position_learned"))
        t, more = self.run_fixes(det, t, 3 * 3600.0, lambda _t: self.WEST)
        self.assertNotIn("stoerung", stages + more)
        self.assertLess(det.last["position_deviation_m"], 3)
        self.assertLessEqual(abs(det._pos_anchor[1]), 180.0)
        self.assertGreater(abs(det._pos_anchor[1]), 179.9)
