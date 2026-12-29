"""Kleiner NTP-Server für Tests und Rundgänge: antwortet im Server-Modus mit einstellbarem Versatz.

Als Modul: ``with FakeNtp(offset=0.005) as ntp: ntp.port`` (UDP auf 127.0.0.1, freier Port).
Als Skript: ``python3 tests/fake_ntp.py <Port> <Versatz in ms> [Referenz-ID als IPv4 oder - für GPS]
[Stratum]`` – läuft, bis es beendet wird.
Die Antwort trägt die Sendezeit der Anfrage als Origin (wie ein echter Server), Stratum 2; Referenz-ID einstellbar
(refid=…, 4 Byte, z. B. eine IPv4-Adresse als ``socket.inet_aton("192.168.1.10")``).
"""

from __future__ import annotations

import socket
import struct
import sys
import threading
import time

NTP_EPOCH_OFFSET = 2208988800


def _ts(value: float) -> bytes:
    sec = int(value) + NTP_EPOCH_OFFSET
    frac = int((value - int(value)) * 2 ** 32) & 0xFFFFFFFF
    return struct.pack("!II", sec, frac)


def reply(request: bytes, offset: float, stratum: int = 2, refid: bytes = b"GPS\x00") -> bytes | None:
    if len(request) < 48:
        return None
    now = time.time() + offset
    head = bytes([(0 << 6) | (4 << 3) | 4, stratum, 6, 0xEC]) + bytes(8) + refid[:4].ljust(4, b"\x00") + _ts(now)
    return head + request[40:48] + _ts(now) + _ts(time.time() + offset)


class FakeNtp:
    def __init__(self, offset: float = 0.0, host: str = "127.0.0.1", port: int = 0, stratum: int = 2,
                 refid: bytes = b"GPS\x00") -> None:
        self.offset = offset
        self.stratum = stratum
        self.refid = refid
        self.hits = 0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)

    def serve(self) -> None:
        while not self.stop.is_set():
            try:
                data, addr = self.sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                return
            self.hits += 1
            out = reply(data, self.offset, self.stratum, self.refid)
            if out is not None:
                try:
                    self.sock.sendto(out, addr)
                except OSError:
                    pass

    def __enter__(self) -> "FakeNtp":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop.set()
        self.thread.join(2)
        self.sock.close()


if __name__ == "__main__":
    refid = socket.inet_aton(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] != "-" else b"GPS\x00"
    server = FakeNtp(offset=float(sys.argv[2]) / 1000.0, port=int(sys.argv[1]), refid=refid,
                     stratum=int(sys.argv[4]) if len(sys.argv) > 4 else 2)
    server.serve()
