"""Installationsskripte unter scripts/: laufen mit nachgestellten Befehlen in einem Wegwerfordner."""
import os
import pty
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import netgps  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GPS, INSTALL = ROOT / "scripts" / "gps-geraet.sh", ROOT / "scripts" / "install.sh"
SERVER, OWN = "192.0.2.10", "192.0.2.20"


class ScriptCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="skript-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.bin, self.log = self.dir / "bin", self.dir / "befehle.log"
        self.bin.mkdir()
        self.command("id", "echo 0")
        self.command("hostname", f"echo {OWN}")
        self.command("sleep", "exit 0")
        for name in ("apt-get", "systemctl", "iw", "udevadm", "modprobe"):
            self.command(name, "exit 0")
        self.command("docker", "exit 0")

    def command(self, name, body):
        path = self.bin / name
        path.write_text(f'#!/bin/bash\necho "{name} $*" >>"{self.log}"\n{body}\n', encoding="utf-8")
        path.chmod(0o755)

    def call(self, script, *args, **env):
        done = subprocess.run(["bash", str(script), *args], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                              start_new_session=True, env={"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.dir), **env})
        return done.returncode, done.stdout + done.stderr

    def dialog(self, script, answers, *args, **env):
        """Mit Terminal: beantwortet die Nachfragen der Reihe nach."""
        pid, fd = pty.fork()
        if not pid:
            os.execvpe("bash", ["bash", str(script), *args], {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.dir), **env})
        os.write(fd, "".join(f"{x}\n" for x in answers).encode())
        out = b""
        while True:
            try:
                part = os.read(fd, 4096)
            except OSError:
                break
            if not part:
                break
            out += part
        os.close(fd)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), out.decode("utf-8", "replace")

    def commands(self):
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""


class SyntaxTest(unittest.TestCase):
    def test_syntax_and_main_last(self):
        for path in (GPS, INSTALL):
            subprocess.run(["bash", "-n", str(path)], check=True)
            # Bricht das Herunterladen ab, darf kein halbes Skript laufen: Alles steht in Funktionen, der Aufruf ganz am Ende.
            self.assertTrue(path.read_text(encoding="utf-8").endswith('\nmain "$@"\n'), path.name)


class GpsTest(ScriptCase):
    def setUp(self):
        super().setUp()
        for name in ("boot/firmware", "proc/device-tree", "etc/chrony", "etc/default", "etc/NetworkManager", "dev",
                     "sys/class/net/wlan0/wireless"):
            (self.dir / name).mkdir(parents=True)
        self.conf, self.gpsd = self.dir / "etc/chrony/chrony.conf", self.dir / "etc/default/gpsd"
        self.config, self.cmdline = self.dir / "boot/firmware/config.txt", self.dir / "boot/firmware/cmdline.txt"
        self.conf.write_text("pool 2.debian.pool.ntp.org iburst\n", encoding="utf-8")
        self.gpsd.write_text('DEVICES=""\n', encoding="utf-8")
        self.config.write_text("dtparam=audio=on\n", encoding="utf-8")
        self.cmdline.write_text("console=serial0,115200 console=tty1 rootwait\n", encoding="utf-8")
        self.source("GPS")

    def source(self, name):
        self.command("chronyc", f'echo "Reference ID    : 47505300 ({name})"')

    def run_gps(self, *args):
        return self.call(GPS, *args, GPS_GERAET_ROOT=str(self.dir))

    def rules(self):
        return [line for line in self.conf.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]

    def test_usb_matches_the_block_in_the_dashboard(self):
        (self.dir / "dev/ttyACM0").touch()
        code, out = self.run_gps("--server", SERVER)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rules(), [x for x in netgps.chrony_conf(SERVER, False).splitlines() if not x.startswith("#")])
        self.assertIn('DEVICES="/dev/ttyACM0"', self.gpsd.read_text(encoding="utf-8"))
        self.assertNotRegex(self.gpsd.read_text(encoding="utf-8"), r"-G|0\.0\.0\.0")   # gpsd bleibt lokal
        self.assertIn("powersave = 2", (self.dir / "etc/NetworkManager/conf.d/ntp-gui-wlan.conf").read_text(encoding="utf-8"))
        self.assertIn(OWN, out)
        command = self.dir / "usr/local/sbin/ntp-gui-gps"
        self.assertEqual(command.read_bytes(), GPS.read_bytes())
        self.assertTrue(os.access(command, os.X_OK))
        self.assertIn("enable --now ntp-gui-gps-kalibrieren.timer", self.commands())
        self.assertIn("restart gpsd.service", (self.dir / "etc/udev/rules.d/99-ntp-gui-gps.rules").read_text(encoding="utf-8"))

    def test_guided(self):
        (self.dir / "proc/device-tree/model").write_bytes(b"Raspberry Pi Zero 2 W Rev 1.0\0")
        (self.dir / "dev/ttyACM0").touch()
        env = {"GPS_GERAET_ROOT": str(self.dir)}
        code, out = self.dialog(GPS, ["quatsch", SERVER, ""], **env)
        self.assertEqual(code, 0, out)
        self.assertIn("keine IP-Adresse", out)
        self.assertIn("gefunden: /dev/ttyACM0", out)
        self.assertNotIn("refclock PPS", self.conf.read_text(encoding="utf-8"))
        self.assertEqual(self.run_gps("--zurueck")[0], 0)
        code, out = self.dialog(GPS, [SERVER, "9", "4", "99", "4", "j"], **env)
        self.assertEqual(code, 0, out)
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("gpiopin=4\n", text)
        self.assertNotIn("enable_uart", text)   # Daten kommen per USB, die serielle Schnittstelle bleibt, wie sie ist
        self.assertIn("console=serial0", self.cmdline.read_text(encoding="utf-8"))
        self.assertIn('DEVICES="/dev/ttyACM0 /dev/pps0"', self.gpsd.read_text(encoding="utf-8"))
        self.assertIn("systemctl reboot", self.commands())

    def test_more_devices_and_firewall(self):
        (self.dir / "dev/ttyACM0").touch()
        self.command("ufw", 'echo "Status: active"')
        self.assertEqual(self.run_gps("--server", SERVER, "--netz", "198.51.100.0/24")[0], 0)
        self.assertEqual([x for x in self.rules() if x.startswith("allow")], [f"allow {SERVER}", "allow 198.51.100.0/24"])
        self.assertIn("ufw allow proto udp from 198.51.100.0/24 to any port 123", self.commands())
        self.assertEqual(self.run_gps()[0], 0)   # bleibt beim zweiten Lauf
        self.assertEqual(len([x for x in self.rules() if x.startswith("allow")]), 2)
        self.assertEqual(self.run_gps("--zurueck")[0], 0)
        self.assertIn(f"ufw delete allow proto udp from {SERVER} to any port 123", self.commands())
        for name in ("usr/local/sbin/ntp-gui-gps", "etc/udev/rules.d/99-ntp-gui-gps.rules", "etc/systemd/system/chrony.service.d"):
            self.assertFalse((self.dir / name).exists(), name)
        self.assertEqual(list((self.dir / "etc/systemd/system").iterdir()), [])

    def test_by_id_name_survives_replugging(self):
        (self.dir / "dev/ttyACM0").touch()
        (self.dir / "dev/serial/by-id").mkdir(parents=True)
        (self.dir / "dev/serial/by-id/usb-Empfaenger-if00").symlink_to("../../ttyACM0")
        self.assertEqual(self.run_gps("--server", SERVER)[0], 0)
        self.assertIn('DEVICES="/dev/serial/by-id/usb-Empfaenger-if00"', self.gpsd.read_text(encoding="utf-8"))

    def test_nothing_changes_without_a_clear_receiver(self):
        before = self.conf.read_text(encoding="utf-8")
        self.assertIn("Kein USB-Empfänger", self.run_gps("--server", SERVER)[1])
        for name in ("ttyACM0", "ttyUSB0"):
            (self.dir / "dev" / name).touch()
        code, out = self.run_gps("--server", SERVER)
        self.assertEqual(code, 1)
        self.assertIn("Mehrere Geräte gefunden: /dev/ttyACM0 /dev/ttyUSB0", out)
        self.assertEqual(self.conf.read_text(encoding="utf-8"), before)
        self.assertNotIn("apt-get", self.commands())

    def test_bad_input(self):
        for args in (("--server", "300.1.1.1"), ("--server", f"{SERVER}\nallow all"), ("--server", "zeit.example.org"), ("--server",),
                     ("--offset", "5"), ("--offset", "."), ("--offset", "0.1 trust"), ("--pin", "99"),
                     ("--empfaenger", "/etc/passwd"), ("--empfaenger", '/dev/x" -G "'), ("--netz", "198.51.100.0"), ("--netz", "198.51.100.0/33"), ("--netz", "0/0"),
                     ("--quatsch",)):
            code, out = self.run_gps(*args)
            self.assertEqual(code, 1, args)
            self.assertIn("Fehler:", out, args)
        self.assertIn("dieses Gerät selbst", self.run_gps("--server", OWN)[1])
        self.assertIn("--server", self.run_gps()[1])   # ohne Terminal keine Nachfrage
        self.command("docker", "echo ghcr.io/mgc20/ntp-gui:latest")
        self.assertIn("läuft schon ntp-gui", self.run_gps("--server", SERVER)[1])
        self.command("id", "echo 1000")
        self.assertIn("sudo", self.run_gps("--server", SERVER)[1])

    def test_pins_need_one_reboot_and_go_back(self):
        before = self.config.read_text(encoding="utf-8"), self.cmdline.read_text(encoding="utf-8")
        for model, bluetooth_off in (("Raspberry Pi Zero 2 W Rev 1.0", True), ("Raspberry Pi 5 Model B", False)):
            (self.dir / "proc/device-tree/model").write_bytes(model.encode() + b"\0")
            code, out = self.run_gps("--gpio", "--server", SERVER)
            self.assertEqual(code, 0, out)
            self.assertIn("sudo reboot", out)
            # Alles steht schon vor dem Neustart bereit, danach ist nichts mehr zu tun
            self.assertEqual(self.rules(), [x for x in netgps.chrony_conf(SERVER, True).splitlines() if not x.startswith("#")])
            self.assertIn('DEVICES="/dev/serial0 /dev/pps0"', self.gpsd.read_text(encoding="utf-8"))
            self.assertIn("/dev/pps0", (self.dir / "etc/systemd/system/chrony.service.d/ntp-gui-gps.conf").read_text(encoding="utf-8"))
            text = self.config.read_text(encoding="utf-8")
            self.assertIn("dtoverlay=pps-gpio,gpiopin=18\n", text)
            self.assertEqual("disable-bt" in text, bluetooth_off, model)
            self.assertEqual(self.cmdline.read_text(encoding="utf-8"), "console=tty1 rootwait\n")
            self.assertIn("sudo reboot", self.run_gps()[1])   # noch nicht neu gestartet
            self.assertEqual(self.config.read_text(encoding="utf-8"), text)
            self.assertEqual(self.run_gps("--pps", "--pin", "4")[0], 0)
            self.assertEqual(re.findall(r"gpiopin=(\d+)", self.config.read_text(encoding="utf-8")), ["4"])
            self.assertEqual(self.run_gps("--gpio", "--ohne-pps")[0], 0)
            self.assertNotIn("pps-gpio", self.config.read_text(encoding="utf-8"))
            self.assertNotIn("refclock PPS", self.conf.read_text(encoding="utf-8"))
            self.assertEqual(self.run_gps("--zurueck")[0], 0)
            self.assertEqual(self.config.read_text(encoding="utf-8"), before[0])
            self.assertEqual(self.cmdline.read_text(encoding="utf-8"), before[1])
        # Nach dem Neustart: Anschlüsse da, kein zweiter Neustart
        self.assertEqual(self.run_gps("--gpio", "--server", SERVER)[0], 0)
        for name in ("serial0", "pps0"):
            (self.dir / "dev" / name).touch()
        self.source("PPS")
        code, out = self.run_gps()
        self.assertEqual(code, 0, out)
        self.assertNotIn("reboot", out)
        self.assertIn("Mit PPS", self.run_gps("--kalibrieren")[1])

    def test_calibrate_second_run_and_undo(self):
        before = self.conf.read_text(encoding="utf-8"), self.gpsd.read_text(encoding="utf-8")
        (self.dir / "dev/ttyACM0").touch()
        self.assertIn("zuerst ein", self.run_gps("--kalibrieren")[1])
        self.assertEqual(self.run_gps("--server", SERVER, "--offset", "0.020")[0], 0)
        self.command("chronyd", 'echo "2027-01-02T00:00:00Z System clock wrong by 0.060000 seconds (ignored)" >&2')
        code, out = self.run_gps("--kalibrieren")
        self.assertEqual(code, 0, out)
        self.assertIn(" offset 0.0800 ", self.conf.read_text(encoding="utf-8"))
        self.assertIn("disable --now ntp-gui-gps-kalibrieren.timer", self.commands())
        # Ein zweiter Lauf ohne Angaben behält Server und Ausgleich
        self.assertEqual(self.run_gps()[0], 0)
        self.assertIn(" offset 0.0800 ", self.conf.read_text(encoding="utf-8"))
        self.assertIn(f"allow {SERVER}", self.rules())
        for answer in ('echo "System clock wrong by 3.5 seconds (ignored)" >&2', "echo 'No suitable source' >&2; exit 1"):
            self.command("chronyd", answer)
            self.assertEqual(self.run_gps("--kalibrieren")[0], 1)
            self.assertIn(" offset 0.0800 ", self.conf.read_text(encoding="utf-8"))
        self.source("PTB")
        self.assertIn("noch nicht vom GPS", self.run_gps("--kalibrieren")[1])
        self.assertEqual(self.run_gps("--kalibrieren", "--automatisch")[0], 0)   # der Timer versucht es wieder
        self.assertEqual(self.run_gps("--zurueck")[0], 0)
        self.assertEqual((self.conf.read_text(encoding="utf-8"), self.gpsd.read_text(encoding="utf-8")), before)
        self.assertIn("nichts eingerichtet", self.run_gps("--zurueck")[1])


class InstallTest(ScriptCase):
    def setUp(self):
        super().setUp()
        self.target = self.dir / "ziel"
        self.command("systemd-detect-virt", "exit 1")
        self.command("uname", "echo x86_64")
        self.command("ss", "exit 0")
        self.command("hostname", "echo 192.168.1.20")
        self.command("systemctl", '[ "$1" != is-active ] || [ "$3" = systemd-timesyncd ]')
        self.command("curl", f'''while (($#)); do case $1 in -o) out=$2; shift;; *://*) url=$1;; esac; shift; done
case $url in */docker-compose*.yml) cp "{ROOT}/${{url##*/}}" "$out";; esac''')

    def run_install(self, *args):
        return self.call(INSTALL, "--ordner", str(self.target), *args)

    def test_fresh_update_and_remove(self):
        code, out = self.run_install()
        self.assertEqual(code, 0, out)
        self.assertIn("http://192.168.1.20:8080", out)
        self.assertIn("Passwort", out)
        file = self.target / "docker-compose.yml"
        self.assertEqual(file.read_text(encoding="utf-8"), (ROOT / "docker-compose.all-in-one.yml").read_text(encoding="utf-8"))
        self.assertIn("systemctl disable --now systemd-timesyncd", self.commands())
        self.assertNotIn("disable --now chrony", self.commands())   # lief nicht, bleibt unberührt
        file.write_text(file.read_text(encoding="utf-8") + "# meine Zeile\n", encoding="utf-8")
        self.command("ss", "echo belegt")   # von ntp-gui selbst
        self.command("docker", "echo ghcr.io/mgc20/ntp-gui:latest")
        code, out = self.run_install()
        self.assertEqual(code, 0, out)
        self.assertIn("aktualisieren", out)
        self.assertTrue(file.read_text(encoding="utf-8").endswith("# meine Zeile\n"))
        self.assertEqual(self.run_install("--entfernen")[0], 0)
        self.assertIn("systemctl enable --now systemd-timesyncd", self.commands())
        self.assertRegex(self.commands(), r"docker compose down\n")   # ohne -v: Die Daten bleiben
        self.assertTrue(file.exists())

    def test_internet_server_never_opens_the_dashboard(self):
        self.command("hostname", "echo 203.0.113.9 172.17.0.1")
        code, out = self.run_install()
        self.assertEqual(code, 1, out)   # ohne Terminal nie raten
        self.assertIn("--vps", out)
        self.assertFalse(self.target.exists())
        code, out = self.run_install("--vps")
        self.assertEqual(code, 0, out)
        file, secret = self.target / "docker-compose.yml", self.target / "web_password.txt"
        self.assertEqual(file.read_text(encoding="utf-8"), (ROOT / "docker-compose.vps.yml").read_text(encoding="utf-8"))
        password = secret.read_text(encoding="utf-8").strip()
        self.assertEqual(len(password), 24)
        self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(password, out)
        self.assertNotIn("http://203.0.113.9:8080", out)
        self.assertIn("ssh -L 8080:127.0.0.1:8080", out)
        self.command("docker", "echo ghcr.io/mgc20/ntp-gui:latest")
        self.assertIn("ssh -L", self.run_install()[1])   # Aktualisieren: gleiches Passwort, gleiche Vorlage
        self.assertEqual(secret.read_text(encoding="utf-8").strip(), password)
        self.assertIn("nur beim ersten Mal", self.run_install("--heimnetz")[1])

    def test_public_address_is_asked_and_warned(self):
        for address, public in (("8.8.4.4", True), ("172.32.0.1", True), ("100.128.0.1", True), ("172.16.0.5", False),
                                ("100.64.0.1", False), ("10.0.0.5", False), ("2001:db8::5", False)):
            self.command("hostname", f"echo {address}")
            self.assertEqual("öffentliche Adresse" in self.run_install("--ohne-gps")[1], public, address)
            shutil.rmtree(self.target, ignore_errors=True)
        self.command("hostname", "echo 203.0.113.9")
        self.assertIn("ACHTUNG", self.run_install("--heimnetz")[1])
        shutil.rmtree(self.target)
        env = {"HOME": str(self.dir)}
        code, out = self.dialog(INSTALL, ["j"], "--ordner", str(self.target), **env)
        self.assertEqual(code, 0, out)
        self.assertTrue((self.target / "web_password.txt").exists())

    def test_gps_device(self):
        self.assertIn("gibt es nicht", self.run_install("--empfaenger", "/dev/ttyGIBTESNICHT")[1])
        self.assertFalse(self.target.exists())
        device = next((str(x) for x in sorted(Path("/dev").glob("tty[A-Z]*"))), None)
        if not device:
            self.skipTest("kein serieller Anschluss auf diesem Rechner")
        code, out = self.run_install("--empfaenger", device)
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl is-active --quiet gpsd.socket", self.commands())   # sonst hielte es den Empfänger fest
        extra = self.target / "docker-compose.override.yml"
        text = extra.read_text(encoding="utf-8")
        self.assertIn(f'GPS_DEVICE: "{device}"', text)
        self.assertIn(f'"c {os.major(os.stat(device).st_rdev)}:* rwm"', text)
        self.assertNotIn("c *", text)
        # Ein einfacher zweiter Lauf lässt das GPS, wie es ist; --ohne-gps nimmt es heraus
        self.command("docker", "echo ghcr.io/mgc20/ntp-gui:latest")
        self.assertEqual(self.run_install()[0], 0)
        self.assertEqual(extra.read_text(encoding="utf-8"), text)
        self.assertEqual(self.run_install("--ohne-gps")[0], 0)
        self.assertFalse(extra.exists())
        extra.write_text("services: {}\n", encoding="utf-8")   # eigene Datei bleibt unberührt
        self.assertIn("ist von dir", self.run_install("--empfaenger", device)[1])
        self.assertEqual(extra.read_text(encoding="utf-8"), "services: {}\n")

    def test_refuses_where_it_cannot_work(self):
        for name, body, words in (("systemd-detect-virt", "exit 0", "LXC"), ("pveversion", "exit 0", "Proxmox-Host"),
                                  ("uname", "echo armv7l", "64-Bit"), ("ss", "echo belegt", "Port 123 ist belegt"),
                                  ("docker", "echo ghcr.io/mgc20/ntp-gui:latest", "nicht in"), ("id", "echo 1000", "sudo")):
            old = (self.bin / name).read_text(encoding="utf-8") if (self.bin / name).exists() else None
            self.command(name, body)
            code, out = self.run_install()
            self.assertEqual(code, 1, name)
            self.assertIn(words, out, name)
            self.assertFalse((self.target / "docker-compose.yml").exists(), name)
            (self.bin / name).unlink() if old is None else (self.bin / name).write_text(old, encoding="utf-8")

    def test_says_when_it_does_not_answer(self):
        body = (self.bin / "curl").read_text(encoding="utf-8").replace("case $url in", 'case $url in */healthz) exit 7;;', 1)
        (self.bin / "curl").write_text(body, encoding="utf-8")
        code, out = self.run_install()
        self.assertEqual(code, 1)
        self.assertIn("docker compose logs", out)


if __name__ == "__main__":
    unittest.main()
