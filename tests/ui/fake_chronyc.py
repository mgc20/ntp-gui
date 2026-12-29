#!/usr/bin/env python3
"""Erfundenes chronyc für den UI-Rundgang (tests/ui/tour.js): nur Beispieladressen (RFC 5737),
leicht schwankende Werte. Wird über NTPGUI_CHRONYC eingebunden, siehe README.md.

Zustand umschalten (Rundgang „Zustand im Browser-Tab“): NTPGUI_FAKE_CHRONYC_STATE nennt eine Datei mit einem Wort –
„ok“ (alle Quellen erreichbar), „sync“ (alle erreichbar, chronyd aber noch nicht synchron), „crit“ (chronyd antwortet
nicht) oder „warn“ bzw. ohne Datei wie bisher (eine unerreichbare Quelle).

NTPGUI_FAKE_CHRONYC_POOL=1 (Rundgang „Quellen-Zeugnis“, zeugnis.sh): zwei Pool-Mitglieder 192.0.2.21 und 192.0.2.22
dazu, „sourcename“ nennt für sie pool.example.org und für alle anderen die Adresse selbst.

NTPGUI_FAKE_CHRONYC_NETGPS=<Datei> (Rundgang „GPS im Netz“, netgps.sh): dazu das Gerät 127.0.0.1, solange es in der Datei
steht. Aufbau: „<Zustand> <Adresse>“, Zustände ok, lost, no_gps, unsynced, no_answer, off, false.

Mit „-h <Adresse>“ (Eigene Geräte, Art „Linux mit chrony“) antworten nur „tracking“ und „sources“ – als Gerät, das
NTPGUI_FAKE_CHRONYC_REMOTE_REF (Standard 192.0.2.1) folgt."""
import math
import os
import sys
import time


def _mode():
    path = os.environ.get("NTPGUI_FAKE_CHRONYC_STATE")
    if not path:
        return "warn"
    try:
        with open(path, encoding="utf-8") as handle:
            word = handle.read().strip()
    except OSError:
        return "warn"
    return word if word in ("ok", "sync", "warn", "crit") else "warn"


mode = _mode()
if mode == "crit":
    print("506 Cannot talk to daemon", file=sys.stderr)
    sys.exit(1)

raw = sys.argv[1:]
remote = None
if "-h" in raw and raw.index("-h") + 1 < len(raw):
    # Abfrage eines eigenen Geräts (Eigene Geräte, Art „Linux mit chrony“): eigene, ruhige Werte.
    remote = raw[raw.index("-h") + 1]
    del raw[raw.index("-h"):raw.index("-h") + 2]
args = [a for a in raw if a not in ("-c", "-n", "-m")]
now = time.time()
w = math.sin(now / 30)
cmd = args[0] if args else ""
if remote is not None:
    ref = os.environ.get("NTPGUI_FAKE_CHRONYC_REMOTE_REF", "192.0.2.1")
    ref_hex = "".join(f"{int(part):02X}" for part in ref.split("."))
    if cmd == "tracking":
        print(f"{ref_hex},{ref},3,{now:.6f},{0.000180 * w:.9f},{0.000150 * w:.9f},0.000200,-3.120,-0.002,0.050,"
              "0.0005,0.0002,128.0,Normal")
    elif cmd == "sources":
        print(f"^,*,{ref},2,7,377,40,{0.000180 * w:.9f},0.000170,0.0004")
    else:
        print("501 Not authorised", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)
netgps = None      # (Zustand, Adresse)
try:
    with open(os.environ["NTPGUI_FAKE_CHRONYC_NETGPS"], encoding="utf-8") as handle:
        netgps = handle.read().split()[:2]
except (KeyError, OSError):
    pass
pool = os.environ.get("NTPGUI_FAKE_CHRONYC_POOL") == "1"
if cmd == "tracking":
    print(f"C0000201,192.0.2.1,2,{now:.6f},{0.000012 * w:.9f},{0.000010 * w:.9f},0.000020,1.457,-0.001,0.029,"
          f"0.02,0.000627907,64.0,{'Not synchronised' if mode == 'sync' else 'Normal'}")
elif cmd == "sources":
    print(f"#,*,GPS,0,4,377,3,{0.0000021 * w:.9f},{0.000002:.9f},0.0000010")
    print(f"^,+,192.0.2.1,1,6,377,20,{0.000150 * w:.9f},0.000140,0.010")
    print(f"^,-,198.51.100.7,2,6,377,22,{-0.000420 * w:.9f},-0.000400,0.020")
    if mode not in ("ok", "sync"):
        print("^,?,203.0.113.9,2,6,0,0,0.0,0.0,0.0")
    if pool:
        print(f"^,+,192.0.2.21,2,6,377,30,{0.000180 * w:.9f},0.000170,0.012")
        print(f"^,-,192.0.2.22,2,6,377,31,{-0.000210 * w:.9f},-0.000200,0.015")
    if netgps:
        state, address = netgps
        offset = {"off": 0.082, "false": 0.41}.get(state, 0.0002)
        dead = state in ("no_answer", "unsynced")
        print(f"^,{'x' if state == 'false' else '?'},{address},{0 if dead else 3 if state == 'no_gps' else 1},2,{0 if dead else 377},"
              f"3,{offset:.9f},{offset:.9f},0.000200")
elif cmd == "sourcename" and len(args) > 1:
    print("pool.example.org" if pool and args[1] in ("192.0.2.21", "192.0.2.22") else args[1])
elif cmd == "sourcestats":
    print("GPS,10,5,150,0.010,0.002,0.0000010,0.0000020")
    print("192.0.2.1,10,5,600,0.050,0.010,0.000140,0.000050")
    print("198.51.100.7,10,5,600,0.090,0.020,-0.000400,0.000080")
elif cmd == "serverstats":
    print("1234,0,0,0,0,0,0,0,0")
elif cmd == "clients":
    print("192.0.2.10,25,0,6,6,4,0,0,0,-,-")
    print("192.0.2.20,12,0,6,6,8,0,0,0,-,-")
elif cmd == "activity":
    print("200 OK\n3 sources online\n0 sources offline\n0 sources doing burst (return to online)\n"
          "0 sources doing burst (return to offline)\n1 sources with unknown address")
elif cmd == "ntpdata":
    if not netgps:
        sys.exit(1)
    state, address = netgps
    age, dead = (400 if state == "lost" else 1), state == "unsynced"
    ref = time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(now - age))
    sent = 40 + int(now) % 100000 // 4
    print(f"Remote address  : {address} (00000000)\nRemote port     : 123\nLocal address   : 192.0.2.1 (C0000201)\n"
          f"Leap status     : {'Not synchronised' if dead else 'Normal'}\nVersion         : 4\nMode            : Server\n"
          f"Stratum         : {0 if dead else 3 if state == 'no_gps' else 1}\nPoll interval   : 2 (4 seconds)\n"
          f"Reference ID    : {'C6336407 ()' if state == 'no_gps' else '47505300 (GPS)'}\nReference time  : {ref}\n"
          f"Total TX        : {sent}\nTotal RX        : {0 if state == 'no_answer' else sent}\nTotal valid RX  : {0 if dead else sent}")
else:
    print("200 OK")
