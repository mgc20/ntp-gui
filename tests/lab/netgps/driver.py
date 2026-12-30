#!/usr/bin/env python3
"""Labor „GPS im Netz“ mit echtem chronyd: Wann hilft „require“, wann schadet es?

  sudo tests/lab/netgps/driver.py            # chronyd und chronyc aus dem Suchpfad, sonst CHRONYD=… CHRONYC=…

Braucht root (chronyd), keinen Container und kein Netz: erfundene Server auf 127.0.1.x, chronyd mit -x (verstellt die Uhr
nicht), eigene Ports, eigener Ordner. Eine Quelle mit Schlüssel steht für NTS, chrony behandelt beide gleich (authselectmode
mix). Die Optionen schreibt confgen, wie im Betrieb. Dauer etwa eine Minute.
"""
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORK = Path(tempfile.mkdtemp(prefix="ng-"))
os.environ.update(NTPGUI_DATA_DIR=str(WORK / "data"), NTPGUI_RUN_DIR=str(WORK / "run"))
sys.path.insert(0, str(ROOT / "app"))
import confgen  # noqa: E402
import netgps  # noqa: E402

CHRONYD, CHRONYC = os.environ.get("CHRONYD") or shutil.which("chronyd"), os.environ.get("CHRONYC") or shutil.which("chronyc")
PORT, EPOCH = 21123, 2208988800
GPS, PLAIN_1, PLAIN_2, DEAD, NTS_DEAD = (f"127.0.1.{n}" for n in (1, 2, 3, 9, 10))


def stamp(value):
    return struct.pack("!Q", int((value + EPOCH) * 2 ** 32) & (2 ** 64 - 1))


def serve(address, stratum):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((address, PORT))

    def loop():
        while True:
            data, sender = sock.recvfrom(1024)
            now = time.time()
            sock.sendto(struct.pack("!BBbb", 0x24, stratum, data[2], -20) + struct.pack("!II", 0, 16) + b"GPS\0" + stamp(now - 1)
                        + data[40:48] + stamp(now) + stamp(time.time()), sender)
    threading.Thread(target=loop, daemon=True).start()


def run(name, plain, nts, gps, counting, options=None):
    """Startet chronyd mit diesen Quellen und gibt (synchron, gewählte Quelle) zurück."""
    sources = [{"type": "server", "host": h, "nts": False, "prefer": False, "noselect": False, "options": ""} for h in plain]
    if nts:
        sources.append({"type": "server", "host": nts, "nts": True, "prefer": False, "noselect": False, "options": ""})
    sources.append(netgps.source_entry(gps, "ntpgui", counting))
    cfg = {"ntp_sources": sources, "ntp_source_options": "", netgps.KEY: [{"address": gps, "kind": "ntpgui", "link": "lan"}]}
    lines = []
    for source in sources:
        words = confgen.source_options(source, cfg)
        if source["host"] == gps and options is not None:
            words = options
        text = " ".join(words).replace("nts", "key 1")
        for old in ("minpoll 2", "maxpoll 4", "xleave", "iburst"):
            text = text.replace(old, "")
        lines.append(f"server {source['host']} port {PORT} iburst minpoll 0 maxpoll 0 {text}")
    place = Path(tempfile.mkdtemp(dir=WORK, prefix="c"))   # kurz: ein Unix-Socket-Pfad hat höchstens 107 Zeichen
    (place / "keys").write_text("1 SHA1 HEX:00112233445566778899AABBCCDDEEFF00112233\n")
    (place / "keys").chmod(0o600)
    (place / "conf").write_text("\n".join([*lines, "cmdport 0", "port 0", f"keyfile {place}/keys", f"bindcmdaddress {place}/s",
                                           f"pidfile {place}/pid", ""]))
    with open(place / "log", "w", encoding="utf-8") as log:
        proc = subprocess.Popen([CHRONYD, "-x", "-d", "-u", "root", "-f", str(place / "conf")], stdout=log, stderr=log)
        try:
            time.sleep(8)
            out = subprocess.run([CHRONYC, "-n", "-c", "-h", f"{place}/s", "tracking"], capture_output=True, text=True, check=False).stdout
        finally:
            proc.terminate()
            proc.wait()
    row = out.strip().split(",")
    if len(row) < 14:
        raise SystemExit(f"{name}: chronyd antwortet nicht: {out}\n{(place / 'log').read_text()}")
    return row[-1] != "Not synchronised", row[1], next(line for line in lines if line.split()[1] == gps)


CASES = [
    # Name, ungeschützte Quellen, NTS-Quelle, GPS, zählt mit, feste Optionen (Gegenprobe), erwartet: synchron
    ("beobachtet_ohne_nts", [PLAIN_1, PLAIN_2], None, GPS, False, None, True),
    ("gegenprobe_noselect_require", [PLAIN_1, PLAIN_2], None, GPS, False, ["noselect", "require"], False),
    ("gps_tot_ohne_nts", [PLAIN_1, PLAIN_2], None, DEAD, True, None, True),
    ("gegenprobe_gps_tot_require", [PLAIN_1, PLAIN_2], None, DEAD, True, ["require"], False),
    ("nts_tot_gps_zaehlt", [], NTS_DEAD, GPS, True, None, True),
    ("gegenprobe_nts_tot_ohne_require", [], NTS_DEAD, GPS, True, [], False),
]


def main():
    if not CHRONYD or not CHRONYC or os.geteuid() != 0:
        raise SystemExit("Braucht root, chronyd und chronyc.")
    for address, stratum in ((GPS, 1), (PLAIN_1, 2), (PLAIN_2, 2)):
        serve(address, stratum)
    failed = 0
    try:
        for name, plain, nts, gps, counting, options, want in CASES:
            synced, _ref, line = run(name, plain, nts, gps, counting, options)
            failed += synced != want
            print(f"{'ok    ' if synced == want else 'FEHLER'} {name}: {'synchron' if synced else 'nicht synchron'} · {line}")
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
