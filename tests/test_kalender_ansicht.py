"""Jahreskalender im Bericht: Zeichnung und Bedienung (app/static/js/calendar.js) im echten JS-Interpreter.

Geprüft wird mit dem DOM-Ersatz aus test_frontend_states: Stufen und ihre Grenzen, Zeitraum breit und schmal, Lücken,
Symbole, Tastatur, Klick mit und ohne vorhandenen Bericht, Tabelle, beide Sprachen. Die Antwort des Servers kommt aus
daystats.payload. Die Texte stehen im Katalog unter pages.report.calendar; TEXTS ist der Wortlaut, solange sie dort
fehlen.
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
JS = STATIC / "js"
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import daystats  # noqa: E402
import store  # noqa: E402
from test_frontend_states import DOM, mod  # noqa: E402

NB = "\u00a0"

TEXTS = {
    "de": {
        "grid_label": "Jahreskalender, ein Feld je Tag",
        "legend_label": "Stufen",
        "level": {"good": "gut", "limited": "eingeschränkt", "bad": "schlecht", "none": "keine Daten"},
        "legend": {"good": "gut: mindestens 99 % synchron", "limited": "eingeschränkt: mindestens 90 %",
                   "bad": "schlecht: unter 90 %", "none": "keine Daten: weniger als die Hälfte erfasst"},
        "day": "{day}: {level}. {synced} synchron, {holdover} Freilauf, größte Abweichung {max}, "
               "Verlauf für {coverage} des Tages.",
        "day_partial": "{day}: {level}. Verlauf nur für {coverage} des Tages.",
        "day_none": "{day}: {level}.",
        "hint": "Wähle einen Tag, um seinen Bericht zu öffnen. Pfeiltasten wechseln den Tag.",
        "only_values": "{day}: Den Bericht gibt es nicht mehr, nur noch die Tageswerte.",
        "no_values": "{day}: An diesem Tag wurde nichts aufgezeichnet.",
        "empty": "Noch keine Tageswerte. Sie entstehen jeweils nach Mitternacht.",
        "table_show": "Als Tabelle zeigen",
        "col_level": "Stufe",
    },
    "en": {
        "grid_label": "Year calendar, one cell per day",
        "legend_label": "Levels",
        "level": {"good": "good", "limited": "limited", "bad": "bad", "none": "no data"},
        "legend": {"good": "good: at least 99 % synchronised", "limited": "limited: at least 90 %",
                   "bad": "bad: below 90 %", "none": "no data: less than half recorded"},
        "day": "{day}: {level}. {synced} synchronised, {holdover} holdover, largest offset {max}, "
               "history for {coverage} of the day.",
        "day_partial": "{day}: {level}. History for only {coverage} of the day.",
        "day_none": "{day}: {level}.",
        "hint": "Select a day to open its report. Arrow keys change the day.",
        "only_values": "{day}: The report is no longer available, only the values of the day.",
        "no_values": "{day}: Nothing was recorded on this day.",
        "empty": "No daily values yet. They are created after midnight.",
        "table_show": "Show as table",
        "col_level": "Level",
    },
}

# DOM-Ersatz mit Ereignissen, Fokus und closest – nur so weit, wie der Kalender sie braucht.
EVENTS = r"""
const P = Element.prototype;
P.append = function (...nodes) { for (const n of nodes) { const x = typeof n === "string" ? document.createTextNode(n) : n;
  x.parent = this; this.childNodes.push(x); } };
P.addEventListener = function (type, fn) { ((this.handlers ??= {})[type] ??= []).push(fn); };
P.closest = function (sel) { const name = sel.slice(1, -1); let n = this;
  while (n && !(n.attrs && name in n.attrs)) n = n.parent; return n || null; };
export function fire(node, type, extra = {}) {
  const event = { type, target: node, prevented: false, preventDefault() { this.prevented = true; }, ...extra };
  for (let n = node; n; n = n.parent) for (const fn of n.handlers?.[type] || []) fn(event);
  return event;
}
P.focus = function () { document.activeElement = this; fire(this, "focusin"); };
export const cls = (root, name) => withAttr(root, "class", name).filter((n) => n.attrs.class.split(" ").includes(name));
export const cells = (root) => withAttr(root, "data-day", "2");
export const cell = (root, day) => cells(root).find((n) => n.attrs["data-day"] === day);
export const stops = (root) => cells(root).filter((n) => n.attrs.tabindex === "0").map((n) => n.attrs["data-day"]);
"""


def catalogs() -> dict:
    out = {}
    for lang in ("de", "en"):
        data = json.loads((STATIC / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        data["pages"]["report"].setdefault("calendar", {})
        data["pages"]["report"]["calendar"] = {**TEXTS[lang], **data["pages"]["report"]["calendar"]}
        out[lang] = data
    return out


def flat(node, prefix=""):
    for key, value in node.items():
        if isinstance(value, dict):
            yield from flat(value, f"{prefix}{key}.")
        else:
            yield prefix + key, value


def row(day, synced=100.0, holdover=0.0, coverage=100.0, offset=0.0004):
    return {"day": day, "synced_pct": synced, "holdover_pct": holdover, "coverage_pct": coverage, "max_offset_s": offset}


def payload(today, days):
    return {"days": days, "first_day": days[0]["day"] if days else None, "today": today}


def full_year(today, count=400):
    end = datetime.date.fromisoformat(today)
    return payload(today, [row((end - datetime.timedelta(days=n)).isoformat()) for n in range(count, 0, -1)])


# Dienstag bis Montag; der 4.12. fehlt, der 5.12. ist kaum erfasst.
WEEK = payload("2026-12-08", [
    row("2026-12-01"), row("2026-12-02", 98.996, 1.5), row("2026-12-03", 89.99, 40.0, 97.5, 0.12),
    row("2026-12-05", 100.0, 0.0, 49.9), row("2026-12-06", 90.0), row("2026-12-07", 99.0)])


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class CalendarTest(unittest.TestCase):
    def run_js(self, body: str, lang: str = "de", tz: str = "UTC", **data):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM + EVENTS, encoding="utf-8")
            (Path(tmp) / "data.json").write_text(json.dumps({"catalogs": catalogs(), **data}), encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            script.write_text('import { text, withAttr, fire, cls, cells, cell, stops } from "./dom.mjs";\n'
                              'import { readFileSync } from "node:fs";\n'
                              'const D = JSON.parse(readFileSync(new URL("./data.json", import.meta.url), "utf8"));\n'
                              f"const i18n = await import({mod('i18n.js')});\n"
                              f'i18n._setCatalogs(D.catalogs, "{lang}");\n'
                              f"const cal = await import({mod('calendar.js')});\n"
                              "const out = (value) => console.log(JSON.stringify(value));\n" + body, encoding="utf-8")
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60,
                                    env={**os.environ, "TZ": tz})
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    # --- Stufen und Zeitraum ----------------------------------------------------------------------------
    def test_levels(self):
        rows = [row("x", 100), row("x", 99), row("x", 98.999), row("x", 90), row("x", 89.999), row("x", 0),
                row("x", 100, 0, 50), row("x", 100, 0, 49.99), row("x", None), row("x", 100, 0, None), None]
        self.assertEqual(self.run_js("out(D.rows.map(cal.dayLevel));", rows=rows),
                         ["good", "good", "limited", "limited", "bad", "bad", "good", "none", "none", "none", "none"])

    def test_range_starts_on_monday(self):
        out = self.run_js("""
          const days = ["2026-12-08", "2024-02-29", "2026-05-31", "2027-01-01", "2026-03-30"];
          out(days.map((d) => [cal.rangeStart(d), cal.rangeStart(d, true)]));""")
        for starts in out:
            for start in starts:
                self.assertEqual(datetime.date.fromisoformat(start).weekday(), 0, start)
        # 8.12.2025 ist ein Montag; 31. Mai minus drei Monate ist der 28. Februar.
        self.assertEqual(out[0], ["2025-12-08", "2026-09-07"])
        self.assertEqual(out[1], ["2023-02-27", "2023-11-27"])
        self.assertEqual(out[2], ["2025-05-26", "2026-02-23"])
        self.assertEqual(out[3], ["2025-12-29", "2026-09-28"])

    def test_gaps_are_no_data(self):
        view = self.run_js("out(cal.calendarDays(D.week));", week=WEEK)
        self.assertEqual((view["first"], view["last"]), ("2026-12-01", "2026-12-07"))
        self.assertEqual([d["level"] for d in view["days"]], ["good", "limited", "bad", "none", "none", "limited", "good"])
        self.assertNotIn("row", view["days"][3])

    def test_day_order_in_any_browser_zone(self):
        for tz in ("Pacific/Auckland", "America/Los_Angeles", "Europe/Berlin"):
            with self.subTest(tz=tz):
                out = self.run_js("""
                  const view = cal.calendarDays(D.year);
                  out({ n: view.days.length, unique: new Set(view.days.map((d) => d.day)).size, first: view.first,
                    text: cal.dayText(view.days.at(-1)) });""", tz=tz, year=full_year("2026-12-08"))
                self.assertEqual(out["n"], 365)
                self.assertEqual(out["unique"], 365)
                self.assertEqual(out["first"], "2025-12-08")
                self.assertTrue(out["text"].startswith("Mo., 7. Dezember 2026: gut."), out["text"])

    def test_unusable_answers_show_the_empty_text(self):
        bad = [None, {}, {"days": [], "first_day": None, "today": "2026-12-08"}, {"days": "x", "today": "2026-12-08"},
               {"days": [row("2026-12-01")], "today": "2026-02-30"}, payload("2026-12-08", [row("2026-12-08")]),
               payload("2026-12-08", [row("2027-01-01")]), {"days": [None, {}, row("1.12.2026")], "today": "2026-12-08"}]
        out = self.run_js("out(D.bad.map((d) => { const n = cal.calendarView(d); return [text(n), cells(n).length]; }));", bad=bad)
        self.assertEqual(out, [[catalogs()["de"]["pages"]["report"]["calendar"]["empty"], 0]] * len(bad))

    def test_payload_of_the_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist = types.SimpleNamespace(backend="sqlite", db_path=os.path.join(tmp, "daten.sqlite"))
            now = time.mktime((2026, 12, 8, 12, 0, 0, 0, 0, -1))
            try:
                daystats._ensure(hist.db_path)
                with store.transaction(hist.db_path) as conn:
                    conn.execute("INSERT INTO history_days VALUES('2026-12-06', 95.0, 0.0, 100.0, 0.002)")
                answer = daystats.payload(hist, now)
            finally:
                store.close_all()
        out = self.run_js("out(cells(cal.calendarView(D.answer)).map((c) => [c.attrs['data-day'], c.attrs['data-level']]));",
                          answer=answer)
        self.assertEqual(out, [["2026-12-07", "none"], ["2026-12-06", "limited"]])   # zeilenweise: Montag, dann Sonntag

    # --- Zeichnung --------------------------------------------------------------------------------------
    def test_grid(self):
        out = self.run_js("""
          const root = cal.calendarView(D.week);
          const svg = cls(root, "kalender-grid")[0];
          const by = Object.fromEntries(cells(root).map((c) => [c.attrs["data-day"], { level: c.attrs["data-level"],
            label: c.attrs["aria-label"], title: c.childNodes[0].textContent, symbol: cls(c, "kalender-symbol").map((p) => p.attrs.d) }]));
          out({ role: svg.attrs.role, rows: withAttr(svg, "role", "row").filter((n) => n.attrs.role === "row").length,
            heads: withAttr(svg, "role", "rowheader").map((n) => n.attrs["aria-label"]), by, stops: stops(root),
            before: cls(root, "kalender-before").length, legend: withAttr(root, "class", "kalender-swatch").map((s) => s.attrs["data-level"]),
            text: text(root), raw: JSON.stringify(cells(root).map((c) => c.attrs.transform)) });""", week=WEEK)
        self.assertEqual((out["role"], out["rows"]), ("grid", 7))
        self.assertEqual(out["heads"], ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"])
        by = out["by"]
        self.assertEqual(len(by), 7)
        # Jede Stufe hat ihr eigenes Symbol, gleiche Stufe gleiches Symbol.
        symbols = {level: {tuple(c["symbol"]) for c in by.values() if c["level"] == level}
                   for level in ("good", "limited", "bad", "none")}
        self.assertTrue(all(len(s) == 1 for s in symbols.values()), symbols)
        self.assertEqual(len(set().union(*symbols.values())), 4)
        self.assertEqual(out["legend"], ["good", "limited", "bad", "none"])
        self.assertEqual(out["stops"], ["2026-12-07"])          # genau ein Tabstopp, zuerst gestern
        self.assertEqual(out["before"], 358)                    # 8.12.2025 bis 30.11.2026
        self.assertTrue(all(c["label"] == c["title"] for c in by.values()))
        # Abgerundet: 98,996 % darf nicht als 99 % dastehen, wenn das Feld „eingeschränkt“ zeigt.
        self.assertEqual(by["2026-12-02"]["label"], f"Mi., 2. Dezember 2026: eingeschränkt. 98,9{NB}% synchron, "
                         f"1,5{NB}% Freilauf, größte Abweichung 400 µs, Verlauf für 100{NB}% des Tages.")
        self.assertEqual(by["2026-12-04"]["label"], "Fr., 4. Dezember 2026: keine Daten.")
        self.assertEqual(by["2026-12-05"]["label"], f"Sa., 5. Dezember 2026: keine Daten. Verlauf nur für 49,9{NB}% des Tages.")
        self.assertNotIn("pages.report", out["text"])
        self.assertNotIn("NaN", out["raw"])

    def test_year_and_quarter(self):
        out = self.run_js("""
          const info = (opts) => { const root = cal.calendarView(D.year, opts); const svg = cls(root, "kalender-grid")[0];
            const right = Number(svg.attrs.viewBox.split(" ")[2]);
            const over = cells(root).filter((c) => { const m = c.attrs.transform.match(/translate\\((\\S+) \\S+\\) scale\\((\\S+)\\)/);
              return Number(m[1]) + 10 * Number(m[2]) > right; }).length;
            const months = cls(root, "kalender-axis").filter((n) => !n.attrs.role).map((n) => [Number(n.attrs.x), n.textContent]);
            return { n: cells(root).length, range: svg.attrs["data-range"], right, over, months }; };
          const wide = info({}); window.innerWidth = 390;
          out({ wide, narrow: info({}), forced: info({ narrow: false }).n });""", year=full_year("2026-12-08"))
        self.assertEqual((out["wide"]["n"], out["wide"]["range"], out["wide"]["over"]), (365, "year", 0))
        self.assertEqual((out["narrow"]["n"], out["narrow"]["range"], out["narrow"]["over"]), (92, "quarter", 0))
        self.assertEqual(out["forced"], 365)
        self.assertLess(out["narrow"]["right"], 350)
        for part in (out["wide"], out["narrow"]):
            xs = [x for x, _name in part["months"]]
            self.assertTrue(all(b - a >= 30 for a, b in zip(xs, xs[1:])), xs)
            self.assertLessEqual(xs[-1] + 22, part["right"])
        self.assertEqual([m for _x, m in out["narrow"]["months"]], ["Sep", "Okt", "Nov", "Dez"])

    # --- Bedienung --------------------------------------------------------------------------------------
    def test_move(self):
        out = self.run_js("""
          const go = (day, key) => cal.moveDay(day, key, "2026-11-10", "2026-12-07");
          out({ arrows: ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].map((k) => go("2026-11-20", k)),
            edge: [go("2026-11-12", "ArrowLeft"), go("2026-12-07", "ArrowDown"), go("2026-11-12", "PageUp"), go("2026-11-20", "PageDown")],
            ends: [go("2026-11-20", "Home"), go("2026-11-20", "End")], other: [go("2026-11-20", "a"), go("2026-11-20", "Tab")] });""")
        self.assertEqual(out["arrows"], ["2026-11-19", "2026-11-21", "2026-11-13", "2026-11-27"])
        self.assertEqual(out["edge"], ["2026-11-12", "2026-12-07", "2026-11-10", "2026-12-07"])
        self.assertEqual(out["ends"], ["2026-11-10", "2026-12-07"])
        self.assertEqual(out["other"], [None, None])

    def test_keyboard(self):
        out = self.run_js("""
          const opened = []; const state = {};
          const root = cal.calendarView(D.week, { onDay: (d) => opened.push(d), state });
          cell(root, "2026-12-07").focus();
          const log = [];
          const press = (key, extra) => { const e = fire(document.activeElement, "keydown", { key, ...extra });
            log.push([key, document.activeElement.attrs["data-day"], e.prevented, stops(root)]); };
          press("ArrowUp"); press("ArrowUp"); press("Home"); press("ArrowDown"); press("ArrowLeft", { altKey: true }); press("Tab");
          press("Enter"); press(" ");
          const again = cal.calendarView(D.week, { state });
          out({ log, opened, detail: text(cls(root, "kalender-detail")), state, again: stops(again),
            keys: cells(root).map((c) => c.attrs["data-focus-key"]).length === new Set(cells(root).map((c) => c.attrs["data-focus-key"])).size });
        """, week=WEEK)
        self.assertEqual([entry[1] for entry in out["log"]],
                         ["2026-12-06", "2026-12-05", "2026-12-01", "2026-12-02", "2026-12-02", "2026-12-02", "2026-12-02", "2026-12-02"])
        self.assertEqual([entry[2] for entry in out["log"]], [True, True, True, True, False, False, True, True])
        self.assertTrue(all(entry[3] == [entry[1]] for entry in out["log"]), "immer genau ein Tabstopp")
        self.assertEqual(out["opened"], ["2026-12-02", "2026-12-02"])
        self.assertIn("2. Dezember 2026: eingeschränkt", out["detail"])
        self.assertEqual(out["again"], ["2026-12-02"])          # überlebt das Neuzeichnen
        self.assertTrue(out["keys"])

    def test_click(self):
        out = self.run_js("""
          const opened = [];
          const root = cal.calendarView(D.week, { onDay: (d) => opened.push(d), hasReport: (d) => d >= "2026-12-03", current: "2026-12-06" });
          const status = () => text(cls(root, "kalender-status")); const detail = () => text(cls(root, "kalender-detail"));
          const click = (day) => { fire(cls(cell(root, day), "kalender-field")[0], "click"); return [opened.length, status(), detail()]; };
          // Ein focusin-Empfänger am SVG machte es in Chromium zu einem zweiten Tabstopp.
          const direct = Object.keys(cls(root, "kalender-grid")[0].handlers || {});
          const start = stops(root); const res = { old: click("2026-12-02"), gap: click("2026-12-04"), report: click("2026-12-03") };
          const svg = cls(root, "kalender-grid")[0];
          fire(cell(root, "2026-12-01"), "pointerover"); const over = detail();
          fire(cell(root, "2026-12-04"), "click"); cell(root, "2026-12-03").focus(); const cleared = status();
          fire(cls(root, "kalender-board")[0], "pointerleave"); const left = detail();
          fire(svg, "click");
          const plain = cal.calendarView(D.week); fire(cell(plain, "2026-12-07"), "click");
          out({ ...res, direct, cleared, opened, start, over, left, current: withAttr(root, "aria-current", "date").map((c) => c.attrs["data-day"]) });
        """, week=WEEK)
        self.assertEqual(out["direct"], [])
        self.assertEqual(out["start"], ["2026-12-06"])
        self.assertEqual(out["current"], ["2026-12-06"])
        self.assertEqual(out["old"][0], 0)
        self.assertIn("nur noch die Tageswerte", out["old"][1])
        self.assertIn(f"98,9{NB}% synchron", out["old"][2])
        self.assertEqual(out["gap"][0], 0)
        self.assertIn("nichts aufgezeichnet", out["gap"][1])
        self.assertEqual(out["report"][:2], [1, ""])
        self.assertEqual(out["opened"], ["2026-12-03"])
        self.assertEqual(out["cleared"], "", "Hinweis galt dem vorigen Tag")
        self.assertIn("1. Dezember", out["over"])
        self.assertIn("3. Dezember", out["left"])

    def test_table(self):
        out = self.run_js("""
          const state = {};
          const read = (root) => withAttr(root, "class", "bericht-table").map((t) => t.childNodes[1].childNodes
            .map((r) => r.childNodes.map((c) => c.textContent)));
          const root = cal.calendarView(D.week, { state }); const box = cls(root, "kalender-details")[0];
          const closed = read(root).length;
          box.open = true; fire(box, "toggle"); fire(box, "toggle");
          const year = cal.calendarView(D.year, { narrow: true, state });
          out({ closed, tables: read(root), again: read(year)[0].length, head: text(root) });""",
                          week=WEEK, year=full_year("2026-12-08"))
        self.assertEqual(out["closed"], 0)
        self.assertEqual(len(out["tables"]), 1)
        rows = out["tables"][0]
        self.assertEqual([r[0] for r in rows], [f"0{n}.12.2026" for n in range(7, 0, -1)])   # neuester Tag zuerst
        self.assertEqual(rows[3], ["04.12.2026", "keine Daten", "–", "–", "–", "–"])
        self.assertEqual(rows[4], ["03.12.2026", "schlecht", f"89,9{NB}%", f"40{NB}%", f"97,5{NB}%", "120 ms"])
        self.assertEqual(out["again"], 365, "auch schmal das ganze Jahr, und offen geblieben")

    def test_english(self):
        out = self.run_js("""
          const root = cal.calendarView(D.week, { state: { calendarTable: true } });
          out({ label: cell(root, "2026-12-02").attrs["aria-label"], text: text(root) });""", lang="en", week=WEEK)
        self.assertRegex(out["label"], rf"^Wed,? 2 December 2026: limited\. 98\.9{NB}% synchronised, ")
        for word in ("Synchron ", "Freilauf", "schlecht", "Tag ", "pages.report"):
            self.assertNotIn(word, out["text"])


class TextTest(unittest.TestCase):
    """Schlüssel unter pages.report.calendar: Der allgemeine Test in test_i18n erkennt sie nicht, weil sie im Code
    zusammengesetzt werden."""

    def test_every_key_has_a_text(self):
        source = (JS / "calendar.js").read_text(encoding="utf-8")
        calls = " ".join(re.findall(r"\btr\(([^`]*?)[,)]", source))   # auch tr(row ? "a" : "b", …)
        used = set(re.findall(r'"(\w+)"', calls))
        used |= {f"{group}.{level}" for group in ("level", "legend") for level in ("good", "limited", "bad", "none")}
        for lang, data in catalogs().items():
            with self.subTest(lang=lang):
                keys = dict(flat(data["pages"]["report"]["calendar"]))
                self.assertEqual(sorted(used - set(keys)), [])
                self.assertEqual(sorted(set(dict(flat(TEXTS[lang]))) - used), [], "Text ohne Verwendung")

    def test_same_placeholders(self):
        texts = {lang: dict(flat(data["pages"]["report"]["calendar"])) for lang, data in catalogs().items()}
        self.assertEqual(set(texts["de"]), set(texts["en"]))
        for key, text in texts["de"].items():
            with self.subTest(key=key):
                self.assertEqual(sorted(re.findall(r"\{\w+\}", text)), sorted(re.findall(r"\{\w+\}", texts["en"][key])))


if __name__ == "__main__":
    unittest.main()
