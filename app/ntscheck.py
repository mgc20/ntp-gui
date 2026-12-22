"""Gegenprüfung eines eigenen Servers: NTS-Schlüsselaustausch (NTS-KE) und Zertifikat.

peers.py ruft check() höchstens stündlich auf, nur für Einträge mit eingeschalteter Prüfung und nur nach einer gültigen
Antwort des Dashboards. Ziel ist immer eine feste Adresse im eigenen Netz oder VPN (egress.federation_nts_target); die
Verbindung läuft über notify._Deadline: dieselbe Zielprüfung und Gesamtfrist wie jede andere ausgehende Verbindung.

Geprüft wird, was ein NTS-Client auch prüft: TLS 1.3 mit „ntske/1“, Kette zu einer bekannten Stelle, Gültigkeitszeit und
Name, danach die Antwort auf eine Anfrage nach NTPv4 mit AEAD_AES_SIV_CMAC_256 (RFC 8915): Beide müssen angenommen
werden, und es muss Cookies geben. Hinaus geht nur diese feste Anfrage und der erwartete Name (SNI). Schlüssel und
Cookies werden verworfen, das Ergebnis nennt nur einen festen Code und den Ablauf.
"""

from __future__ import annotations

import ssl
import struct
from typing import Any

import certwatch
import egress
import notify

PORT = egress.FEDERATION_NTS_PORT
ALPN = "ntske/1"
TIMEOUT = 5.0                 # s für Verbindung, TLS und Antwort zusammen
MAX_RESPONSE = 16 * 1024      # Byte – chrony braucht unter 1 KB
AEAD_AES_SIV_CMAC_256 = 15

# net: keine Verbindung · tls: TLS scheitert, ohne dass es am Zertifikat liegt · nts: kein brauchbarer NTS-KE-Dienst
PROBLEMS = ("net", "tls", "nts", "selfsigned", "chain", "expired", "early", "name", "cert", "expiring")
# OpenSSL X509_V_ERR_* → Problem
_VERIFY = {9: "early", 10: "expired", 18: "selfsigned", 19: "selfsigned", 20: "chain", 21: "chain",
           62: "name", 63: "name", 64: "name"}


def request() -> bytes:
    """Die feste NTS-KE-Anfrage: NTPv4 (Next Protocol, kritisch), AEAD 15, Ende."""
    return struct.pack("!HHH", 0x8001, 2, 0) + struct.pack("!HHH", 0x0004, 2, AEAD_AES_SIV_CMAC_256) \
        + struct.pack("!HH", 0x8000, 0)


class _Reply:
    """Antwort auf request(), stückweise. Liest jeden Datensatz nur einmal: Sonst kostete eine Antwort in vielen kleinen
    Stücken quadratisch Zeit."""

    def __init__(self) -> None:
        self.data = bytearray()
        self.pos = 0
        self.protocol = self.aead = self.cookies = False

    def feed(self, chunk: bytes) -> bool | None:
        """True = brauchbar, False = abgelehnt oder unvollständig, None = noch nicht zu Ende."""
        self.data += chunk
        while len(self.data) - self.pos >= 4:
            kind, size = struct.unpack_from("!HH", self.data, self.pos)
            end = self.pos + 4 + size
            if len(self.data) < end:
                return None
            body = bytes(self.data[self.pos + 4:end])
            self.pos = end
            critical, kind = bool(kind & 0x8000), kind & 0x7FFF
            if kind == 0:
                return self.protocol and self.aead and self.cookies
            if kind == 1:
                self.protocol = body == b"\x00\x00"
            elif kind in (2, 3):              # Fehler, Warnung
                return False
            elif kind == 4:
                self.aead = body == struct.pack("!H", AEAD_AES_SIV_CMAC_256)
            elif kind == 5:
                self.cookies = self.cookies or size > 0
            elif critical and kind not in (6, 7):
                return False
        return None


def parse(data: bytes) -> bool | None:
    """Eine Antwort am Stück, Ergebnis wie _Reply.feed()."""
    return _Reply().feed(data)


def context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()    # bekannte Stellen des Systems, Kette und Name Pflicht
    # Python ab 3.13 verlangt zusätzliche Angaben im Zertifikat, die NTS-Clients nicht verlangen: hier nicht strenger sein.
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.set_alpn_protocols([ALPN])
    return ctx


def _exchange(address: str, port: int, name: str, deadline: notify._Deadline) -> dict:
    """Verbinden, prüfen, anfragen. Gibt das Zertifikat zurück; wirft ssl.SSLError/OSError oder ValueError („nts“)."""
    with deadline.connect((address, port)) as raw:
        with context().wrap_socket(raw, server_hostname=name) as sock:
            cert = sock.getpeercert() or {}
            if sock.selected_alpn_protocol() != ALPN:
                raise ValueError("ALPN")
            sock.sendall(request())
            reply = _Reply()
            while True:
                # Schon empfangene Daten bleiben nach dem Abschalten lesbar: Die Frist gilt auch für sie.
                if deadline.fired:
                    raise TimeoutError
                chunk = sock.recv(4096)
                result = reply.feed(chunk)
                if result:
                    return cert
                if result is False or not chunk or len(reply.data) > MAX_RESPONSE:
                    raise ValueError("Antwort")


def _when(cert: dict, key: str) -> int | None:
    try:
        return int(ssl.cert_time_to_seconds(cert[key]))
    except (KeyError, ValueError, TypeError):
        return None


def check(address: str, name: str, now: float, port: int = PORT, timeout: float = TIMEOUT) -> dict[str, Any]:
    """{"problem": None oder Code aus PROBLEMS, "not_after": Unix-Zeit oder None}. address: geprüfte IP-Adresse, name:
    Name, der im Zertifikat stehen muss. Wirft nie; ein gesperrtes Ziel zählt als „net“, ohne dass etwas hinausgeht."""
    out: dict[str, Any] = {"problem": None, "not_after": None}
    deadline = notify._Deadline(timeout, local_only=True)
    try:
        cert = _exchange(address, port, name, deadline)
    except ssl.SSLCertVerificationError as exc:
        out["problem"] = _VERIFY.get(exc.verify_code, "cert")
    except ssl.SSLError:
        out["problem"] = "net" if deadline.fired else "tls"
    except ValueError:
        out["problem"] = "nts"
    except Exception:  # noqa: BLE001 – Verbindung, Frist, gesperrtes Ziel (notify.DeliveryError)
        out["problem"] = "net"
    else:
        out["not_after"] = _when(cert, "notAfter")
        if out["not_after"] is not None and certwatch.stage((out["not_after"] - now) / 86400, _when(cert, "notBefore"),
                                                            out["not_after"]):
            out["problem"] = "expiring"
    finally:
        deadline.close()
    return out
