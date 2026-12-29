#!/usr/bin/env python3
"""Hilfen für den Rundgang „Umzug“ (umzug.sh). Nur erfundene Namen und Adressen.

seed_umzug.py alt                          füllt <NTPGUI_DATA_DIR> wie ein länger genutztes Gerät und nennt den API-Schlüssel
seed_umzug.py root <Log> <alt> <neu> …     spielt den root-Teil der NTS-Stelle (ntsumzug.py) in den Laufordnern: legt am alten Gerät
                                           den Kasten ab, schreibt den Code nur ins „Container-Log“ und nimmt am neuen Gerät Code und
                                           Kasten über den Socket an. In jedem neuen Ordner lehnt es zuerst einmal ab, wenn dort
                                           „erst-nein“ liegt. Der echte root-Teil läuft in tests/container-test.sh.
"""
import base64
import json
import os
import secrets
import socket
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "app"))

import umzugbox  # noqa: E402

LOGIN = "rundgang-" * 2


def old_device() -> None:
    import apikeys
    import history
    import notify
    import onboarding
    import peers
    import pingwatch
    import settings
    import store
    onboarding.remember()
    onboarding.action("done")
    settings.save({"web_title": "Zeitserver Werkstatt", "bind_address": "192.0.2.10"})
    settings.set_credentials("anna", LOGIN)
    notify.save_channel({"name": "Handy", "type": "ntfy", "url": "https://ntfy.example.org", "topic": "werkstatt-uhr-4711", "enabled": False})
    notify.save_channel({"name": "Hausautomation", "type": "webhook", "url": "https://haus.example.org/hook/abc", "enabled": False})
    peers.save_peer({"name": "Keller", "url": "http://192.168.1.30:8080", "key": "ntpg_" + "p" * 32, "tolerance_ms": 2.5})
    pingwatch.save_check({"name": "Nachtlauf", "interval_s": 86400, "grace_s": 3600})
    now = int(time.time())
    store.migrate("history", history._SCHEMA)
    with store.transaction() as conn:
        conn.executemany("INSERT INTO samples (t, json) VALUES (?, ?)", [(t, json.dumps({"t": t, "offset": 0.00002, "stratum": 2}))
                                                                         for t in range(now - 3 * 86400 + 600, now, 900)])
    print(apikeys.create("Anzeige", "read")[1])


def write(path: str, data: dict) -> None:
    with open(path + ".neu", "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.replace(path + ".neu", path)


def take(folder: str) -> bool:
    """Ein Aufruf am Socket, wie ntsumzug.py ein."""
    path = os.path.join(folder, "nts-umzug.sock")
    if os.path.lexists(path):
        os.unlink(path)
    no = os.path.join(folder, "erst-nein")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(20)
        conn, _peer = listener.accept()
        with conn, conn.makefile("rwb") as stream:
            data = json.loads(stream.readline())
            ok = not os.path.exists(no)
            if not ok:
                os.unlink(no)
            umzugbox.open_small(data["code"], umzugbox.NTS_MAGIC, base64.b64decode(data["box"]))
            stream.write(json.dumps({"ok": ok}).encode() + b"\n")
    os.unlink(path)
    return ok


def root(log: str, old: str, new: list[str]) -> None:
    while True:
        for folder in (old, *new):
            request = os.path.join(folder, "nts-ca.request")
            try:
                with open(request, encoding="utf-8") as handle:
                    word = handle.read().strip()
                os.unlink(request)
            except OSError:
                continue
            if word.startswith("umzug-aus"):
                number, code = "".join(secrets.choice(umzugbox.ALPHABET) for _ in range(4)), umzugbox.new_secret()
                box = umzugbox.seal_small(code, umzugbox.NTS_MAGIC, b"erfundene Stelle")
                write(os.path.join(folder, "nts-umzug.json"), {"number": number, "name": "zeit.example.com",
                      "not_after": int(time.time()) + 3000 * 86400, "box": base64.b64encode(box).decode("ascii")})
                with open(log, "a", encoding="utf-8") as out:
                    out.write(f"[nts] Umzugscode {number}: {umzugbox.grouped(code)}\n")
            elif word.startswith("umzug-ein"):
                try:
                    take(folder)
                except (OSError, ValueError) as exc:
                    print(f"root: {type(exc).__name__}: {exc}", flush=True)
        time.sleep(0.1)


if __name__ == "__main__":
    if sys.argv[1] == "alt":
        old_device()
    else:
        root(sys.argv[2], sys.argv[3], sys.argv[4:])
