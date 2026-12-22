"""Nachgestellte Quellen für Punkt 9 im Labor „Gemeinsame Zeit“ (läuft in den Containern).

    quellen.py ntp STRATUM LAUFZEIT_MS ABWEICHUNG_MS   NTP-Server mit symmetrischer Laufzeit (Hin- und Rückweg zusammen)
    quellen.py gps SOCKET                             GPS mit PPS: liefert die Systemzeit an „refclock SOCK“
"""

import heapq
import random
import select
import socket
import struct
import sys
import time

EPOCH = 2208988800      # 1900 bis 1970 in Sekunden
SOCK_MAGIC = 0x534F434B


def stamp(seconds):
    seconds += EPOCH
    return struct.pack("!II", int(seconds) & 0xFFFFFFFF, int(seconds % 1 * 2 ** 32) & 0xFFFFFFFF)


def ntp(stratum, delay_ms, offset_ms):
    one_way, offset = delay_ms / 2000, offset_ms / 1000
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("", 123))
    waiting, count = [], 0
    while True:
        timeout = max(0.0, waiting[0][0] - time.time()) if waiting else None
        if select.select([sock], [], [], timeout)[0]:
            data, client = sock.recvfrom(512)
            now = time.time() + one_way
            shown = stamp(now + offset + random.gauss(0, 0.0003))
            reply = struct.pack("!BBbbII", 0x24, stratum, data[2], -20, 0, 16) + socket.inet_aton("192.0.2.1") \
                + stamp(now + offset - 5) + data[40:48] + shown + shown
            count += 1
            heapq.heappush(waiting, (now + one_way, count, reply, client))
        while waiting and waiting[0][0] <= time.time():
            _due, _count, reply, client = heapq.heappop(waiting)
            sock.sendto(reply, client)


def gps(path):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    while True:
        now = time.time()
        try:
            sock.sendto(struct.pack("@qqdiiii", int(now), int(now % 1 * 1e6), 0.0, 0, 0, 0, SOCK_MAGIC), path)
        except OSError:   # chronyd startet gerade neu
            pass
        time.sleep(0.5)


if __name__ == "__main__":
    if sys.argv[1] == "ntp":
        ntp(int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]))
    else:
        gps(sys.argv[2])
