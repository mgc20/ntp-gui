"""Ehrlicher Zustand (1.13): Die Vorprüfung des Holdover-Tests unterscheidet Fehlerklassen der
chronyc-Abfrage – Zeitüberschreitung, Befehl unbekannt/nicht unterstützt, chronyd nicht erreichbar.
„chronyd antwortet nicht“ steht nur da, wenn auch der globale Zustand chronyd als nicht erreichbar führt.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import chrony  # noqa: E402
import holdover  # noqa: E402
import providers  # noqa: E402
import selectctl  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
from test_gnssguard import FakeChrony  # noqa: E402

UNREACHABLE = "chronyd antwortet nicht."


class FehlerklasseTest(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(chrony.classify_error("timeout", ""), "timeout")
        self.assertEqual(chrony.classify_error("missing", ""), "unreachable")
        self.assertEqual(chrony.classify_error("failed", "506 Cannot talk to daemon"), "unreachable")
        self.assertEqual(chrony.classify_error("failed", "Unrecognized command"), "unsupported")
        self.assertEqual(chrony.classify_error("failed", "502 Invalid command"), "unsupported")
        self.assertEqual(chrony.classify_error("failed", "503 No such source"), "failed")
        self.assertEqual(chrony.classify_error("replay", "chronyc -c selectdata: timeout (aufgezeichnet)"), "timeout")
        self.assertEqual(chrony.classify_error(None, None), "failed")

    def test_run_carries_kind(self):
        def boom(kind, args, timeout):
            raise providers.ProviderError("chronyc -c selectdata failed", reason="failed", returncode=1,
                                          stderr="Unrecognized command\n")
        with mock.patch.object(providers, "run", boom):
            with self.assertRaises(chrony.ChronyError) as caught:
                chrony.run("-c", "selectdata")
            self.assertEqual(caught.exception.kind, "unsupported")
            self.assertEqual(chrony.selectdata_query(), ([], "unsupported"))
            self.assertEqual(chrony.selectdata(), [])          # alter Vertrag unverändert

    def test_query_ok(self):
        line = "N,192.0.2.1,N,-----,-----,10,1.0,-0.001,0.001,N"
        with mock.patch.object(providers, "run", lambda kind, args, timeout: line + "\n"):
            rows, error = chrony.selectdata_query()
        self.assertIsNone(error)
        self.assertEqual(len(rows), 1)

    def test_timeout(self):
        def slow(kind, args, timeout):
            raise providers.ProviderError("chronyc -c selectdata timed out", reason="timeout")
        with mock.patch.object(providers, "run", slow):
            self.assertEqual(chrony.selectdata_query(), ([], "timeout"))


class VorpruefungTest(unittest.TestCase):
    def setUp(self):
        self.test = holdover.HoldoverTest(emit=lambda *a: None, wall=lambda: 1_800_000_000.0,
                                          hold=lambda until: None, mono=lambda: 100.0)
        self.sources = [{"name": f"192.0.2.{i}", "mode": "^", "state": "+", "reach": 255, "offset": 0.0001}
                        for i in range(1, 4)]

    def test_select_scheitert_bei_laufendem_chronyd(self):
        for error, cause in (("timeout", "timeout"), ("unsupported", "unsupported"),
                             ("unreachable", "failed"), ("failed", "failed")):
            with self.subTest(error=error):
                check = self.test.check({}, self.sources, select_error=error, chronyd_running=True)
                self.assertFalse(check["ok"])
                self.assertEqual(check["cause"], cause)
                self.assertNotEqual(check["reason"], UNREACHABLE)
                self.assertNotIn("antwortet nicht", check["reason"])

    def test_chronyd_wirklich_weg(self):
        for error in (None, "timeout", "unreachable", "unsupported"):
            with self.subTest(error=error):
                check = self.test.check({}, [], select_error=error, chronyd_running=False)
                self.assertEqual(check["cause"], "unreachable")
                self.assertEqual(check["reason"], UNREACHABLE)

    def test_leer_ohne_fehler(self):
        self.assertEqual(self.test.check({}, [], chronyd_running=True)["cause"], "no_sources")
        # Ohne Angabe zum globalen Zustand wie bisher (alte Aufrufer, Attrappen).
        self.assertEqual(self.test.check({}, [])["reason"], UNREACHABLE)
        self.assertEqual(self.test.check({}, [], select_error="unreachable")["cause"], "unreachable")

    def test_leere_auswahl_bei_vorhandenen_quellen(self):
        # selectdata leer ohne Fehlerklasse, chronyc sources führt aber Quellen: kein „keine Zeitquellen“.
        for running in (True, None):
            with self.subTest(running=running):
                check = self.test.check({}, self.sources, chronyd_running=running)
                self.assertFalse(check["ok"])
                self.assertEqual(check["cause"], "empty_select")
                self.assertNotIn("keine Zeitquellen", check["reason"])
                self.assertNotIn("antwortet nicht", check["reason"])
                self.assertIn("3", check["reason"])
                self.assertEqual(check["sources"], 3)
        self.assertEqual(holdover.select_cause(None, True, 0), "no_sources")
        self.assertEqual(holdover.select_cause(None, True, 2), "empty_select")
        self.assertEqual(holdover.select_cause("unsupported", True, 2), "unsupported")
        self.assertEqual(holdover.select_cause(None, False, 2), "unreachable")

    def test_globaler_zustand_nur_wenn_noetig(self):
        calls = []

        def probe():
            calls.append(1)
            return True
        with mock.patch.object(holdover, "chronyd_running", probe):
            self.assertIsNone(holdover.running_for({"a": {}}, None, []))
            self.assertTrue(holdover.running_for({}, None, self.sources))
            self.assertIsNone(holdover.running_for({}, "timeout", []))
            self.assertEqual(calls, [])
            self.assertTrue(holdover.running_for({}, None, []))
            self.assertEqual(calls, [1])

    def test_ok_hat_keine_klasse(self):
        select = {s["name"]: {"name": s["name"]} for s in self.sources}
        check = self.test.check(select, self.sources, select_error=None, chronyd_running=True)
        self.assertTrue(check["ok"])
        self.assertIsNone(check["cause"])


class FailingSelect(FakeChrony):
    """selectdata scheitert mit einer Fehlerklasse; sources antwortet weiter (chronyd läuft)."""

    def __init__(self, kind, down=False):
        super().__init__(gps=True, network=3)
        self.kind = kind
        self.down = down

    def selectdata_status(self):
        return [], self.kind

    def sources(self):
        # chronyd wirklich weg: dann liefert auch chronyc sources nichts.
        return [] if self.down else super().sources()


class ApiStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = settings.DATA_DIR
        settings.DATA_DIR = os.path.join(self.tmp, "data")
        selectctl.reset_for_tests()
        self.test = holdover.HoldoverTest(emit=lambda *a: None, wall=lambda: 1_800_000_000.0,
                                          hold=lambda until: None, mono=lambda: 100.0)
        patcher = mock.patch.object(holdover, "TEST", self.test)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        selectctl.reset_for_tests()
        store.close_all()
        settings.DATA_DIR = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def status(self, kind, running):
        restore = selectctl.set_port(FailingSelect(kind, down=running is False))
        self.addCleanup(restore)
        with mock.patch.object(holdover, "chronyd_running", lambda: running):
            return holdover.api_status()

    def test_timeout_bei_laufendem_chronyd(self):
        check = self.status("timeout", True)["check"]
        self.assertEqual(check["cause"], "timeout")
        self.assertNotIn("antwortet nicht", check["reason"])

    def test_unbekannt_bei_laufendem_chronyd(self):
        check = self.status("unsupported", True)["check"]
        self.assertEqual(check["cause"], "unsupported")
        self.assertIn("4.3", check["reason"])

    def test_nicht_erreichbar_nur_mit_globalem_zustand(self):
        self.assertEqual(self.status("unreachable", True)["check"]["cause"], "failed")
        self.assertEqual(self.status("unreachable", False)["check"]["reason"], UNREACHABLE)

    def test_start_nennt_die_klasse(self):
        restore = selectctl.set_port(FailingSelect("timeout"))
        self.addCleanup(restore)
        self.test.busy = lambda: ""
        self.test.settle = lambda: None
        with mock.patch.object(holdover, "chronyd_running", lambda: True):
            with self.assertRaises(holdover.HoldoverError) as caught:
                self.test.start({"action": "start", "hours": 1, "include_network": True, "limit_ms": 10})
        self.assertNotIn("antwortet nicht", str(caught.exception))
        self.assertIn("nicht rechtzeitig", str(caught.exception))
        self.assertEqual(caught.exception.kind, "timeout")                       # → Code CHRONY_TIMEOUT
        self.assertEqual(chrony.error_code(caught.exception.kind), "CHRONY_TIMEOUT")

    def test_start_bei_chronyd_ausfall_traegt_die_klasse(self):
        restore = selectctl.set_port(FailingSelect("unreachable", down=True))
        self.addCleanup(restore)
        self.test.busy = lambda: ""
        self.test.settle = lambda: None
        with mock.patch.object(holdover, "chronyd_running", lambda: False):
            with self.assertRaises(holdover.HoldoverError) as caught:
                self.test.start({"action": "start", "hours": 1, "include_network": True, "limit_ms": 10})
        self.assertEqual(str(caught.exception), UNREACHABLE)
        self.assertEqual(chrony.error_code(caught.exception.kind), "CHRONY_UNREACHABLE")

    def test_fehler_ohne_chronyd_bezug_ohne_klasse(self):
        restore = selectctl.set_port(FailingSelect(None))
        self.addCleanup(restore)
        self.test.busy = lambda: ""
        self.test.settle = lambda: None
        with self.assertRaises(holdover.HoldoverError) as caught:
            self.test.start({"action": "start", "hours": 1, "include_network": True, "limit_ms": 10})
        self.assertIsNone(caught.exception.kind)                                  # leere Auswahl → CONFLICT
        with self.assertRaises(holdover.HoldoverError) as caught:
            self.test.start({"action": "start", "hours": "x"})
        self.assertIsNone(caught.exception.kind)

    def test_selectopts_traegt_die_klasse(self):
        port = selectctl.ChronyPort()
        with mock.patch.object(chrony, "run", side_effect=chrony.ChronyError("Timeout", kind="timeout")):
            with self.assertRaises(selectctl.SelectError) as caught:
                port.selectopts("192.0.2.1", "+")
        self.assertEqual(caught.exception.kind, "timeout")

    def test_leere_auswahl_ohne_klasse_bei_quellen(self):
        restore = selectctl.set_port(FailingSelect(None))
        self.addCleanup(restore)

        def never():
            raise AssertionError("tracking nicht nötig – chronyc sources lieferte Quellen")
        with mock.patch.object(holdover, "chronyd_running", never):
            check = holdover.api_status()["check"]
        self.assertEqual(check["cause"], "empty_select")
        self.assertNotIn("keine Zeitquellen", check["reason"])

    def test_alte_attrappe_ohne_klasse(self):
        restore = selectctl.set_port(FakeChrony(gps=True, network=3))
        self.addCleanup(restore)
        status = holdover.api_status()
        self.assertTrue(status["check"]["ok"])


if __name__ == "__main__":
    unittest.main()
