"""Client-Konfigurator (1.16): Eingabeprüfung, goldene Ausgaben je Format, Syntaxprüfung mit Bordmitteln
(json, configparser, .reg-Aufbau, YAML-Struktur), Schutz vor eingeschleusten Zeilen und die API."""

import base64
import configparser
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
from _support import JoiningHTTPServer, stop_http_server  # noqa: E402

import apikeys  # noqa: E402
import clientconf  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

BASE = {"servers": "192.168.1.10,zeit2.heim.lan", "shared": "", "fallback": "", "nts": "", "poll": ""}


def params(**over):
    query = dict(BASE)
    query.update(over)
    return clientconf.parse_params(query, nts_available=True)


def fmt(entries, fid):
    return next(entry for entry in entries if entry["id"] == fid)


class InputTest(unittest.TestCase):
    def test_hosts_accepted_and_normalised(self):
        self.assertEqual(clientconf.clean_host("192.168.001.10".replace("001", "1")), "192.168.1.10")
        self.assertEqual(clientconf.clean_host("FD00:0::10"), "fd00::10")
        self.assertEqual(clientconf.clean_host("[fd00::10]"), "fd00::10")
        self.assertEqual(clientconf.clean_host("Zeit.Heim.LAN."), "zeit.heim.lan")
        self.assertEqual(clientconf.clean_host("ntp-1"), "ntp-1")
        self.assertEqual(clientconf.clean_host("a" * 63 + ".lan"), "a" * 63 + ".lan")

    def test_injection_rejected(self):
        bad = ["192.168.1.10\nserver evil", "zeit.lan\r\nNTP=x", 'zeit".lan', "zeit'lan", "zeit.lan;reboot",
               "$(reboot)", "`id`", "zeit lan", "zeit.lan,0x8 evil", "-zeit.lan", "zeit-.lan", "a..b",
               "a" * 64 + ".lan", "x" * 254, "192.168.1.300", "1.2.3", "fd00::10%eth0", "zeit\x00.lan",
               "zeit\\lan", "zeit/lan", "zeit:lan", "ä.lan", "0.0.0.0", "224.0.0.1", "#kommentar", "{a}", "[x]",
               "zeit.lan x"]
        for value in bad:
            with self.subTest(value=value):
                with self.assertRaises(clientconf.ConfigError):
                    clientconf.clean_host(value)

    def test_injection_rejected_in_every_field(self):
        for field in ("servers", "shared", "fallback"):
            for value in ("a.lan\nb", 'a"b', "a;b", "$(id)"):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(clientconf.ConfigError):
                        params(**{field: value})

    def test_limits_and_options(self):
        with self.assertRaises(clientconf.ConfigError):
            params(servers=",".join(f"192.168.1.{i}" for i in range(1, 10)))
        self.assertEqual(len(params(servers=",".join(f"192.168.1.{i}" for i in range(1, 9)))["servers"]), 8)
        with self.assertRaises(clientconf.ConfigError):
            params(servers="a.lan," * 400)
        for poll in ("3", "11", "x", "6.5", "-1"):
            with self.assertRaises(clientconf.ConfigError):
                params(poll=poll)
        self.assertEqual(params(poll="6")["poll"], 6)
        self.assertIsNone(params(poll="")["poll"])
        with self.assertRaises(clientconf.ConfigError):
            params(nts="vielleicht")
        with self.assertRaises(clientconf.ConfigError):
            params(fallback="192.168.1.10")
        # Doppelte Einträge zählen einmal; die gemeinsame Adresse steht nicht zusätzlich in der Liste.
        self.assertEqual(params(servers="a.lan,A.lan,b.lan", shared="b.lan")["servers"], ["a.lan"])

    def test_nts_only_when_active(self):
        with self.assertRaises(clientconf.ConfigError):
            clientconf.parse_params({"servers": "zeit.lan", "nts": "1"}, nts_available=False)
        self.assertTrue(clientconf.parse_params({"servers": "zeit.lan", "nts": "1"}, nts_available=True)["nts"])

    def test_no_server_no_output(self):
        self.assertEqual(clientconf.generate(params(servers="")), [])


class GoldenTest(unittest.TestCase):
    """Feste Eingaben → feste Ausgaben. Ändert sich ein Format, muss es hier bewusst nachgezogen werden."""

    def test_chrony(self):
        out = fmt(clientconf.generate(params()), "chrony")
        self.assertEqual(out["blocks"][0]["code"],
                         "# ntp-gui als Zeitquelle (Client-Konfigurator)\n"
                         "server 192.168.1.10 iburst\n"
                         "server zeit2.heim.lan iburst\n")
        self.assertEqual(out["blocks"][0]["path"], "/etc/chrony/sources.d/ntp-gui.sources")
        self.assertEqual(out["apply"], "sudo chronyc reload sources")
        self.assertEqual(out["check"], "chronyc sources")

    def test_chrony_full(self):
        out = fmt(clientconf.generate(params(shared="zeit.heim.lan", fallback="pool.ntp.org", poll="6", nts="1"),
                                      ntp_port=1123, nts_port=4461), "chrony")
        self.assertEqual(out["blocks"][0]["code"],
                         "# ntp-gui als Zeitquelle (Client-Konfigurator)\n"
                         "pool zeit.heim.lan iburst minpoll 6 maxpoll 6 port 1123 prefer nts ntsport 4461\n"
                         "server 192.168.1.10 iburst minpoll 6 maxpoll 6 port 1123 prefer nts ntsport 4461\n"
                         "server zeit2.heim.lan iburst minpoll 6 maxpoll 6 port 1123 prefer nts ntsport 4461\n"
                         "pool pool.ntp.org iburst maxsources 2\n")
        self.assertIn("authdata", out["check"])

    def test_nts_lines_only_with_nts(self):
        for fid in ("chrony", "ansible", "cloudinit"):
            code = "".join(b["code"] for b in fmt(clientconf.generate(params(poll="6")), fid)["blocks"])
            self.assertNotIn("nts", code.replace("ntp-gui", ""), fid)
        for fid in ("chrony", "ansible", "cloudinit"):
            code = "".join(b["code"] for b in fmt(clientconf.generate(params(nts="1")), fid)["blocks"])
            self.assertIn(" nts", code, fid)
        # timesyncd und Windows können kein NTS: nie eine NTS-Zeile, nur ein Hinweis.
        for fid in ("timesyncd", "windows", "dhcp"):
            entry = fmt(clientconf.generate(params(nts="1")), fid)
            self.assertNotIn("nts", "".join(b["code"] for b in entry["blocks"]).replace("ntp-gui", "").lower())
        self.assertTrue(any("NTS" in n for n in fmt(clientconf.generate(params(nts="1")), "timesyncd")["notes"]))

    def test_timesyncd(self):
        out = fmt(clientconf.generate(params(fallback="pool.ntp.org", poll="7")), "timesyncd")
        code = out["blocks"][0]["code"]
        self.assertEqual(code, "# ntp-gui als Zeitquelle (Client-Konfigurator)\n[Time]\n"
                               "NTP=192.168.1.10 zeit2.heim.lan pool.ntp.org\n"
                               "PollIntervalMinSec=128\nPollIntervalMaxSec=128\n")
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(code)
        self.assertEqual(parser.sections(), ["Time"])
        # Notfall-Quelle zuletzt in NTP= – FallbackNTP= griffe neben NTP= nie.
        self.assertEqual(parser["Time"]["NTP"].split(), ["192.168.1.10", "zeit2.heim.lan", "pool.ntp.org"])
        self.assertNotIn("FallbackNTP", parser["Time"])
        self.assertTrue(any("als Letztes in NTP=" in n for n in out["notes"]))
        self.assertEqual(out["blocks"][0]["path"], "/etc/systemd/timesyncd.conf.d/ntp-gui.conf")
        self.assertEqual(out["check"], "timedatectl timesync-status")

    def test_windows(self):
        out = fmt(clientconf.generate(params(fallback="pool.ntp.org", poll="6")), "windows")
        cmds, reg = out["blocks"]
        self.assertEqual(cmds["code"],
                         "reg add HKLM\\SYSTEM\\CurrentControlSet\\Services\\W32Time\\TimeProviders\\NtpClient "
                         "/v SpecialPollInterval /t REG_DWORD /d 64 /f\n"
                         'w32tm /config /manualpeerlist:"192.168.1.10,0x9 zeit2.heim.lan,0x9 pool.ntp.org,0xb" '
                         "/syncfromflags:manual /update\n"
                         "w32tm /resync /force\n")
        self.assertEqual(reg["code"],
                         "Windows Registry Editor Version 5.00\n\n"
                         "[HKEY_LOCAL_MACHINE\\SYSTEM\\CurrentControlSet\\Services\\W32Time\\Parameters]\n"
                         '"Type"="NTP"\n'
                         '"NtpServer"="192.168.1.10,0x9 zeit2.heim.lan,0x9 pool.ntp.org,0xb"\n\n'
                         "[HKEY_LOCAL_MACHINE\\SYSTEM\\CurrentControlSet\\Services\\W32Time\\TimeProviders\\"
                         "NtpClient]\n"
                         '"SpecialPollInterval"=dword:00000040\n')
        self.assertTrue(reg["crlf"])
        self.assertEqual(reg["filename"], "ntp-gui.reg")
        self.assertEqual(out["check"], "w32tm /query /status && w32tm /query /peers")
        self.assertTrue(any("Gruppenrichtlinie" in n and "Windows-Zeitdienst" in n for n in out["notes"]))

    def test_windows_flags(self):
        # 0x8 Client-Modus für alle, 0x2 (UseAsFallbackOnly) nur für die Notfall-Quelle, nie 0x4 (SymmetricActive).
        for poll in ("", "6"):
            peers = clientconf._w32_peers(params(fallback="pool.ntp.org", poll=poll)).split()
            flags = {entry.split(",")[0]: int(entry.split(",")[1], 16) for entry in peers}
            for host, flag in flags.items():
                self.assertFalse(flag & 0x4, host)
                self.assertTrue(flag & 0x8, host)
            self.assertTrue(flags["pool.ntp.org"] & 0x2)
            self.assertFalse(flags["192.168.1.10"] & 0x2)
        self.assertIn("pool.ntp.org,0xa", clientconf._w32_peers(params(fallback="pool.ntp.org")))

    def test_windows_without_poll(self):
        out = fmt(clientconf.generate(params()), "windows")
        self.assertNotIn("SpecialPollInterval", out["blocks"][0]["code"] + out["blocks"][1]["code"])
        self.assertIn('"192.168.1.10,0x8 zeit2.heim.lan,0x8"', out["blocks"][0]["code"])

    def test_reg_format(self):
        """.reg: Kopfzeile, Abschnitte in eckigen Klammern, nur "Name"="Wert" bzw. "Name"=dword:8 Hex-Ziffern."""
        import re
        reg = fmt(clientconf.generate(params(poll="10", shared="zeit.heim.lan")), "windows")["blocks"][1]["code"]
        lines = reg.split("\n")
        self.assertEqual(lines[0], "Windows Registry Editor Version 5.00")
        self.assertEqual(lines[1], "")
        value = re.compile(r'"[A-Za-z]+"=(?:"(?:[^"\\]|\\.)*"|dword:[0-9a-f]{8})')
        for line in lines[2:]:
            if not line:
                continue
            self.assertTrue(line.startswith("[HKEY_LOCAL_MACHINE\\") and line.endswith("]") or value.fullmatch(line),
                            line)
        self.assertIn('"SpecialPollInterval"=dword:00000400', reg)
        self.assertEqual(clientconf.reg_escape('a\\b"c'), 'a\\\\b\\"c')
        with self.assertRaises(clientconf.ConfigError):
            clientconf.reg_escape("a\nb")

    def test_cloudinit(self):
        out = fmt(clientconf.generate(params(shared="zeit.heim.lan", fallback="pool.ntp.org")), "cloudinit")
        self.assertEqual(out["blocks"][0]["code"],
                         "#cloud-config\nntp:\n  enabled: true\n  ntp_client: chrony\n"
                         '  pools:\n    - "zeit.heim.lan"\n'
                         '  servers:\n    - "192.168.1.10"\n    - "zeit2.heim.lan"\n')
        self.assertEqual(simple_yaml(out["blocks"][0]["code"]),
                         {"ntp": {"enabled": "true", "ntp_client": "chrony", "pools": ["zeit.heim.lan"],
                                  "servers": ["192.168.1.10", "zeit2.heim.lan"]}})

    def test_cloudinit_nts(self):
        code = fmt(clientconf.generate(params(nts="1")), "cloudinit")["blocks"][0]["code"]
        self.assertEqual(code,
                         "#cloud-config\nntp:\n  enabled: false\nwrite_files:\n"
                         "  - path: /etc/chrony/sources.d/ntp-gui.sources\n"
                         '    permissions: "0644"\n    content: |\n'
                         "      # ntp-gui als Zeitquelle (Client-Konfigurator)\n"
                         "      server 192.168.1.10 iburst nts\n"
                         "      server zeit2.heim.lan iburst nts\n"
                         "runcmd:\n  - [chronyc, reload, sources]\n")

    def test_ansible(self):
        out = fmt(clientconf.generate(params()), "ansible")
        self.assertEqual(out["blocks"][0]["code"],
                         "- name: ntp-gui als Zeitquelle\n"
                         "  hosts: all\n"
                         "  become: true\n"
                         "  tasks:\n"
                         "    - name: chrony-Drop-in für ntp-gui\n"
                         "      ansible.builtin.copy:\n"
                         "        dest: /etc/chrony/sources.d/ntp-gui.sources\n"
                         "        owner: root\n"
                         "        group: root\n"
                         '        mode: "0644"\n'
                         "        content: |\n"
                         "          # ntp-gui als Zeitquelle (Client-Konfigurator)\n"
                         "          server 192.168.1.10 iburst\n"
                         "          server zeit2.heim.lan iburst\n"
                         "      notify: chrony Quellen neu laden\n"
                         "  handlers:\n"
                         "    - name: chrony Quellen neu laden\n"
                         "      ansible.builtin.command: chronyc reload sources\n"
                         "      changed_when: true\n")
        self.assertIn("chronyc sources", out["check"])

    def test_dhcp(self):
        out = fmt(clientconf.generate(params(servers="192.168.1.10,192.168.1.11,fd00::10,zeit.heim.lan")), "dhcp")
        blocks = {b["title"]: b["code"] for b in out["blocks"]}
        self.assertEqual(blocks["dnsmasq / Pi-hole"],
                         "# ntp-gui per DHCP (dnsmasq, Pi-hole)\n"
                         "dhcp-option=option:ntp-server,192.168.1.10,192.168.1.11\n"
                         "dhcp-option=option6:ntp-server,[fd00::10]\n")
        self.assertEqual(blocks["ISC dhcpd"],
                         "# dhcpd.conf\noption ntp-servers 192.168.1.10, 192.168.1.11;\n"
                         "# dhcpd6.conf\noption dhcp6.sntp-servers fd00::10;\n")
        self.assertEqual(json.loads(blocks["Kea DHCPv4"]),
                         {"Dhcp4": {"option-data": [{"name": "ntp-servers", "data": "192.168.1.10, 192.168.1.11"}]}})
        self.assertEqual(json.loads(blocks["Kea DHCPv6"]),
                         {"Dhcp6": {"option-data": [{"name": "sntp-servers", "data": "fd00::10"}]}})
        self.assertTrue(any("zeit.heim.lan" in n for n in out["notes"]))
        self.assertEqual(out["check"].split("\n"),
                         ["dnsmasq --test", "dhcpd -t -cf /etc/dhcp/dhcpd.conf",
                          "dhcpd -6 -t -cf /etc/dhcp/dhcpd6.conf", "kea-dhcp4 -t /etc/kea/kea-dhcp4.conf",
                          "kea-dhcp6 -t /etc/kea/kea-dhcp6.conf"])

    def test_dhcp_check_only_ipv6(self):
        out = fmt(clientconf.generate(params(servers="zeit.lan", shared="fd00::1")), "dhcp")
        self.assertEqual([b["title"] for b in out["blocks"]], ["dnsmasq / Pi-hole", "ISC dhcpd", "Kea DHCPv6"])
        lines = out["check"].split("\n")
        self.assertEqual(lines, ["dnsmasq --test", "dhcpd -6 -t -cf /etc/dhcp/dhcpd6.conf",
                                 "kea-dhcp6 -t /etc/kea/kea-dhcp6.conf"])
        self.assertNotIn("dhcpd.conf", out["check"])
        self.assertNotIn("kea-dhcp4", out["check"])
        self.assertNotIn("·", out["check"])
        # Jede Zeile ist für sich ein Befehl ohne Trennzeichen dazwischen.
        for line in lines:
            self.assertRegex(line, r"^[a-z0-9-]+( --?[0-9A-Za-z]+| /[\w./-]+)*$")

    def test_dhcp_check_only_ipv4(self):
        out = fmt(clientconf.generate(params(servers="192.168.1.10")), "dhcp")
        self.assertNotIn("dhcpd6", out["check"])
        self.assertNotIn("kea-dhcp6", out["check"])

    def test_port_note_everywhere_ntp_is_written(self):
        p = params(servers="192.168.1.10")
        entries = {e["id"]: e for e in clientconf.generate(p, ntp_port=1123)}
        for fid in ("timesyncd", "windows", "cloudinit", "dhcp"):
            self.assertTrue(any("1123" in n for n in entries[fid]["notes"]), fid)
        self.assertIn("port 1123", entries["chrony"]["blocks"][0]["code"])
        for fid, entry in {e["id"]: e for e in clientconf.generate(p)}.items():
            self.assertFalse(any("lauscht auf" in n for n in entry["notes"]), fid)
        # Mit NTS legt cloud-init das chrony-Drop-in ab – der Port steht dort, ein Hinweis entfällt.
        nts = fmt(clientconf.generate(params(servers="192.168.1.10", nts="1"), ntp_port=1123), "cloudinit")
        self.assertIn("port 1123", nts["blocks"][0]["code"])
        self.assertFalse(any("lauscht auf" in n for n in nts["notes"]))

    def test_dhcp_without_ip(self):
        out = fmt(clientconf.generate(params(servers="zeit.heim.lan")), "dhcp")
        self.assertEqual(out["blocks"], [])
        self.assertIn("IP", out["notes"][0])

    def test_every_format_has_check_and_no_device_cli(self):
        entries = clientconf.generate(params(servers="192.168.1.10"))
        self.assertEqual([e["id"] for e in entries], list(clientconf.FORMATS))
        text = json.dumps(entries)
        for entry in entries:
            self.assertTrue(entry["check"], entry["id"])
        for cli in ("/ip dhcp-server", "uci set", "configure terminal", "set system ntp"):
            self.assertNotIn(cli, text)

    @unittest.skipUnless(shutil.which("chronyd"), "chronyd fehlt (im Containertest geprüft)")
    def test_chronyd_accepts_output(self):
        code = fmt(clientconf.generate(params(shared="zeit.heim.lan", fallback="pool.ntp.org", poll="6",
                                              nts="1")), "chrony")["blocks"][0]["code"]
        with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as fh:
            fh.write(code)
        try:
            result = subprocess.run(["chronyd", "-p", "-f", fh.name], capture_output=True, text=True, timeout=10,
                                    check=False)
        finally:
            os.unlink(fh.name)
        if result.returncode and "Permission denied" in result.stderr:
            # AppArmor-Profil des Hosts (z. B. GitHub-Runner) erlaubt chronyd kein /tmp –
            # der Container-Test prüft die erzeugte Konfiguration dann im Image.
            self.skipTest("chronyd darf die Testdatei nicht lesen (AppArmor)")
        self.assertEqual(result.returncode, 0, result.stderr)


def simple_yaml(text):
    """Sehr kleiner Leser nur für die Struktur der cloud-init-Ausgabe: Abschnitte, Schlüssel und Listen."""
    root: dict = {}
    section = key = None
    for line in text.split("\n"):
        if not line or line.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip()
        if indent == 0:
            section = body.rstrip(":")
            root[section] = {}
        elif indent == 2:
            name, _, value = body.partition(":")
            key = name
            root[section][key] = value.strip() if value.strip() else []
        elif indent == 4 and body.startswith("- "):
            root[section][key].append(json.loads(body[2:]))
        else:
            raise AssertionError(f"unerwartete Zeile: {line!r}")
    return root


class ApiPayloadTest(unittest.TestCase):
    def test_payload_and_peers(self):
        peers = [{"name": "Keller", "url": "https://zeit2.heim.lan:8080/", "key": "k"},
                 {"name": "Bad", "url": "http://[fd00::20]/"},
                 {"name": "Kaputt", "url": "nicht-url"}]
        cfg = {"ntp_port": 123, "nts_server_enable": False, "nts_server_port": 4460}
        data = clientconf.api_payload({"servers": "192.168.1.10"}, cfg, peers)
        self.assertEqual(data["peers"], [{"name": "Keller", "host": "zeit2.heim.lan", "ntp": "none"},
                                         {"name": "Bad", "host": "fd00::20", "ntp": "none"}])
        self.assertNotIn("key", json.dumps(data["peers"]))
        self.assertFalse(data["nts"]["available"])
        self.assertEqual(len(data["formats"]), len(clientconf.FORMATS))
        with self.assertRaises(clientconf.ConfigError):
            clientconf.api_payload({"servers": "192.168.1.10", "nts": "1"}, cfg, [])
        with self.assertRaises(clientconf.ConfigError):
            clientconf.api_payload({"servers": "192.168.1.10", "format": "cisco"}, cfg, [])
        only = clientconf.api_payload({"servers": "192.168.1.10", "format": "dhcp"}, cfg, [])
        self.assertEqual([f["id"] for f in only["formats"]], ["dhcp"])

    def test_nts_available_needs_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            cert, key = os.path.join(tmp, "c.pem"), os.path.join(tmp, "k.pem")
            cfg = {"nts_server_enable": True, "nts_server_cert": cert, "nts_server_key": key,
                   "nts_server_name": "zeit.heim.lan"}
            self.assertFalse(clientconf.nts_available(cfg))
            for path in (cert, key):
                Path(path).write_text("x")
            self.assertTrue(clientconf.nts_available(cfg))
            self.assertFalse(clientconf.nts_available({**cfg, "nts_server_enable": False}))
            data = clientconf.api_payload({"servers": "zeit.heim.lan", "nts": "1"}, cfg, [])
            self.assertEqual(data["nts"]["name"], "zeit.heim.lan")
            self.assertIn(" nts", fmt(data["formats"], "chrony")["blocks"][0]["code"])


class OwnCaTest(unittest.TestCase):
    """Eigene Zertifizierungsstelle: CA-Datei und Vertrauenszeile dazu, Quellen-Datei unverändert an erster Stelle."""
    PEM = "-----BEGIN CERTIFICATE-----\nTUlJQg==\n-----END CERTIFICATE-----\n"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cfg = {"nts_server_enable": True, "nts_server_cert": settings.FIELDS["nts_server_cert"]["default"],
                    "nts_server_key": settings.FIELDS["nts_server_key"]["default"], "nts_server_name": "zeit.heim.lan",
                    "nts_own_ca": True}
        patch = mock.patch.dict(os.environ, {"NTPGUI_RUN_DIR": self.tmp, "NTPGUI_NTS_CERT_DIR": self.tmp + "/nts-certs"})
        patch.start()
        self.addCleanup(patch.stop)

    def ready(self):
        Path(self.tmp, "ntp-gui-ca.crt").write_text(self.PEM)
        os.mkdir(self.tmp + "/nts-certs")
        for name in ("server.crt", "server.key"):
            Path(self.tmp, "nts-certs", name).write_text("x")

    def payload(self, **over):
        return clientconf.api_payload({"servers": "zeit.heim.lan", "nts": "1", **over}, {**self.cfg}, [])

    def test_blocks(self):
        self.assertFalse(clientconf.nts_available(self.cfg))
        self.ready()
        self.assertTrue(clientconf.nts_available(self.cfg))
        data = self.payload()
        self.assertIs(data["nts"]["own_ca"], True)
        blocks = fmt(data["formats"], "chrony")["blocks"]
        self.assertIn("server zeit.heim.lan", blocks[0]["code"])
        self.assertNotIn("ntstrustedcerts", blocks[0]["code"], "in sources.d wirkungslos")
        text = "\n".join(b["code"] for b in blocks)
        self.assertIn(self.PEM.strip(), text)
        self.assertIn("ntstrustedcerts /etc/chrony/ntp-gui-ca.crt", text)
        self.assertIn("/etc/chrony/conf.d/ntp-gui-nts.conf", json.dumps(blocks))
        self.assertIn("systemctl restart chrony", json.dumps(fmt(data["formats"], "chrony")))
        for name in ("cloudinit", "ansible"):
            text = json.dumps(fmt(data["formats"], name))
            for part in ("/etc/chrony/ntp-gui-ca.crt", "ntstrustedcerts", "0644", "TUlJQg=="):
                self.assertIn(part, text, name)

    def test_changed_name_until_reissued(self):
        """Neuer Name, altes Zertifikat: Gültig ist noch der alte, und der Konfigurator sagt es."""
        self.ready()
        self.cfg["nts_server_name"] = "neu.heim.lan"
        self.assertEqual(self.payload()["nts"]["name"], "neu.heim.lan", "noch kein Zustand: die Einstellung")
        Path(self.tmp, "nts-own.json").write_text(json.dumps({"state": "name_changed", "name": "zeit.heim.lan"}))
        for server, wrong in (("zeit.heim.lan", False), ("neu.heim.lan", True)):
            data = self.payload(servers=server)
            self.assertEqual(data["nts"]["name"], "zeit.heim.lan")
            for name in ("chrony", "cloudinit", "ansible"):
                with self.subTest(server=server, name=name):
                    notes = " ".join(fmt(data["formats"], name)["notes"])
                    self.assertIn("gilt noch für zeit.heim.lan. Stell es zuerst neu aus.", notes)
                    self.assertEqual("gilt nur für zeit.heim.lan" in notes, wrong)
                    self.assertNotIn("gilt nur für neu", notes)
        self.assertNotIn("neu aus", json.dumps(self.payload(nts="")["formats"]))

    def test_nothing_extra_without_nts_or_with_files(self):
        self.ready()
        self.assertNotIn("BEGIN CERTIFICATE", json.dumps(self.payload(nts="")["formats"]))
        self.cfg["nts_own_ca"] = False
        cert, key = (os.path.join(self.tmp, "nts-certs", n) for n in ("server.crt", "server.key"))
        self.cfg.update(nts_server_cert=cert, nts_server_key=key)
        data = self.payload()
        self.assertIs(data["nts"]["own_ca"], False)
        text = json.dumps(data["formats"], ensure_ascii=False)
        self.assertNotIn("ntp-gui-nts.conf", text)
        self.assertNotIn("BEGIN CERTIFICATE", text)
        self.assertIn("Bei einem selbst signierten Zertifikat", text, "der bisherige Hinweis bleibt")

    def test_only_a_certificate_is_ever_handed_out(self):
        self.ready()
        Path(self.tmp, "ntp-gui-ca.crt").write_text("-----BEGIN PRIVATE KEY-----\nR0VIRUlN\n-----END PRIVATE KEY-----\n" + self.PEM)
        self.assertNotIn("PRIVATE", json.dumps(self.payload()))


class RouteTest(unittest.TestCase):
    """GET mit Leserecht; ohne Anmeldung 401; ungültige Eingaben 400; keine Schreibroute."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.password = "pw-" + "x" * 9
        cls.patches = [
            mock.patch.object(settings, "DATA_DIR", cls.tmp.name),
            mock.patch.object(settings, "SETTINGS_FILE", os.path.join(cls.tmp.name, "settings.json")),
            mock.patch.object(server, "RUN_DIR", cls.tmp.name),
            mock.patch.dict(os.environ, {"WEB_USER": "admin", "WEB_PASSWORD": cls.password}),
        ]
        for patch in cls.patches:
            patch.start()
        os.environ.pop("WEB_READONLY", None)
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.httpd = JoiningHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.read_id, cls.read_key = apikeys.create("Lesen", "read")

    @classmethod
    def tearDownClass(cls):
        stop_http_server(cls.httpd)
        for patch in reversed(cls.patches):
            patch.stop()
        store.close_all()
        apikeys._READY["db"] = None
        apikeys.clear_cache()
        server.AUTH_CACHE.clear()
        cls.tmp.cleanup()

    def get(self, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        conn.request("GET", path, headers=headers or {})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(raw)
        except ValueError:
            return resp.status, raw

    def auth(self):
        return {"Authorization": f"Bearer {self.read_key}"}

    def test_read_scope(self):
        query = urlencode({"servers": "192.168.1.10", "poll": "6"})
        self.assertEqual(self.get(f"/api/clients/config?{query}")[0], 401)
        status, data = self.get(f"/api/v1/clients/config?{query}", self.auth())
        self.assertEqual(status, 200)
        self.assertEqual(data["params"]["servers"], ["192.168.1.10"])
        self.assertIn("minpoll 6", fmt(data["formats"], "chrony")["blocks"][0]["code"])

    def test_injection_400(self):
        for value in ("192.168.1.10\nserver x", 'a"b', "a;b", "$(id)"):
            status, data = self.get("/api/v1/clients/config?" + urlencode({"servers": value}), self.auth())
            self.assertEqual(status, 400, value)
            self.assertEqual(data["code"], "VALIDATION")
            self.assertNotIn("\n", data["error"])

    def test_no_peer_key_in_response(self):
        secret = "ntpg_" + "k" * 32
        rows = [{"id": "a1", "name": "Keller", "url": "https://zeit2.heim.lan/", "key": secret,
                 "created": 1.0, "updated": 1.0, "tolerance_ms": None, "slot": 1}]
        with mock.patch.object(server.peers, "list_raw", return_value=rows), \
                mock.patch.object(clientconf, "api_payload", wraps=clientconf.api_payload) as spy:
            status, data = self.get("/api/v1/clients/config?" + urlencode({"servers": "192.168.1.10"}), self.auth())
        self.assertEqual(status, 200)
        self.assertEqual(data["peers"], [{"name": "Keller", "host": "zeit2.heim.lan", "ntp": "none"}])
        self.assertNotIn(secret, json.dumps(data))
        # Der Schlüssel erreicht den Konfigurator gar nicht erst.
        self.assertNotIn(secret, json.dumps(spy.call_args.args[2]))

    def test_nts_off_400(self):
        status, _ = self.get("/api/v1/clients/config?" + urlencode({"servers": "zeit.lan", "nts": "1"}), self.auth())
        self.assertEqual(status, 400)


JS = Path(__file__).resolve().parents[1] / "app" / "static" / "js"


def _mod(path):
    return json.dumps((JS / path).resolve().as_uri())


@unittest.skipUnless(shutil.which("node"), "node fehlt")
class FrontendTest(unittest.TestCase):
    """Konfigurator-Seite im JS-Interpreter mit dem DOM-Ersatz aus test_frontend_states."""

    def run_js(self, body):
        from test_frontend_states import DOM
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dom.mjs").write_text(DOM, encoding="utf-8")
            script = Path(tmp) / "run.mjs"
            script.write_text('import { text, withAttr, ctx } from "./dom.mjs";\n' + body, encoding="utf-8")
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_pure_helpers(self):
        out = self.run_js(f"""
const cc = await import({_mod("pages/clientconf.js")});
const state = {{ own: true, ownAddr: "192.168.1.10", peers: {{ "zeit2.lan": true, "zeit3.lan": false }},
  extra: " a.lan, b.lan  192.168.1.10", shared: "", fallback: "pool.ntp.org", nts: true, poll: "6" }};
console.log(JSON.stringify({{
  list: cc.serverList(state),
  query: cc.configQuery(state, false),
  queryNts: cc.configQuery(state, true),
  crlf: cc.downloadText({{ code: "a\\nb\\n", crlf: true }}),
  lf: cc.downloadText({{ code: "a\\nb\\n", crlf: false }}),
  seen: cc.deviceSeen("192.168.1.50", [{{ address: "192.168.1.50", ntp_last_rx: 12 }}], {{}}, 1000),
  seenMon: cc.deviceSeen("192.168.1.51", [], {{ "192.168.1.51": {{ last_seen: 990 }} }}, 1000),
  unseen: cc.deviceSeen("192.168.1.52", [], {{}}, 1000),
  monNoClock: cc.deviceSeen("192.168.1.51", [], {{ "192.168.1.51": {{ last_seen: 990 }} }}, null),
  snap: (() => {{
    const ui = {{ visit: 1 }};
    const first = cc.snapshotFor(ui, ["192.168.1.1"], false);   // Messung lädt noch: keine Momentaufnahme
    const a = cc.snapshotFor(ui, ["192.168.1.1"], true);
    const again = cc.snapshotFor(ui, ["192.168.1.1", "192.168.1.2"], true);   // Neuzeichnen: bleibt
    ui.visit = 2;   // Seite verlassen und wieder betreten
    const b = cc.snapshotFor(ui, ["192.168.1.1", "192.168.1.2"], true);
    return {{ first, a, again, b }};
  }})(),
  fresh: cc.newSince(["192.168.1.1"], ["192.168.1.1", "192.168.1.2", "192.168.1.2"]),
}}));
""")
        self.assertEqual(out["list"], ["192.168.1.10", "zeit2.lan", "a.lan", "b.lan"])
        self.assertNotIn("nts", out["query"])
        self.assertIn("nts=1", out["queryNts"])
        self.assertIn("poll=6", out["query"])
        self.assertEqual(out["crlf"], "a\r\nb\r\n")
        self.assertEqual(out["lf"], "a\nb\n")
        self.assertEqual(out["seen"], {"seen": True, "age": 12})
        self.assertEqual(out["seenMon"], {"seen": True, "age": 10})
        self.assertEqual(out["unseen"], {"seen": False})
        self.assertEqual(out["monNoClock"], {"seen": True, "age": None})
        self.assertEqual(out["snap"], {"first": None, "a": ["192.168.1.1"], "again": ["192.168.1.1"],
                                       "b": ["192.168.1.1", "192.168.1.2"]})
        self.assertEqual(out["fresh"], ["192.168.1.2"])

    def test_page_renders_formats_errors_and_nts_offer(self):
        payload = clientconf.api_payload({"servers": "192.168.1.10"}, {"ntp_port": 123}, [
            {"name": "Keller", "url": "https://zeit2.heim.lan/"}])
        out = self.run_js(f"""
const clients = await import({_mod("pages/clients.js")});
const i18n = await import({_mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8")))}, en: {{}} }}, "de");
const P = {json.dumps(payload)};
const status = {{ system: {{ time: 1783000000, addresses: ["192.168.1.10"] }}, serverstats: {{}},
  clients: [{{ address: "192.168.1.77", ntp_last_rx: 5 }}] }};
const ok = clients.render(ctx({{ status, subpath: "einrichten/linux", data: () => P }}));
const ui = {{ clientconf: null }};
const win = clients.render(ctx({{ status, subpath: "einrichten/windows", uiState: {{ clientconf: {{ own: true,
  ownAddr: "192.168.1.10", peers: {{}}, extra: "", shared: "", nts: false, poll: "", fallback: "", format: "windows",
  device: "192.168.1.77" }} }}, data: () => P }}));
const bad = clients.render(ctx({{ status, subpath: "einrichten/linux", data: () => undefined,
  dataError: () => ({{ status: 400, message: "Server: ungültig" }}) }}));
console.log(JSON.stringify({{ ok: text(ok), win: text(win), bad: text(bad),
  pressed: withAttr(ok, "aria-pressed", "true").map((n) => n.textContent) }}));
""")
        self.assertIn("server 192.168.1.10 iburst", out["ok"])
        self.assertIn("/etc/chrony/sources.d/ntp-gui.sources", out["ok"])
        self.assertIn("chronyc sources", out["ok"])
        self.assertIn("Herunterladen", out["ok"])
        self.assertIn("zeit2.heim.lan", out["ok"])
        self.assertIn("NTS ist auf diesem Server aus", out["ok"])
        self.assertNotIn("Mit NTS", out["ok"])
        self.assertEqual(out["pressed"], ["chrony"])
        self.assertIn("alle 64 s (2^6)", out["ok"].replace("\u00a0", " "))
        self.assertIn("w32tm /query /status", out["win"])
        self.assertIn("fragt diesen Server", out["win"])
        self.assertIn("Server: ungültig", out["bad"])

    def test_page_uses_passive_measurement(self):
        # Ein Gerät, das nur die passive Messung kennt (nicht in status.clients): „fragt schon“ und „neu“.
        payload = clientconf.api_payload({"servers": "192.168.1.10"}, {"ntp_port": 123}, [])
        out = self.run_js(f"""
const clients = await import({_mod("pages/clients.js")});
const i18n = await import({_mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8")))}, en: {{}} }}, "de");
const P = {json.dumps(payload)};
let mon = {{ available: true, clients: {{ "192.168.1.60": {{ last_seen: 1782999970 }} }} }};
const asked = [];
const data = (key, url) => {{ asked.push(key); return key === "clientoffsets" ? mon : P; }};
const status = {{ system: {{ time: 1783000000, addresses: ["192.168.1.10"] }}, serverstats: {{}}, clients: [] }};
const conf = {{ own: true, ownAddr: "192.168.1.10", peers: {{}}, extra: "", shared: "", nts: false, poll: "",
  fallback: "", format: "chrony", device: "192.168.1.60" }};
const uiState = {{ clientconf: conf, visit: 3 }};
const first = clients.render(ctx({{ status, subpath: "einrichten/linux", uiState, data }}));
mon = {{ available: true, clients: {{ ...mon.clients, "192.168.1.61": {{ last_seen: 1782999990 }} }} }};
const second = clients.render(ctx({{ status, subpath: "einrichten/linux", uiState, data }}));
const seen = (root) => text(root).split("Neu seit")[0];
const fresh = (root) => text(root).split("Neu seit")[1];
console.log(JSON.stringify({{ seen: seen(first), firstNew: fresh(first), secondNew: fresh(second),
  asked: asked.includes("clientoffsets") }}));
""")
        self.assertTrue(out["asked"])
        self.assertIn("fragt diesen Server", out["seen"])
        self.assertIn("30", out["seen"])
        self.assertNotIn("192.168.1.60", out["firstNew"])
        self.assertIn("192.168.1.61", out["secondNew"])
        self.assertNotIn("192.168.1.60", out["secondNew"])

    def test_stored_instance_address_prefills_configurator(self):
        # Die unter „Eigene Geräte“ gespeicherte Adresse füllt „Diese Instanz“ vor und hakt sie an – auch wenn sie
        # erst nach dem ersten Zeichnen ankommt. Ein von Hand gesetzter Haken bleibt, wie er ist.
        payload = clientconf.api_payload({"servers": "192.168.1.10"}, {"ntp_port": 123}, [])
        out = self.run_js(f"""
const clients = await import({_mod("pages/clients.js")});
const i18n = await import({_mod("i18n.js")});
i18n._setCatalogs({{ de: {json.dumps(json.loads((JS.parent / "i18n" / "de.json").read_text(encoding="utf-8")))}, en: {{}} }}, "de");
const P = {json.dumps(payload)};
const status = {{ system: {{ time: 1783000000, addresses: [] }}, serverstats: {{}}, clients: [] }};
const stored = (ip) => (key) => (key === "owndevices:86400" ? (ip === undefined ? undefined : {{ server_ip: ip, devices: [] }}) : P);
const asked = [];
const spy = (key, url) => {{ asked.push([key, url]); return stored("192.168.1.10")(key); }};
const a = {{}};
const first = clients.render(ctx({{ status, subpath: "einrichten/linux", uiState: a, data: spy }}));
const late = {{}};
clients.render(ctx({{ status, subpath: "einrichten/linux", uiState: late, data: stored(undefined) }}));
const lateBefore = {{ ...late.clientconf }};
const lateRoot = clients.render(ctx({{ status, subpath: "einrichten/linux", uiState: late, data: stored("192.168.1.20") }}));
const touched = {{}};
clients.render(ctx({{ status, subpath: "einrichten/linux", uiState: touched, data: stored(undefined) }}));
touched.clientconf.ownTouched = true;
clients.render(ctx({{ status, subpath: "einrichten/linux", uiState: touched, data: stored("192.168.1.20") }}));
const none = {{}};
const noneRoot = clients.render(ctx({{ status, subpath: "einrichten/linux", uiState: none, data: stored("") }}));
const main = clients.render(ctx({{ status, subpath: "einrichten/router", uiState: {{}}, data: stored("192.168.1.10") }}));
console.log(JSON.stringify({{ a: a.clientconf, first: text(first), lateBefore, late: late.clientconf,
  lateText: text(lateRoot), touched: touched.clientconf, none: none.clientconf, noneText: text(noneRoot),
  main: text(main), asked: asked.filter(([k]) => k.startsWith("owndevices")) }}));
""")
        self.assertEqual((out["a"]["ownAddr"], out["a"]["own"]), ("192.168.1.10", True))
        self.assertIn("server 192.168.1.10 iburst", out["first"])
        self.assertIn("Die Adresse stammt aus „Eigene Geräte“", out["first"])
        self.assertIn("Dauerhaft dort ändern", out["first"])
        self.assertEqual(out["asked"], [["owndevices:86400", "/api/owndevices?range=86400"]])
        self.assertEqual((out["lateBefore"]["ownAddr"], out["lateBefore"]["own"]), ("", False))
        self.assertEqual((out["late"]["ownAddr"], out["late"]["own"]), ("192.168.1.20", True))
        self.assertEqual((out["touched"]["ownAddr"], out["touched"]["own"]), ("192.168.1.20", False))
        self.assertEqual((out["none"]["ownAddr"], out["none"]["own"]), ("", False))
        self.assertIn("Speichere die Adresse unter „Eigene Geräte“", out["noneText"])
        # Die Schnipsel unter „Im Router, für alle“ nutzen dieselbe Adresse.
        self.assertIn("Adresse dieses Servers: 192.168.1.10", out["main"])
        self.assertIn("server 192.168.1.10 iburst", out["main"])

    def test_nts_name_fills_unknown_address(self):
        # Adresse unbekannt: „Mit NTS“ trägt den Namen aus dem Zertifikat ein und hakt „Dieser Server“ mit an. Ein von Hand
        # gesetzter Haken bleibt, wie er ist.
        payload = clientconf.api_payload({}, {"ntp_port": 123}, [])
        payload["nts"] = {"available": True, "name": "zeit.example.com", "port": 4460, "own_ca": True}
        out = self.run_js(f"""
Element.prototype.addEventListener = function (type, fn) {{ if (type === "change") this.change = fn; }};
const clients = await import({_mod("pages/clients.js")});
const P = {json.dumps(payload)};
const status = {{ system: {{ time: 1783000000, addresses: [] }}, serverstats: {{}}, clients: [] }};
const data = (key) => (key.startsWith("owndevices") ? {{ server_ip: "", devices: [] }} : P);
const run = (touched) => {{
  const uiState = {{}};
  const draw = () => clients.render(ctx({{ status, subpath: "einrichten/linux", uiState, data }}));
  draw();
  uiState.clientconf.ownTouched = touched;
  const [, nts] = withAttr(draw(), "type", "checkbox");
  nts.checked = true;
  nts.change();
  return uiState.clientconf;
}};
console.log(JSON.stringify([run(false), run(true)]));
""")
        self.assertEqual([(s["nts"], s["ownAddr"], s["own"]) for s in out],
                         [(True, "zeit.example.com", True), (True, "zeit.example.com", False)])

    def test_own_row_has_the_same_max_width_as_the_fields(self):
        css = (JS.parent / "app.css").read_text(encoding="utf-8")
        rule = re.search(r"\.clientconf-own \{([^}]*)\}", css)
        self.assertIsNotNone(rule)
        self.assertIn("max-width: 460px", rule.group(1))
        # Haken mit Beschriftung: mindestens 24 px Tippfläche (auch bei mehr Kontrast und im Kontrastmodus).
        check = re.search(r"\.clientconf-check \{([^}]*)\}", css)
        self.assertIn("min-height: 24px", check.group(1))
        base = re.search(r'input\[type="text"\], input\[type="number"\][^{]*\{([^}]*)\}', css)
        self.assertIn("max-width: 460px", base.group(1))
        jump = (JS / "pages" / "owndevices.js").read_text(encoding="utf-8")
        self.assertIn('ANCHOR = "eigene-geraete"', jump)


if __name__ == "__main__":
    unittest.main()
