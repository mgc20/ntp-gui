#!/usr/bin/env python3
"""Verlauf für den Rundgang „Quellen-Zeugnis“ (zeugnis.sh): sieben Tage Messpunkte im Abstand von 60 s in
<Datenordner>/ntp-gui.db, wie sie server.collect_sample schreibt, samt 5-Minuten-Verdichtung.

Quellen (nur Beispieladressen, RFC 5737):
  GPS             Referenzuhr, ausgewählt
  192.0.2.1       gut, kombiniert
  198.51.100.7    um +5 ms verstellt, meist Falseticker
  203.0.113.9     jeden Tag einige Stunden ohne Antwort
  192.0.2.21/.22  Pool-Mitglieder (pool.example.org, siehe fake_chronyc.py mit NTPGUI_FAKE_CHRONYC_POOL=1)

Aufruf: python3 tests/ui/seed_zeugnis.py <Datenordner> [Tage]
"""
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "app"))

import history  # noqa: E402
import store  # noqa: E402

STEP = 60


def samples(days: float, now: int, seed: int = 14) -> list[dict]:
    rnd = random.Random(seed)
    out = []
    start = now - int(days * 86400)
    for t in range(start - start % STEP, now - STEP, STEP):
        hour = (t // 3600) % 24
        down = 2 <= hour < 7  # 203.0.113.9: nachts fünf Stunden ohne Antwort
        sources = {
            "GPS": {"o": rnd.gauss(0, 2e-6), "s": "*", "k": "#", "j": 1e-6},
            "192.0.2.1": {"o": rnd.gauss(0.00014, 8e-5), "s": "+", "k": "^", "j": 5e-5},
            "198.51.100.7": {"o": rnd.gauss(0.005, 2e-4), "s": "x" if rnd.random() < 0.7 else "-", "k": "^", "j": 8e-5},
            "203.0.113.9": ({"o": 0.0, "s": "?", "k": "^", "j": 0.0, "n": 1} if down
                            else {"o": rnd.gauss(-0.0002, 1e-4), "s": "-", "k": "^", "j": 9e-5}),
            "192.0.2.21": {"o": rnd.gauss(0.00018, 1e-4), "s": "+", "k": "^", "j": 6e-5},
            "192.0.2.22": {"o": rnd.gauss(-0.00021, 1e-4), "s": "-" if rnd.random() < 0.9 else "~", "k": "^",
                           "j": 7e-5},
        }
        out.append({"t": t, "offset": rnd.gauss(0, 2e-6), "rms": 2e-6, "freq": -3.2, "skew": 0.01,
                     "root_delay": 1e-5, "root_dispersion": 3e-5, "stratum": 1, "served": t - start,
                     "clients": 2, "sources": sources})
    return out


def seed(data_dir: str, days: float = 7.0, now: int | None = None) -> int:
    os.makedirs(data_dir, exist_ok=True)
    now = int(time.time()) if now is None else int(now)
    hist = history.History(None, path=os.path.join(data_dir, "history.json.gz"))
    rows = [(s["t"], history._dumps(s)) for s in samples(days, now)]
    with store.transaction(hist.db_path) as conn:
        conn.executemany("INSERT OR REPLACE INTO samples(t, json) VALUES(?, ?)", rows)
    history._backfill_rollup(hist.db_path)
    return len(rows)


if __name__ == "__main__":
    count = seed(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 7.0)
    print(f"{count} Messpunkte geschrieben")
