"""Quellen-Bewertung, wenn ein Name die Adresse wechselt.

* Wechselt ein Server nach einem Neustart die Adresse und später zurück, ist das kein Ausfall: weder mit bekanntem Namen
  noch in altem Verlauf, der ihn nicht kennt.
* Echte Ausfälle fallen weiter auf: Quelle antwortet nicht, fehlt ohne Ersatz oder war unter der anderen Adresse weg.
* Pool-Mitglieder bleiben einzeln bewertet. Namen je Adresse überleben einen Neustart (source_names).
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import chrony  # noqa: E402
import history  # noqa: E402
import insights  # noqa: E402
import sourcereport  # noqa: E402
import store  # noqa: E402

NOW = 1_790_000_000
A, B, C, D = "192.0.2.1", "192.0.2.2", "198.51.100.3", "203.0.113.4"
NAME = "zeit.example.net"
STEP = 60


def net(o=0.0, s="+", **extra):
    return {"o": o, "s": s, "k": "^", "j": 1e-5, **extra}


def dead():
    return net(0.0, "?", n=1)


def buckets(hours, extra):
    """Zwei gute Netzquellen und dazu extra(Stunde): 5-Minuten-Fenster wie aus dem Verlauf."""
    hist = history.History(None)
    start = NOW - int(hours * 3600)
    for t in range(start, NOW, STEP):
        hist.add({"t": t, "offset": 1e-6, "sources": {C: net(0.0001, "*"), D: net(-0.0001), **extra((t - start) / 3600)}})
    return hist.source_buckets(start, NOW)


def swap(hour):
    """A, dann 26 von 48 Stunden B, dann wieder A. Gewechselt wird mitten in einem 5-Minuten-Fenster."""
    return {B: net()} if 12.04 <= hour < 38.04 else {A: net()}


def report(rows, names=None, pools=()):
    return sourcereport.compute(rows, 7, NOW, names=(names or {}).get, pools=set(pools))


def by_name(result):
    return {s["name"]: s for s in result["sources"]}


def hint_keys(result, *current):
    return {h["key"] for h in insights.source_report_insights(result, set(current) or None)}


class AddressChangeTest(unittest.TestCase):
    def test_wechsel_mit_bekanntem_namen(self):
        result = report(buckets(48, swap), {A: NAME, B: NAME})
        src = by_name(result)
        self.assertEqual(set(src), {A, C, D})          # eine Zeile, unter der jetzigen Adresse
        self.assertEqual(src[A]["addresses"], [A, B])
        self.assertEqual((src[A]["reach_pct"], src[A]["gaps"], src[A]["longest_gap_s"], src[A]["grade"]), (100.0, 0, 0, 1))
        self.assertAlmostEqual(src[A]["hours"], 48, delta=0.2)
        self.assertEqual(result["net_sources"], 3)
        self.assertEqual(hint_keys(result), set())

    def test_wechsel_in_altem_verlauf_ohne_namen(self):
        rows = buckets(48, swap)
        for names in ({}, {A: NAME}, {B: NAME}, {A: NAME, C: "c.example.net", D: "d.example.net"}):
            with self.subTest(names=names):
                result = report(rows, names)
                src = by_name(result)
                for name in (A, B):
                    self.assertEqual((src[name]["reach_pct"], src[name]["gaps"], src[name]["grade"]), (100.0, 0, 1), src[name])
                self.assertEqual(hint_keys(result), set())

    def test_wechsel_vor_1_14_ohne_zaehler(self):
        rows = [(b, {n: {k: v.get(k) for k in ("o", "s", "k")} for n, v in entries.items()})
                for b, entries in buckets(48, swap)]
        for names in ({}, {A: NAME, B: NAME}):
            self.assertEqual(hint_keys(report(rows, names)), set())

    def test_mehrere_wechsel(self):
        rows = buckets(48, lambda h: {(A, B, "192.0.2.9")[int(h // 5) % 3]: net()})
        for names in ({}, {A: NAME, B: NAME, "192.0.2.9": NAME}):
            result = report(rows, names)
            self.assertEqual(hint_keys(result), set())
            self.assertTrue(all(s["gaps"] == 0 for s in result["sources"]))

    def test_wechsel_erst_eben(self):
        """Endet der Verlauf im Fenster des Wechsels (oder kurz danach), gilt schon die neue Adresse."""
        old, new = {B: net(c=30, m=30)}, {A: net(c=30, m=30)}
        for tail in ([{**old, **new}], [{**new, **old}] * 2, [{**old, **new}, new]):
            rows = list(enumerate([old] * 20 + tail))
            result = report(rows, {A: NAME, B: NAME})
            self.assertEqual([(s["name"], s["reach_pct"]) for s in result["sources"]], [(A, 100.0)], tail)


class RealOutageTest(unittest.TestCase):
    def test_andere_adresse_antwortet_nicht(self):
        """Mit Namen zählt der Ausfall unter der früheren Adresse zur selben Quelle."""
        result = report(buckets(48, lambda h: {B: dead()} if B in swap(h) else swap(h)), {A: NAME, B: NAME})
        src = by_name(result)[A]
        self.assertAlmostEqual(src["reach_pct"], 100 * 22 / 48, delta=1)
        self.assertEqual(src["gaps"], 1)
        self.assertIn(f"report_reach:{A}", hint_keys(result, A, C, D))

    def test_gleiche_adresse_antwortet_nicht(self):
        rows = buckets(48, lambda h: {A: dead() if 12 <= h < 38 else net()})
        for names in ({}, {A: NAME}):
            self.assertIn(f"report_reach:{A}", hint_keys(report(rows, names)))

    def test_fehlt_ohne_ersatz(self):
        rows = buckets(48, lambda h: {} if 12 <= h < 38 else {A: net()})
        for names in ({}, {A: NAME}):
            self.assertIn(f"report_reach:{A}", hint_keys(report(rows, names)))

    def test_fremde_quelle_ist_kein_ersatz(self):
        """Eine neue Quelle mit bekanntem anderem Namen entschuldigt das Fehlen nicht."""
        rows = buckets(48, swap)
        self.assertIn(f"report_reach:{A}", hint_keys(report(rows, {A: NAME, B: "anders.example.net"})))

    def test_als_adresse_eingetragene_quelle_ist_kein_ersatz(self):
        """Eine neue Quelle, die als IP-Adresse eingetragen ist, hat keinen Namen – und ist trotzdem eine andere."""
        rows = buckets(48, lambda h: {} if h < 12 else {B: net()} if h < 38 else {A: net(), B: net()})
        rows = [(b, {**entries, **({A: net()} if i < 100 else {})}) for i, (b, entries) in enumerate(rows)]
        hist = mock.Mock(source_buckets=lambda lo, hi: rows)
        self.addCleanup(sourcereport.reset)
        for hosts, hint in (([{"type": "server", "host": NAME}, {"type": "server", "host": B}], True),
                            ([{"type": "server", "host": NAME}], False)):
            sourcereport.reset()
            with mock.patch("settings.values", return_value={"ntp_sources": hosts}):
                result = sourcereport.build(hist, 7, now=NOW, names={A: NAME}.get, pools=set())
            self.assertEqual(f"report_reach:{A}" in hint_keys(result), hint, hosts)

    def test_ausfall_vor_dem_wechsel(self):
        def extra(h):
            return {A: net() if h < 5 or h >= 40 else dead()} if not 30 <= h < 40 else {B: net()}
        result = report(buckets(48, extra))
        src = by_name(result)[A]
        self.assertAlmostEqual(src["reach_pct"], 100 * 13 / 38, delta=1)   # die 10 h unter B zählen nicht mit
        self.assertIn(f"report_reach:{A}", hint_keys(result))


class PoolTest(unittest.TestCase):
    def test_pool_mitglieder_einzeln(self):
        rows = buckets(48, swap)
        result = report(rows, {A: NAME, B: NAME}, {NAME})
        self.assertLessEqual({A, B}, set(by_name(result)))
        self.assertEqual(hint_keys(result), set())

    def test_gleichzeitig_gelistete_adressen_bleiben_getrennt(self):
        """Ein schlechtes Mitglied verschwindet nicht hinter den guten – auch wenn der Name nicht als Pool eingetragen ist."""
        rows = buckets(48, lambda h: {A: net(), B: dead() if h > 10 else net()})
        result = report(rows, {A: NAME, B: NAME})
        self.assertIn(f"report_reach:{B}", hint_keys(result))
        self.assertNotIn(f"report_reach:{A}", hint_keys(result))


class HintTest(unittest.TestCase):
    def hint(self, gaps):
        src = {"name": A, "kind": "net", "enough_data": True, "reach_pct": 40.0, "gaps": gaps}
        return insights.source_report_insights({"status": "ok", "days": 7, "net_sources": 3, "sources": [src]})[0]["text"]

    def test_einzahl(self):
        self.assertIn("(1 Lücke)", self.hint(1))
        self.assertIn("(2 Lücken)", self.hint(2))
        self.assertIn("(0 Lücken)", self.hint(0))

    def test_hinweis_auch_unter_der_neuen_adresse(self):
        """Das Zeugnis ist bis zu einer Stunde alt: Der Name läuft schon wieder unter der anderen Adresse."""
        rows = buckets(48, lambda h: {B: dead()} if B in swap(h) else swap(h))
        result = report(rows, {A: NAME, B: NAME})
        self.assertIn(f"report_reach:{A}", hint_keys(result, B, C, D))
        self.assertEqual(hint_keys(result, C, D), set())


class NamesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(store.close_all)
        self.addCleanup(sourcereport.reset)
        patch = mock.patch.object(store, "DATA_DIR", self.tmp.name)
        patch.start()
        self.addCleanup(patch.stop)
        cache = mock.patch.dict(chrony._NAME_CACHE, clear=True)
        cache.start()
        self.addCleanup(cache.stop)
        sourcereport.reset()

    @staticmethod
    def row(address, hostname=NAME, mode="^"):
        return {"name": address, "mode": mode, "hostname": hostname}

    def test_namen_ueberleben_den_neustart(self):
        sourcereport.note_names([self.row(A), self.row("PPS", mode="#"), self.row(C, None)], NOW)
        sourcereport.reset()   # wie nach einem Neustart: Speicher leer, Datenbank bleibt
        self.assertEqual(sourcereport._cached_name(A), NAME)
        self.assertIsNone(sourcereport._cached_name("PPS"))
        self.assertIsNone(sourcereport._cached_name(C))

    def test_ganzer_weg(self):
        sourcereport.note_names([self.row(A)], NOW - 90000)
        sourcereport.note_names([self.row(B)], NOW - 80000)
        sourcereport.reset()
        rows = buckets(48, swap)
        hist = mock.Mock(source_buckets=lambda lo, hi: rows)
        out = sourcereport.build(hist, 7, now=NOW, pools=set())
        src = by_name(out)
        self.assertNotIn(B, src)
        self.assertEqual((src[A]["hostname"], src[A]["group"], src[A]["reach_pct"]), (NAME, None, 100.0))

    def test_schreibt_nur_bei_aenderung_und_vergisst(self):
        sourcereport.note_names([self.row(A)], NOW)
        with mock.patch.object(store, "transaction", side_effect=AssertionError("unnötig geschrieben")):
            sourcereport.note_names([self.row(A)], NOW + 60)
        sourcereport.note_names([self.row(B)], NOW + 32 * 86400)
        self.assertIsNone(sourcereport._cached_name(A))    # älter als der Verlauf
        self.assertEqual(sourcereport._cached_name(B), NAME)

    def test_wirft_nie(self):
        with mock.patch.object(store, "migrate", side_effect=OSError("voll")):
            sourcereport.note_names([self.row(A), None, "x"], NOW)
            self.assertIsNone(sourcereport._cached_name(A))
        sourcereport.note_names(None, NOW)


if __name__ == "__main__":
    unittest.main()
