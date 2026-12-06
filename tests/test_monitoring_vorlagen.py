"""Monitoring-Vorlagen: „Uhren im Haus“ (node_exporter, windows_exporter), Board „ntp-gui Verbund“, file_sd.

* Grafana-JSON lädt (json.loads), Panels mit eindeutigen Kennungen, Beschreibung und Datenquelle als Variable.
* Jede ntpgui_*-Metrik der Boards steht wirklich in /metrics (wie tests/test_integrations.py für ntp-gui.json);
  Exporter-Metriken nur aus der dokumentierten Liste.
* Alarmregeln: Struktur ohne PyYAML (Regex) und – falls installiert – mit PyYAML; promtool, falls vorhanden.
* Ereignis-Anmerkung: nur /api/v1/events, standardmäßig aus, ohne Client-Ereignisse.
* Doku nennt nur vorhandene Endpunkte und keine echten Schlüssel.
"""

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import apiv1  # noqa: E402
import test_integrations  # noqa: E402 – full_metrics(): /metrics mit allen optionalen Metriken

UHREN = ROOT / "docs" / "grafana" / "uhren-im-haus.json"
VERBUND = ROOT / "docs" / "grafana" / "ntp-gui-verbund.json"
RULES = ROOT / "docs" / "prometheus" / "uhren-im-haus.yml"
TARGETS = ROOT / "docs" / "prometheus" / "uhren-im-haus.targets.json"
DOCS = ROOT / "docs" / "integrationen"
METRIC_RE = re.compile(r"\b(?:ntpgui|node_timex|windows_time)_[a-z0-9_]+\b")
# Metriken der Exporter, die die Vorlagen nutzen dürfen (node_exporter: timex, windows_exporter: time).
EXPORTER_METRICS = {"node_timex_sync_status", "node_timex_offset_seconds", "node_timex_maxerror_seconds",
                    "node_timex_estimated_error_seconds", "windows_time_computed_time_offset_seconds",
                    "windows_time_ntp_client_time_sources", "windows_time_ntp_round_trip_delay_seconds"}


def exprs(board: dict) -> list[str]:
    out = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("expr", "definition") and isinstance(value, str):
                    out.append(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(board)
    return out


def rule_blocks() -> list[dict]:
    """Regeln ohne YAML-Bibliothek: je „- alert:“ ein Block mit expr, for, severity, summary."""
    text = RULES.read_text(encoding="utf-8")
    blocks = re.split(r"^\s+- alert: ", text, flags=re.M)[1:]
    out = []
    for block in blocks:
        name = block.splitlines()[0].strip()
        get = lambda key: (re.search(rf"^\s+{key}:\s*(.+)$", block, re.M) or [None, None])[1]  # noqa: E731
        out.append({"alert": name, "expr": get("expr"), "for": get("for"), "severity": get("severity"),
                    "summary": get("summary"), "description": get("description")})
    return out


class BoardsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.boards = {path.name: json.loads(path.read_text(encoding="utf-8")) for path in (UHREN, VERBUND)}
        cls.metrics = test_integrations.full_metrics()
        cls.exposed = set(re.findall(r"^# TYPE (ntpgui_[a-z0-9_]+) ", cls.metrics, re.M))

    def test_load_and_shape(self):
        uids = {json.loads((ROOT / "docs/grafana/ntp-gui.json").read_text(encoding="utf-8"))["uid"]}
        for name, board in self.boards.items():
            with self.subTest(board=name):
                self.assertTrue(board["title"])
                self.assertNotIn(board["uid"], uids)
                uids.add(board["uid"])
                self.assertLessEqual(len(board["uid"]), 40)
                self.assertIsInstance(board["schemaVersion"], int)
                ids = [p["id"] for p in board["panels"]]
                self.assertEqual(len(ids), len(set(ids)))
                variables = {v["name"]: v for v in board["templating"]["list"]}
                self.assertEqual(variables["datasource"]["query"], "prometheus")
                for panel in board["panels"]:
                    self.assertLessEqual(panel["gridPos"]["x"] + panel["gridPos"]["w"], 24)
                    if panel["type"] == "row":
                        continue
                    self.assertEqual(panel["datasource"]["uid"], "${datasource}")
                    self.assertTrue(panel.get("description"), panel["title"])
                    self.assertTrue(panel["targets"], panel["title"])

    def test_metrics_exist(self):
        for name, board in self.boards.items():
            used = {m for expr in exprs(board) for m in METRIC_RE.findall(expr)}
            with self.subTest(board=name):
                own = {m for m in used if m.startswith("ntpgui_")}
                self.assertEqual(sorted(own - self.exposed), [], "Board nutzt Metriken, die /metrics nicht kennt")
                self.assertEqual(sorted(used - own - EXPORTER_METRICS), [])
        uhren = {m for expr in exprs(self.boards[UHREN.name]) for m in METRIC_RE.findall(expr)}
        self.assertTrue({"node_timex_offset_seconds", "node_timex_sync_status", "node_timex_maxerror_seconds",
                         "windows_time_computed_time_offset_seconds"} <= uhren)
        verbund = {m for expr in exprs(self.boards[VERBUND.name]) for m in METRIC_RE.findall(expr)}
        self.assertTrue({"ntpgui_up", "ntpgui_synchronised", "ntpgui_system_time_offset_seconds",
                         "ntpgui_max_error_seconds", "ntpgui_federation_peer_offset_seconds"} <= verbund)

    def test_queries_filter_by_variable(self):
        expected = {UHREN.name: ('instance=~"$linux"', 'instance=~"$windows"', 'instance=~"$ntpgui"'),
                    VERBUND.name: ('instance=~"$instance"',)}
        for name, board in self.boards.items():
            for panel in board["panels"]:
                for target in panel.get("targets", []):
                    with self.subTest(board=name, panel=panel["title"]):
                        self.assertTrue(any(f in target["expr"] for f in expected[name]), target["expr"])

    def test_no_private_labels_in_board(self):
        """Die Boards zeigen nur, was Prometheus ohnehin hat – keine erfundenen Gerätenamen oder Adressen."""
        for name, board in self.boards.items():
            text = json.dumps(board, ensure_ascii=False)
            with self.subTest(board=name):
                self.assertIsNone(re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text))
                self.assertNotIn("ntpg_", text)

    def test_events_annotation(self):
        annotations = self.boards[UHREN.name]["annotations"]["list"]
        self.assertEqual(len(annotations), 1)
        events = annotations[0]
        self.assertIs(events["enable"], False, "Anmerkungen standardmäßig aus")
        self.assertEqual(events["datasource"]["type"], "yesoreyeram-infinity-datasource")
        self.assertEqual(events["datasource"]["uid"], "${infinity}")
        target = events["target"]
        self.assertEqual(target["url"], "/api/v1/events")
        self.assertTrue(apiv1.resolve(target["url"]))
        params = {p["key"]: p["value"] for p in target["url_options"]["params"]}
        self.assertEqual(params["level"], "warn")
        self.assertEqual(params["since"], "${__from:date:seconds}")
        kinds = params["kinds"].split(",")
        self.assertNotIn("clients", kinds, "Client-Ereignisse nennen Adressen")
        self.assertNotIn("device", kinds)
        self.assertEqual(target["root_selector"], "events")
        columns = {c["selector"]: c for c in target["columns"]}
        self.assertEqual(columns["t"]["type"], "timestamp_epoch_s")
        variables = {v["name"]: v for v in self.boards[UHREN.name]["templating"]["list"]}
        self.assertEqual(variables["infinity"]["query"], "yesoreyeram-infinity-datasource")


class RulesTest(unittest.TestCase):
    def test_structure_without_yaml(self):
        blocks = rule_blocks()
        self.assertGreaterEqual(len(blocks), 6)
        names = [b["alert"] for b in blocks]
        self.assertEqual(len(names), len(set(names)))
        text = RULES.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^groups:\n  - name: uhren-im-haus\n    rules:\n")
        self.assertNotIn("\t", text)
        for block in blocks:
            with self.subTest(alert=block["alert"]):
                self.assertRegex(block["alert"], r"^Uhr[A-Za-z]+$")
                self.assertTrue(block["expr"])
                self.assertRegex(block["for"] or "", r"^\d+[smh]$")
                self.assertIn(block["severity"], {"info", "warning", "critical"})
                self.assertTrue(block["summary"] and block["description"])
                self.assertEqual(block["expr"].count("("), block["expr"].count(")"))
                used = set(METRIC_RE.findall(block["expr"]))
                self.assertEqual(sorted(used - EXPORTER_METRICS), [])
        used = {m for b in blocks for m in METRIC_RE.findall(b["expr"])}
        for needed in ("node_timex_sync_status", "node_timex_offset_seconds", "node_timex_maxerror_seconds",
                       "windows_time_computed_time_offset_seconds", "windows_time_ntp_client_time_sources"):
            self.assertIn(needed, used)

    def test_yaml_if_available(self):
        try:
            import yaml  # nur wenn installiert – keine Abhängigkeit
        except ImportError:
            self.skipTest("PyYAML nicht installiert")
        data = yaml.safe_load(RULES.read_text(encoding="utf-8"))
        rules = data["groups"][0]["rules"]
        self.assertEqual(len(rules), len(rule_blocks()))
        for rule in rules:
            with self.subTest(alert=rule["alert"]):
                self.assertEqual(set(rule), {"alert", "expr", "for", "labels", "annotations"})
                self.assertIn(rule["labels"]["severity"], {"info", "warning", "critical"})
                self.assertEqual(set(rule["annotations"]), {"summary", "description"})

    def test_promtool_if_available(self):
        promtool = shutil.which("promtool")
        if not promtool:
            self.skipTest("promtool nicht installiert")
        result = subprocess.run([promtool, "check", "rules", str(RULES)], capture_output=True, text=True,
                                timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class FileSdAndDocsTest(unittest.TestCase):
    def test_file_sd_example(self):
        groups = json.loads(TARGETS.read_text(encoding="utf-8"))
        self.assertIsInstance(groups, list)
        for group in groups:
            self.assertEqual(set(group), {"targets", "labels"})
            self.assertNotIn("job", group["labels"])
            for target in group["targets"]:
                self.assertRegex(target, r"^[a-z0-9-]+\.lan:(9100|9182)$")

    def test_docs_link_files_and_use_existing_endpoints(self):
        for name in ("uhren-im-haus.md", "monitoring.md"):
            text = (DOCS / name).read_text(encoding="utf-8")
            with self.subTest(doc=name):
                for path in re.findall(r"/api/v1/[a-z/]+", text):
                    self.assertTrue(apiv1.resolve(path) or apiv1.required_scope("GET", path) in ("check", "summary"),
                                    path)
                for link in re.findall(r"\]\(([^)#]+\.(?:md|json|yml))\)", text):
                    self.assertTrue((DOCS / link).resolve().exists(), link)
                self.assertNotRegex(text, r"ntpg_[A-Za-z0-9_-]{32}")
        monitoring = (DOCS / "monitoring.md").read_text(encoding="utf-8")
        for tool in ("Zabbix", "Checkmk", "Icinga", "Nagios", "Uptime Kuma", "HTTP agent", "check_curl",
                     "Json Query", "Keyword", "format=json"):
            self.assertIn(tool, monitoring)
        uhren = (DOCS / "uhren-im-haus.md").read_text(encoding="utf-8")
        for word in ("file_sd_configs", "node_timex_offset_seconds", "windows_time_computed_time_offset_seconds",
                     "Infinity", "JSON API", "/api/v1/events"):
            self.assertIn(word, uhren)


if __name__ == "__main__":
    unittest.main()
