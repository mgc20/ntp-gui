"""Kleiner SMTP-Server für Tests (nur Standardbibliothek, ohne das Modul smtpd).

Spricht so viel SMTP, wie smtplib braucht: EHLO/HELO, STARTTLS, AUTH PLAIN und LOGIN, MAIL, RCPT, DATA,
RSET, NOOP, QUIT. Wahlweise TLS ab Verbindungsbeginn (SMTPS), ein Ziel, das nach der Verbindung
schweigt (Zeitlimit-Test), oder eines, das QUIT nicht beantwortet. Merkt sich empfangene Mails und die Befehle (AUTH-Daten ohne Inhalt).
"""

from __future__ import annotations

import base64
import shutil
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path


class TestSMTP:
    def __init__(self, tls: ssl.SSLContext | None = None, implicit_tls: bool = False, starttls: bool = True,
                 auth: tuple[str, str] | None = None, stall: bool = False, reject_rcpt: tuple = (),
                 hang_quit: bool = False, endless_ehlo: bytes = b"") -> None:
        self.tls = tls
        self.implicit_tls = implicit_tls
        self.starttls = starttls
        self.auth = auth
        self.stall = stall
        self.hang_quit = hang_quit
        self.endless_ehlo = endless_ehlo           # diese Zeile immer wieder senden statt EHLO zu beenden
        self.sent_endless = 0
        self.reject_rcpt = tuple(r.lower() for r in reject_rcpt)
        self.messages: list[dict] = []
        self.commands: list[str] = []
        self.helo: list[str] = []
        self.auth_ok: list[str] = []
        self.connections = 0
        self._stop = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self._accept, daemon=True, name="test-smtp")
        self.thread.start()

    # --- Steuerung --------------------------------------------------------------------
    def __enter__(self) -> "TestSMTP":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass
        self.thread.join(2)

    def wait(self, count: int, timeout: float = 10.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end and len(self.messages) < count:
            time.sleep(0.02)
        return len(self.messages) >= count

    # --- Server ----------------------------------------------------------------------
    def _accept(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _addr = self.sock.accept()
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        conn.settimeout(10)
        try:
            if self.implicit_tls:
                conn = self.tls.wrap_socket(conn, server_side=True)
            if self.stall:
                while not self._stop.is_set():
                    try:
                        if not conn.recv(1024):
                            return
                    except (socket.timeout, TimeoutError):
                        continue
                return
            session = Session(self, conn)
            try:
                session.run()
            finally:
                if session.conn is not conn:
                    session.conn.close()
        except (OSError, ssl.SSLError, ValueError, UnicodeDecodeError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


class Session:
    def __init__(self, server: TestSMTP, conn: socket.socket) -> None:
        self.server = server
        self.conn = conn
        self.buf = b""
        self.secure = server.implicit_tls
        self.mail_from: str | None = None
        self.rcpt: list[str] = []
        self.user: str | None = None

    def send(self, line: str) -> None:
        self.conn.sendall(line.encode("ascii") + b"\r\n")

    def readline(self) -> bytes:
        while b"\r\n" not in self.buf:
            chunk = self.conn.recv(4096)
            if not chunk:
                raise ConnectionError("geschlossen")
            self.buf += chunk
            if len(self.buf) > 1 << 20:
                raise ValueError("zu lang")
        line, self.buf = self.buf.split(b"\r\n", 1)
        return line

    def run(self) -> None:
        self.send("220 test.invalid ESMTP")
        while True:
            line = self.readline().decode("utf-8")
            verb, _, arg = line.partition(" ")
            verb = verb.upper()
            self.server.commands.append(verb if verb == "AUTH" else line)
            if verb in ("EHLO", "HELO"):
                self.server.helo.append(arg)
                while self.server.endless_ehlo and self.server.sent_endless < 20_000_000:
                    self.conn.sendall(self.server.endless_ehlo)
                    self.server.sent_endless += len(self.server.endless_ehlo)
                caps = ["test.invalid"]
                if self.server.starttls and self.server.tls is not None and not self.secure:
                    caps.append("STARTTLS")
                if self.server.auth:
                    caps.append("AUTH PLAIN LOGIN")
                caps.append("8BITMIME")
                for i, cap in enumerate(caps):
                    self.send(("250 " if i == len(caps) - 1 else "250-") + cap)
            elif verb == "STARTTLS":
                if self.server.tls is None or self.secure:
                    self.send("454 nicht verfuegbar")
                    continue
                self.send("220 los")
                self.conn = self.server.tls.wrap_socket(self.conn, server_side=True)
                self.buf = b""
                self.secure = True
            elif verb == "AUTH":
                self._auth(arg)
            elif verb == "MAIL":
                self.mail_from = arg.partition(":")[2].split()[0].strip("<>")
                self.rcpt = []
                self.send("250 ok")
            elif verb == "RCPT":
                addr = arg.partition(":")[2].split()[0].strip("<>")
                if addr.lower() in self.server.reject_rcpt:
                    self.send("550 unbekannt")
                    continue
                self.rcpt.append(addr)
                self.send("250 ok")
            elif verb == "DATA":
                if not self.rcpt:
                    self.send("503 keine Empfaenger")
                    continue
                self.send("354 weiter")
                lines = []
                while True:
                    raw = self.readline()
                    if raw == b".":
                        break
                    lines.append(raw[1:] if raw.startswith(b"..") else raw)
                self.server.messages.append({"from": self.mail_from, "to": list(self.rcpt),
                                             "data": b"\r\n".join(lines) + b"\r\n", "tls": self.secure,
                                             "user": self.user})
                self.send("250 angenommen")
            elif verb in ("RSET", "NOOP"):
                self.send("250 ok")
            elif verb == "QUIT":
                if self.server.hang_quit:          # Mail angenommen, Abmeldung bleibt unbeantwortet
                    self.server._stop.wait(5)
                    return
                self.send("221 bye")
                return
            else:
                self.send("502 unbekannt")

    def _auth(self, arg: str) -> None:
        if not self.server.auth:
            self.send("502 kein AUTH")
            return
        mech, _, initial = arg.partition(" ")
        if mech.upper() == "PLAIN":
            if not initial:
                self.send("334 ")
                initial = self.readline().decode("ascii")
            parts = base64.b64decode(initial).split(b"\0")
            user, password = (parts[1].decode(), parts[2].decode()) if len(parts) == 3 else ("", "")
        elif mech.upper() == "LOGIN":
            self.send("334 VXNlcm5hbWU6")
            user = base64.b64decode(self.readline()).decode()
            self.send("334 UGFzc3dvcmQ6")
            password = base64.b64decode(self.readline()).decode()
        else:
            self.send("504 unbekannt")
            return
        if (user, password) == self.server.auth:
            self.user = user
            self.server.auth_ok.append(user)
            self.send("235 ok")
        else:
            self.send("535 abgelehnt")


def make_test_ca(directory: Path) -> ssl.SSLContext | None:
    """Selbst signierte Test-CA und Server-Zertifikat für 127.0.0.1 (openssl) – oder None ohne openssl."""
    openssl = shutil.which("openssl")
    if not openssl:
        return None

    def run(*args):
        subprocess.run([openssl, *args], cwd=directory, capture_output=True, check=True, timeout=60)

    (directory / "ext.cnf").write_text("subjectAltName=IP:127.0.0.1\nbasicConstraints=CA:FALSE\n"
                                       "keyUsage=digitalSignature\nextendedKeyUsage=serverAuth\n")
    try:
        run("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", "ca.key", "-out", "ca.pem", "-days", "2", "-subj", "/CN=Test-CA",
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        run("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", "srv.key", "-out", "srv.csr", "-subj", "/CN=mail")
        run("x509", "-req", "-in", "srv.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-out", "srv.pem", "-days", "2", "-extfile", "ext.cnf")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(directory / "srv.pem", directory / "srv.key")
    return context


def main(argv: list[str]) -> int:
    """Für Rundgänge: Server starten, Port nach argv[1] schreiben, jede Mail als Datei unter argv[2] ablegen."""
    import sys
    if len(argv) != 3:
        print("Aufruf: _smtp_server.py <Port-Datei> <Ordner für Mails>", file=sys.stderr)
        return 2
    out = Path(argv[2])
    out.mkdir(parents=True, exist_ok=True)
    server = TestSMTP()
    Path(argv[1]).write_text(str(server.port))
    seen = 0
    try:
        while True:
            while seen < len(server.messages):
                (out / f"mail-{seen}.eml").write_bytes(server.messages[seen]["data"])
                seen += 1
            time.sleep(0.1)
    except KeyboardInterrupt:
        return 0
    finally:
        server.close()


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv))
