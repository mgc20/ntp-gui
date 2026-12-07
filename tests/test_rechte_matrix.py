"""Enge Schlüsselrechte (clock, summary, check, backup) über alle Routen.

Statt handverlesener Pfade: jeder Eintrag in apiv1.ENDPOINTS (v1- und bisheriger Pfad) und jeder in server.py
geroutete Pfad, jeweils mit allen Methoden. Für jedes enge Recht gilt: _scope_ok ist genau dann wahr, wenn der
Pfad genau dieses Recht verlangt (apiv1.required_scope). Dazu ist festgeschrieben, welche Endpunkte ein enges
Recht verlangen – ein neuer Endpunkt mit einem engen Recht (oder ein Eintrag, der es verliert) fällt so auf.
"""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import apikeys  # noqa: E402
import apiv1  # noqa: E402
import server  # noqa: E402

NARROW = ("clock", "summary", "check", "backup")
METHODS = ("GET", "HEAD", "POST", "PUT", "DELETE")
# Endpunkte, die ein enges Recht verlangen (Methode, v1-Pfad). Änderungen hier nur mit Bedacht.
EXPECTED_NARROW = {
    ("POST", "/clock/signal"): "clock",
    ("GET", "/summary"): "summary",
    ("GET", "/check"): "check",
    ("GET", "/backup"): "backup",
    ("GET", "/backup/list"): "backup",
}
SERVER_SOURCE = (Path(__file__).resolve().parents[1] / "app" / "server.py").read_text(encoding="utf-8")


def server_paths() -> set[str]:
    """Pfade, die server.py per path == "…", path in (…) oder path.startswith("…") routet."""
    paths = set(re.findall(r'path == "(/[^"\s]{0,200})"', SERVER_SOURCE))
    for group in re.findall(r"path in \(([^)]{0,2000})\)", SERVER_SOURCE):
        paths.update(re.findall(r'"(/[^"\s]{0,200})"', group))
    for prefix in re.findall(r'path\.startswith\("(/[^"\s]{0,200})"\)', SERVER_SOURCE):
        paths.add(prefix.rstrip("/") + "/x")
    return paths


def all_paths() -> set[str]:
    paths = server_paths()
    for entry in apiv1.ENDPOINTS:
        paths.add(apiv1.PREFIX + entry["path"])
        if entry["legacy"]:
            paths.add(entry["legacy"])
    paths.add(apiv1.PREFIX)
    paths.add(apiv1.PREFIX + "/unbekannt")
    return paths


class NarrowScopeMatrixTest(unittest.TestCase):
    def setUp(self):
        self.handler = server.Handler.__new__(server.Handler)

    def test_route_collection_is_complete_enough(self):
        # Schutz vor einem stillen Leerlauf der Sammlung (anderer Codestil in server.py).
        self.assertGreaterEqual(len(server_paths()), 80)
        self.assertGreaterEqual(len(apiv1.ENDPOINTS), 90)
        for path in ("/api/backup", "/api/backup/list", "/metrics", "/api/settings", "/api/restore/apply"):
            self.assertIn(path, all_paths())

    def test_narrow_scopes_known(self):
        self.assertEqual(set(server.NARROW_SCOPES), set(NARROW))
        for scope in NARROW:
            self.assertIn(scope, apikeys.SCOPES)

    def test_endpoints_with_narrow_scope_are_pinned(self):
        found = {(entry["method"], entry["path"]): entry["scope"] for entry in apiv1.ENDPOINTS
                 if entry["scope"] in NARROW}
        self.assertEqual(found, EXPECTED_NARROW)
        for (method, path), scope in EXPECTED_NARROW.items():
            # Nur lesende Methoden für check, summary und backup; nie ein POST außer dem On-Air-Signal.
            self.assertEqual(method, "POST" if scope == "clock" else "GET", path)

    def test_narrow_key_allowed_exactly_where_required(self):
        mismatches = []
        for path in sorted(all_paths()):
            for method in METHODS:
                needed = apiv1.required_scope(method, path)
                for scope in NARROW:
                    ok = self.handler._scope_ok({"kind": "key", "scope": scope}, method, path)
                    if ok != (needed == scope):
                        mismatches.append((scope, method, path, needed, ok))
        self.assertEqual(mismatches, [])

    def test_narrow_endpoints_only_for_their_scope_and_wider_ones(self):
        # Umgekehrt: Ein enger Endpunkt öffnet sich keinem anderen engen Recht; read/admin wie in NARROW_SCOPES.
        for (method, path), scope in EXPECTED_NARROW.items():
            entry = next(e for e in apiv1.ENDPOINTS if e["method"] == method and e["path"] == path)
            for variant in filter(None, (apiv1.PREFIX + path, entry["legacy"])):
                for other in apikeys.SCOPES:
                    with self.subTest(path=variant, scope=other):
                        ok = self.handler._scope_ok({"kind": "key", "scope": other}, method, variant)
                        self.assertEqual(ok, other in server.NARROW_SCOPES[scope])

    def test_session_paths_never_with_a_key(self):
        for path in sorted(all_paths()):
            for method in METHODS:
                if apiv1.required_scope(method, path) != "session":
                    continue
                for scope in apikeys.SCOPES:
                    with self.subTest(path=path, method=method, scope=scope):
                        self.assertFalse(self.handler._scope_ok({"kind": "key", "scope": scope}, method, path))


if __name__ == "__main__":
    unittest.main()
