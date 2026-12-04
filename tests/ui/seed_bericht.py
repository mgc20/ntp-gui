#!/usr/bin/env python3
"""Verlauf und Ereignisse für den Wochen-/Monatsbericht (1.15): Messpunkte im Abstand von STEP Sekunden in
<Datenordner>/ntp-gui.db, wie sie server.collect_sample schreibt, samt 5-Minuten-Verdichtung, dazu Ereignisse.
Genutzt vom Rundgang (bericht.sh) und von tests/test_bericht.py (Replay).

Ablauf (reproduzierbar, Zufall mit festem Startwert):
  * GPS als Referenzuhr meist ausgewählt, Offset um wenige µs, gelegentlich Ausreißer bis einige ms,
  * jeden fünften Tag zwei Stunden Holdover (keine Quelle ausgewählt, Offset driftet langsam weg),
  * jeden siebten Tag eine Stunde GPS ohne Fix (Modus 1) – dann folgt chrony einer Netzquelle,
  * eine Netzquelle (203.0.113.9) jede Nacht drei Stunden ohne Antwort,
  * Clients 3 bis 12, PTP-Offset um 20 ns,
  * Ereignisse: Neustart, GPS-Fix verloren/wieder da, Quellenwechsel, ein Client-Alarm mit Adresse im Titel.
Beispieladressen nur aus RFC 5737.

Aufruf: python3 tests/ui/seed_bericht.py <Datenordner> [Tage]
"""
import json
import math
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "app"))

import history  # noqa: E402
import store  # noqa: E402

STEP = 60


def phase(t: int, start: int) -> dict:
    """Zustand zum Zeitpunkt t: holdover, gps_lost, net_down (Netzquelle nachts aus)."""
    day = (t - start) // 86400
    hour = (t // 3600) % 24
    return {"holdover": day % 5 == 3 and 10 <= hour < 12,
            "gps_lost": day % 7 == 5 and 14 <= hour < 15,
            "net_down": 1 <= hour < 4}


def samples(days: float, now: int, step: int = STEP, seed: int = 15) -> list[dict]:
    rnd = random.Random(seed)
    out = []
    start = now - int(days * 86400)
    start -= start % step
    drift = 0.0
    for t in range(start, now - step, step):
        ph = phase(t, start)
        if ph["holdover"]:
            drift += 2e-6 * step / 60
            offset = drift
        else:
            drift = 0.0
            offset = rnd.gauss(0, 3e-6)
            if rnd.random() < 0.004:
                offset = rnd.choice((-1, 1)) * rnd.uniform(0.002, 0.008)   # seltener Ausreißer bis 8 ms
        gps_ok = not ph["gps_lost"]
        sources = {
            "GPS": {"o": rnd.gauss(0, 2e-6), "s": "*" if gps_ok and not ph["holdover"] else ("?" if not gps_ok else "x"),
                    "k": "#", "j": 1e-6, **({} if gps_ok else {"n": 1})},
            "PPS": {"o": rnd.gauss(0, 5e-7), "s": "-" if gps_ok else "?", "k": "#", "j": 3e-7, **({} if gps_ok else {"n": 1})},
            "192.0.2.1": {"o": rnd.gauss(0.00012, 8e-5), "s": "*" if not gps_ok and not ph["holdover"] else "+",
                          "k": "^", "j": 5e-5},
            "203.0.113.9": ({"o": 0.0, "s": "?", "k": "^", "j": 0.0, "n": 1} if ph["net_down"]
                            else {"o": rnd.gauss(-0.0002, 1e-4), "s": "-", "k": "^", "j": 9e-5}),
        }
        if ph["holdover"]:
            for values in sources.values():
                if values.get("s") == "*":
                    values["s"] = "-"
        hour = (t // 3600) % 24
        out.append({
            "t": t, "offset": offset, "rms": 3e-6, "freq": -3.2 + 0.05 * math.sin(t / 43200), "skew": 0.01,
            "root_delay": 1e-5 if gps_ok else 0.012, "root_dispersion": 3e-5 + (drift * 2 if ph["holdover"] else 0),
            "stratum": 1 if gps_ok else 2, "served": t - start, "clients": 3 + (hour * 7 + (t // 86400)) % 10,
            "sources": sources,
            "gps": {"used": 9, "seen": 14, "hdop": 0.8, "snr": 34.0, "mode": 3 if gps_ok else 1, "cn4": 41.0},
            "ptp": {"offset_ns": rnd.gauss(20, 8), "delay_ns": 800, "freq_ppb": -5.0, "rms_ns": 9},
        })
    return out


def event_rows(days: float, now: int, step: int = STEP) -> list[tuple]:
    """(t, kind, level, title, data) – wie events.emit sie schreibt."""
    start = now - int(days * 86400)
    start -= start % step
    rows = []
    for t in range(start, now, 3600):
        ph, before = phase(t, start), phase(t - 3600, start)
        if ph["gps_lost"] and not before["gps_lost"]:
            rows.append((t + 5, "gps", "warn", "GPS-Fix verloren", {}))
            rows.append((t + 60, "source", "info", "Quelle gewechselt: GPS → 192.0.2.1", {}))
        if before["gps_lost"] and not ph["gps_lost"]:
            rows.append((t + 5, "gps", "info", "GPS-Fix wieder da", {}))
            rows.append((t + 60, "source", "info", "Quelle gewechselt: 192.0.2.1 → GPS", {}))
        if ph["holdover"] and not before["holdover"]:
            rows.append((t + 30, "holdover", "warn", "Keine Quelle ausgewählt – Holdover", {}))
    for day in range(int(days)):
        if day % 9 == 4:
            rows.append((start + day * 86400 + 6 * 3600, "startup", "info", "Dashboard gestartet", {}))
    rows.append((start + 86400 + 7200, "clients", "warn", "Client 192.168.20.17 antwortet nicht mehr", {}))
    return sorted(rows)


def seed(data_dir: str, days: float = 35.0, now: int | None = None, step: int = STEP) -> int:
    os.makedirs(data_dir, exist_ok=True)
    now = int(time.time()) if now is None else int(now)
    hist = history.History(None, path=os.path.join(data_dir, "history.json.gz"))
    rows = [(s["t"], history._dumps(s)) for s in samples(days, now, step)]
    with store.transaction(hist.db_path) as conn:
        conn.executemany("INSERT OR REPLACE INTO samples(t, json) VALUES(?, ?)", rows)
    history._backfill_rollup(hist.db_path)
    import events
    store.migrate("events", events._SCHEMA, hist.db_path)
    with store.transaction(hist.db_path) as conn:
        conn.executemany("INSERT INTO events(t, kind, level, title, data) VALUES(?, ?, ?, ?, ?)",
                         [(t, k, lvl, title, json.dumps(data)) for t, k, lvl, title, data in event_rows(days, now, step)])
    return len(rows)


if __name__ == "__main__":
    count = seed(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 35.0)
    print(f"{count} Messpunkte geschrieben")
