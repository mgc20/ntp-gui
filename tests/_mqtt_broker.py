"""Kleiner MQTT-3.1.1-Test-Broker für die Tests (nur Standardbibliothek, läuft im Testprozess auf 127.0.0.1).

Parst CONNECT, PUBLISH (QoS 0 und 1, antwortet mit PUBACK), PINGREQ (PINGRESP) und DISCONNECT und merkt sich
alles. Mit „mode“ benimmt er sich absichtlich falsch: auth (CONNACK 5), garbage (Unsinn statt CONNACK), big
(CONNACK mit riesiger Länge), silent (antwortet nie), unsolicited (schickt nach dem CONNACK ein PUBLISH),
close (trennt nach dem CONNACK).
"""

from __future__ import annotations

import socket
import ssl
import threading
import time


def _read_exact(conn, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Ende")
        buf += chunk
    return buf


def _read_packet(conn) -> tuple[int, bytes]:
    first = _read_exact(conn, 1)[0]
    length, factor = 0, 1
    for _ in range(4):
        byte = _read_exact(conn, 1)[0]
        length += (byte & 0x7F) * factor
        factor *= 128
        if not byte & 0x80:
            break
    return first, _read_exact(conn, length) if length else b""


def _string(body: bytes, pos: int) -> tuple[bytes, int]:
    n = int.from_bytes(body[pos:pos + 2], "big")
    return body[pos + 2:pos + 2 + n], pos + 2 + n


def parse_connect(body: bytes) -> dict:
    name, pos = _string(body, 0)
    level, flags = body[pos], body[pos + 1]
    keepalive = int.from_bytes(body[pos + 2:pos + 4], "big")
    pos += 4
    client_id, pos = _string(body, pos)
    out = {"protocol": name.decode(), "level": level, "clean": bool(flags & 0x02), "keepalive": keepalive,
           "client_id": client_id.decode(), "will_topic": None, "will_payload": None,
           "will_retain": bool(flags & 0x20), "will_qos": (flags >> 3) & 0x03, "user": None, "password": None}
    if flags & 0x04:
        topic, pos = _string(body, pos)
        payload, pos = _string(body, pos)
        out.update(will_topic=topic.decode(), will_payload=payload)
    if flags & 0x80:
        user, pos = _string(body, pos)
        out["user"] = user.decode()
    if flags & 0x40:
        password, pos = _string(body, pos)
        out["password"] = password.decode()
    return out


class TestBroker:
    def __init__(self, mode: str = "ok", tls: ssl.SSLContext | None = None) -> None:
        self.mode = mode
        self.tls = tls
        self.connects: list[dict] = []
        self.publishes: list[dict] = []
        self.pings = 0
        self.disconnects = 0
        self.raw_bytes = bytearray()     # alles, was ein Client geschickt hat (Suche nach Geheimnissen)
        self.accepted = 0
        self.lock = threading.RLock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.stopped = threading.Event()
        self.clients: list = []
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def url(self, scheme: str = "mqtt") -> str:
        return f"{scheme}://127.0.0.1:{self.port}"

    def __enter__(self) -> "TestBroker":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    def stop(self) -> None:
        self.stopped.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)   # weckt accept() – close() allein ließe den Port offen
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        for conn in list(self.clients):
            try:
                conn.close()
            except OSError:
                pass
        self.thread.join(2)

    def topics(self) -> list[str]:
        with self.lock:
            return [p["topic"] for p in self.publishes]

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                if predicate(self):
                    return True
            time.sleep(0.02)
        return False

    def _serve(self) -> None:
        while not self.stopped.is_set():
            try:
                conn, _addr = self.sock.accept()
            except OSError:
                return
            self.accepted += 1
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn) -> None:
        try:
            if self.tls is not None:
                conn = self.tls.wrap_socket(conn, server_side=True)
            self.clients.append(conn)
            self._session(conn)
        except (OSError, ConnectionError, ssl.SSLError, IndexError, ValueError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _session(self, conn) -> None:
        first, body = _read_packet(conn)
        with self.lock:
            self.raw_bytes += body
        if first != 0x10:
            return
        with self.lock:
            self.connects.append(parse_connect(body))
        if self.mode == "silent":
            self.stopped.wait(30)
            return
        if self.mode == "garbage":
            conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            return
        if self.mode == "big":
            conn.sendall(b"\x20\xff\xff\xff\x7f" + b"x" * 64)
            return
        if self.mode == "auth":
            conn.sendall(b"\x20\x02\x00\x05")
            return
        conn.sendall(b"\x20\x02\x00\x00")
        if self.mode == "close":
            return
        if self.mode == "unsolicited":
            topic = b"ntp-gui/cmd"
            body = len(topic).to_bytes(2, "big") + topic + b"reboot"
            conn.sendall(bytes([0x30, len(body)]) + body)
        while not self.stopped.is_set():
            first, body = _read_packet(conn)
            kind = first & 0xF0
            with self.lock:
                self.raw_bytes += body
            if kind == 0x30:
                qos = (first >> 1) & 0x03
                topic, pos = _string(body, 0)
                packet_id = None
                if qos:
                    packet_id = int.from_bytes(body[pos:pos + 2], "big")
                    pos += 2
                with self.lock:
                    self.publishes.append({"topic": topic.decode(), "payload": body[pos:], "qos": qos,
                                           "retain": bool(first & 0x01)})
                if qos == 1:
                    conn.sendall(b"\x40\x02" + packet_id.to_bytes(2, "big"))
            elif first == 0xC0:
                with self.lock:
                    self.pings += 1
                conn.sendall(b"\xd0\x00")
            elif first == 0xE0:
                with self.lock:
                    self.disconnects += 1
                return
            else:
                return
