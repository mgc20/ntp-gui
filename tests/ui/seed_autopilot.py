#!/usr/bin/env python3
"""Zustände für den Rundgang „Autopilot“ (autopilot.sh): Einstellungen und Schritte in <NTPGUI_DATA_DIR>, dazu eine chrony.conf.

Nur erfundene Namen und Adressen. Aufruf: python3 tests/ui/seed_autopilot.py leer|vorschlag|geplant|wartet|schreibschutz|umgebung
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "app"))

import autopilot  # noqa: E402
import confgen  # noqa: E402
import events  # noqa: E402
import onboarding  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

BAD = "schief.example.net"
HOUR = 3600


def source(host: str, **extra) -> dict:
    return {"type": "server", "host": host, "nts": False, "prefer": False, "noselect": False, "options": "", **extra}


def step(rule: str, state: str, age: float, subject: str = "", **fields) -> None:
    now = time.time()
    row = {"rule": rule, "subject": subject, "state": state, "created": now - age - HOUR, "changed": now - age, **fields}
    row["facts"] = json.dumps(fields.get("facts") or {"ok": True, "told": True})
    store.execute(f"INSERT INTO autopilot_steps({', '.join(row)}) VALUES({', '.join('?' * len(row))})", tuple(row.values()))


def main(state: str) -> None:
    onboarding.remember()
    onboarding.action("done")
    settings.save({"autopilot_mode": {"geplant": "auto", "wartet": "auto"}.get(state, "suggest")})
    if state != "umgebung":
        settings.save({"ntp_sources": [source(BAD), source("192.0.2.1"), source("198.51.100.7"), source("203.0.113.9")]})
    with open(confgen.CHRONY_CONF, "w", encoding="utf-8") as handle:
        handle.write(confgen.render_chrony(settings.values(), {}, warn=lambda *a: None))
    autopilot.PILOT._db()
    pct = {"ok": True, "told": True, "pct": 87, "count": 3}
    if state in ("vorschlag", "schreibschutz"):
        settings.save({"nts_server_enable": True, "nts_server_cert": "/certs/fehlt.crt", "nts_server_key": "/certs/fehlt.key"})
        step("backup_nightly", "open", HOUR)
        step("nts_cert", "open", HOUR)
    if state in ("vorschlag", "schreibschutz", "umgebung"):
        step("source_observe", "open", 2 * HOUR, f"server|{BAD}", facts=pct)
    if state == "geplant":
        step("backup_nightly", "scheduled", HOUR, due=time.time() + 23 * HOUR)
        step("source_observe", "open", HOUR, f"server|{BAD}", facts=pct)
    if state == "wartet":
        settings.save({"backup_nightly": True, "ntp_sources": [
            {**s, "noselect": s["host"] == BAD} for s in settings.values()["ntp_sources"]]})
        step("backup_nightly", "done", 50 * HOUR, actor="auto", before="false", after="true")
        step("source_observe", "done", 60, f"server|{BAD}", actor="auto", before="false", after="true", facts=pct)
        for i in range(24):
            events.emit("calibration", "info", "GPS-Offset automatisch angepasst: 0.120 s → 0.121 s", {"n": i})
        store.execute("UPDATE events SET t = t - (3 + id) * 86400")
    # Dienste, damit die Übersicht ihre Kachel zeigt
    with open(os.path.join(os.environ["NTPGUI_RUN_DIR"], "services.json"), "w", encoding="utf-8") as handle:
        json.dump({"services": {name: {"state": "running", "restarts": 0} for name in ("chronyd", "web")}}, handle)


if __name__ == "__main__":
    main(sys.argv[1])
