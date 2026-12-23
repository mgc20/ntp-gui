#!/usr/bin/env python3
"""Verlauf und Ereignisse für die Übersicht (uebersicht.sh): sieben Tage Messpunkte im Abstand von 60 s in
<Datenordner>/ntp-gui.db samt 5-Minuten-Verdichtung. Zufall mit festem Startwert, Adressen aus RFC 5737.

  * Quellen wie in fake_chronyc.py: GPS meist ausgewählt, 192.0.2.1 kombiniert, 198.51.100.7 unruhiger, 203.0.113.9 ohne
    Antwort bis auf den Vormittag,
  * GPS-Ausfall vor 9 bis 7 h (192.0.2.1 führt), Lücke in der Aufzeichnung vor 15 h (30 min), Neustart vor 14,5 h,
  * Temperatur mit Tagesgang, die Frequenz folgt ihr (NTPGUI_SEED_LOOSE=1: ohne Zusammenhang),
  * Anfragen tagsüber mehr als nachts, am Wochenende weniger.

Aufruf: python3 tests/ui/seed_uebersicht.py <Datenordner> [Tage]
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


def samples(days: float, now: int, loose: bool = False, seed: int = 18) -> list[dict]:
    rnd = random.Random(seed)
    out = []
    served = 1000.0
    wander = 0.0
    for t in range(now - int(days * 86400), now - STEP, STEP):
        ago = (now - t) / 3600
        lt = time.localtime(t)
        hour = lt.tm_hour + lt.tm_min / 60
        busy = 12 + 70 * max(0.0, math.sin((hour - 6) / 16 * math.pi)) * (0.55 if lt.tm_wday > 4 else 1)
        busy += 35 * math.exp(-((hour - 19.5) / 1.4) ** 2)
        served = 0.0 if 14.48 < ago <= 14.5 else served + max(0.0, rnd.gauss(busy, busy / 9)) * STEP / 60
        if 14.5 < ago < 15:
            continue
        gps = not 7 < ago < 9
        temp = 47 + 5 * math.cos((hour - 16) / 12 * math.pi) + 0.7 * math.sin(hour * 4.3) + rnd.gauss(0, 0.12)
        wander = 0.995 * wander + rnd.gauss(0, 0.004)
        freq = 1.45 + (0 if loose else 0.021 * (temp - 47)) + wander
        offset = rnd.gauss(0, 4e-6) + 9e-6 * math.sin(t / 5200) + (0 if gps else 1.1e-4 * math.sin((9 - ago) / 2 * math.pi))
        late = 6 < hour < 12
        out.append({
            "t": t, "offset": offset, "rms": 6e-6, "freq": freq, "skew": 0.02, "root_delay": 1e-5 if gps else 0.012,
            "root_dispersion": 3e-5, "stratum": 1 if gps else 2, "served": int(served), "clients": 9, "temp": round(temp, 1),
            "sources": {
                "GPS": {"o": rnd.gauss(2e-6, 6e-6), "s": "*", "k": "#", "j": 1e-6} if gps
                else {"o": 0.0, "s": "?", "k": "#", "j": 0.0, "n": 1},
                "192.0.2.1": {"o": rnd.gauss(0.00014, 9e-5), "s": "+" if gps else "*", "k": "^", "j": 5e-5},
                "198.51.100.7": {"o": rnd.gauss(-0.0004, 3e-4), "s": "-" if rnd.random() < 0.9 else "~", "k": "^", "j": 9e-5},
                "203.0.113.9": {"o": rnd.gauss(0.0006, 2e-4), "s": "-", "k": "^", "j": 9e-5} if late
                else {"o": 0.0, "s": "?", "k": "^", "j": 0.0, "n": 1},
            },
            "gps": {"used": 9 if gps else 0, "seen": 13 if gps else 3, "hdop": 0.9,
                    "snr": 31 + 4 * math.sin(hour * 0.9) + rnd.gauss(0, 0.8) if gps else None,
                    "mode": 3 if gps else 1, "cn4": 40.0 if gps else None},
        })
    return out


def event_rows(now: int) -> list[tuple]:
    return [(now - 15 * 3600 + 1860, "startup", "info", "Dashboard gestartet", {}),
            (now - 9 * 3600, "gps", "warn", "GPS-Fix verloren", {}),
            (now - 9 * 3600 + 60, "source", "info", "Quelle gewechselt: GPS → 192.0.2.1", {}),
            (now - 7 * 3600, "source", "info", "Quelle gewechselt: 192.0.2.1 → GPS", {})]


def seed(data_dir: str, days: float = 7.0, now: int | None = None, loose: bool = False) -> int:
    os.makedirs(data_dir, exist_ok=True)
    now = int(time.time()) if now is None else int(now)
    hist = history.History(None, path=os.path.join(data_dir, "history.json.gz"))
    rows = [(s["t"], history._dumps(s)) for s in samples(days, now, loose)]
    with store.transaction(hist.db_path) as conn:
        conn.executemany("INSERT OR REPLACE INTO samples(t, json) VALUES(?, ?)", rows)
    history._backfill_rollup(hist.db_path)
    import events
    store.migrate("events", events._SCHEMA, hist.db_path)
    with store.transaction(hist.db_path) as conn:
        conn.executemany("INSERT INTO events(t, kind, level, title, data) VALUES(?, ?, ?, ?, ?)",
                         [(t, k, lvl, title, json.dumps(data)) for t, k, lvl, title, data in event_rows(now)])
    return len(rows)


if __name__ == "__main__":
    count = seed(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 7.0, loose=os.environ.get("NTPGUI_SEED_LOOSE") == "1")
    print(f"{count} Messpunkte geschrieben")
