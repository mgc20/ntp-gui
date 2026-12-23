"""chrony.conf enthält nur Geräte und Interfaces, mit denen chronyd auch wirklich startet.

Bricht chronyd beim Start ab, endet der Container und startet in einer Schleife neu; „chronyd -p“
bemerkt das nicht. Als Gerätedateien dienen /dev/null (1:3) und /dev/zero (1:5) mit falschem /sys-Baum.
"""

import errno
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken

import confgen  # noqa: E402
import devices  # noqa: E402
import gnssguard  # noqa: E402
import gps  # noqa: E402
import gpsquality  # noqa: E402
import settings  # noqa: E402

ETHTOOL_HW = ("Time stamping parameters for eth0:\nCapabilities:\n\thardware-transmit\n\thardware-receive\n"
              "\thardware-raw-clock\nPTP Hardware Clock: 0\n")
ETHTOOL_SW = ("Time stamping parameters for eth0:\nCapabilities:\n\tsoftware-transmit\n\tsoftware-receive\n"
              "PTP Hardware Clock: none\n")
CAPS_ADMIN = "00000000aa0435fb"
CAPS_DEFAULT = "00000000a80425fb"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sys = os.path.join(self.tmp, "sys")
        self.dev = os.path.join(self.tmp, "dev")
        os.makedirs(self.dev)
        self.caps(CAPS_ADMIN)
        patch = mock.patch.dict(os.environ, {
            "NTPGUI_SYS_ROOT": self.sys, "NTPGUI_DEV_ROOT": self.dev,
            "NTPGUI_PROC_ROOT": os.path.join(self.tmp, "proc"), "NTPGUI_RUN_DIR": self.tmp})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("NTPGUI_SYS_NET", None)

    def write(self, rel, text):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")

    def caps(self, value):
        self.write("proc/self/status", f"CapEff:\t{value}\n")

    def char(self, number, subsystem, tty=None):
        """Zeichengerät number (Major:Minor) gehört zum Subsystem."""
        node = os.path.join(self.sys, "dev", "char", number)
        target = os.path.join(self.sys, "class", subsystem)
        os.makedirs(node)
        os.makedirs(target, exist_ok=True)
        os.symlink(target, os.path.join(node, "subsystem"))
        if tty is not None:
            Path(node, "path").write_text(tty + "\n", encoding="utf-8")

    def cfg(self, **over):
        return dict(settings.values({}), leapseclist="", **over)

    def render(self, cfg):
        warnings = []
        text = confgen.render_chrony(cfg, {}, warn=lambda _area, message: warnings.append(message))
        return text, " ".join(warnings)


class RefclockTest(Case):
    def gps(self, **over):
        return self.cfg(gps_enable=True, gps_device="/dev/null", gps_pps_device="/dev/zero", **over)

    def test_echtes_pps_geraet_wird_eingetragen(self):
        self.char("1:5", "pps", tty="")
        text, warnings = self.render(self.gps())
        self.assertIn("refclock PPS /dev/zero lock GPS refid PPS", text)
        self.assertEqual(warnings, "")

    def test_falsches_geraet_wird_uebersprungen(self):
        self.char("1:5", "tty")
        with mock.patch.object(confgen.os, "open") as opened:
            text, warnings = self.render(self.gps())
        opened.assert_not_called()   # Öffnen könnte einen seriellen Empfänger zurücksetzen
        self.assertNotIn("refid PPS", text)
        self.assertIn("/dev/zero ist kein PPS-Gerät", warnings)
        # Ohne nutzbaren PPS gilt die Fehlerschranke einer reinen NMEA-Quelle.
        self.assertIn("# GPS ohne PPS", text)

    def test_gesperrtes_geraet_wird_uebersprungen(self):
        self.char("1:5", "pps", tty="")
        self.char("1:3", "ptp")
        cfg = self.gps(phc_refclock="/dev/null")
        denied = OSError(errno.EPERM, "Operation not permitted")
        with mock.patch.object(confgen.os, "open", side_effect=denied):
            text, warnings = self.render(cfg)
        self.assertNotIn("refclock PPS", text)
        self.assertNotIn("refclock PHC", text)
        self.assertIn("c 1:* rwm", warnings)
        self.assertIn("PPS_MAJOR=1", warnings)
        self.assertIn("PTP_MAJOR=1", warnings)

    def test_vorschau_ohne_root_urteilt_nicht_ueber_dateirechte(self):
        self.char("1:5", "pps", tty="")
        denied = OSError(errno.EACCES, "Permission denied")
        with mock.patch.object(confgen.os, "open", side_effect=denied):
            with mock.patch.object(confgen.os, "geteuid", return_value=1000):
                self.assertIn("refclock PPS", self.render(self.gps())[0])
            with mock.patch.object(confgen.os, "geteuid", return_value=0):
                self.assertNotIn("refclock PPS", self.render(self.gps())[0])

    def test_phc_nur_mit_ptp_uhr(self):
        cfg = self.cfg(phc_refclock="/dev/null")
        self.char("1:3", "ptp")
        self.assertIn("refclock PHC /dev/null", self.render(cfg)[0])
        shutil.rmtree(os.path.join(self.sys, "dev"))
        self.char("1:3", "mem")
        text, warnings = self.render(cfg)
        self.assertNotIn("refclock PHC", text)
        self.assertIn("/dev/null ist keine PTP-Uhr", warnings)

    def test_pps_von_gpsd_nach_dem_neuladen(self):
        """Erst fehlt das Gerät, dann legt gpsd es an, dann lädt der Supervisor neu: Danach darf keine Zeile
        mehr am Gerät hängen (es verschwindet mit gpsd), und es gibt nichts mehr abzuwarten."""
        cfg = self.gps()
        real = os.path.exists
        with mock.patch.object(confgen.os.path, "exists", lambda p: p != "/dev/zero" and real(p)):
            text, _ = self.render(cfg)
            self.assertNotIn("refid PPS", text)
            self.assertEqual(confgen.hotplug_paths(cfg), ["/dev/zero"])
        self.char("1:5", "pps", tty="/dev/null")
        text, warnings = self.render(cfg)
        self.assertNotIn("refclock PPS", text)
        self.assertIn("refclock SHM 1 refid PPS", text)
        self.assertIn("PPS über gpsd", warnings)
        self.assertEqual(confgen.hotplug_paths(cfg), [])

    def test_pps_einer_anderen_schnittstelle_bleibt(self):
        self.char("1:5", "pps", tty="/dev/ttyS1")
        self.assertIn("refclock PPS /dev/zero", self.render(self.gps())[0])


class PpsEntscheidungTest(Case):
    """Ob es einen PPS gibt, entscheidet confgen als root. Das Dashboard darf das Gerät nicht öffnen und
    richtet sich nach der erzeugten chrony.conf – GPS-Seite, Rolle, Fehlerschranke und Störungserkennung."""

    def setUp(self):
        super().setUp()
        self.conf = os.path.join(self.tmp, "chrony.conf")
        patch = mock.patch.dict(os.environ, {"CHRONY_CONF": self.conf})
        patch.start()
        self.addCleanup(patch.stop)
        self.gps_cfg = self.cfg(gps_enable=True, gps_device="/dev/null", gps_pps_device="/dev/zero", gps_delay=0.03)

    def write_conf(self, open_error=None):
        effect = {"side_effect": open_error} if open_error else {"return_value": os.open("/dev/null", os.O_RDONLY)}
        with mock.patch.object(confgen.os, "open", **effect):
            text = self.render(self.gps_cfg)[0]
        Path(self.conf).write_text(text, encoding="utf-8")
        return text

    def dashboard(self):
        """(PPS laut gpsquality, Gerät laut GPS-Seite, PPS laut Störungserkennung) – ohne root."""
        denied = OSError(errno.EACCES, "Permission denied")
        guard = gnssguard.Guard()
        with mock.patch.object(confgen.os, "open", side_effect=denied), \
                mock.patch.object(confgen.os, "geteuid", return_value=1000), \
                mock.patch.object(gps, "_setting", self.gps_cfg.__getitem__), \
                mock.patch.object(gps, "poll_gpsd", return_value={}):
            gps._CACHE.clear()
            self.addCleanup(gps._CACHE.clear)
            state = gps.status()
            guard.tick(self.gps_cfg)
            return gpsquality.status_hint(self.gps_cfg), state, guard.detector.pps

    def test_gesperrtes_geraet(self):
        self.char("1:5", "pps", tty="")
        self.assertNotIn("refclock PPS", self.write_conf(OSError(errno.EPERM, "Operation not permitted")))
        hint, state, guard_pps = self.dashboard()
        self.assertEqual((hint["pps"], hint["managed"], hint["source"]), (False, True, "default"))
        self.assertEqual(state["pps"], "")
        self.assertNotIn("pps_missing", state)   # vorhanden, nur nicht nutzbar
        self.assertFalse(guard_pps)
        self.assertEqual(gpsquality.role(self.gps_cfg, None, {})["role"], "fallback")

    def test_nutzbares_geraet(self):
        self.char("1:5", "pps", tty="")
        self.assertIn("refclock PPS /dev/zero", self.write_conf())
        hint, state, guard_pps = self.dashboard()
        self.assertEqual((hint["pps"], state["pps"], guard_pps), (True, "/dev/zero", True))

    def test_pps_ueber_gpsd(self):
        self.char("1:5", "pps", tty="/dev/null")
        self.write_conf()
        hint, state, guard_pps = self.dashboard()
        self.assertEqual((hint["pps"], state["pps"], guard_pps), (True, "gpsd (SHM 1)", True))

    def test_ohne_erzeugte_datei(self):
        self.char("1:5", "pps", tty="")
        self.assertTrue(self.dashboard()[0]["pps"])
        shutil.rmtree(os.path.join(self.sys, "dev"))
        self.char("1:5", "mem")
        self.assertFalse(self.dashboard()[0]["pps"])
        # Datei ohne GPS-Zeile (GPS war beim Start aus): sagt nichts über den PPS.
        Path(self.conf).write_text("pool time.example.org\n", encoding="utf-8")
        self.assertFalse(self.dashboard()[0]["pps"])
        shutil.rmtree(os.path.join(self.sys, "dev"))
        self.char("1:5", "pps", tty="")
        self.assertTrue(self.dashboard()[0]["pps"])

    def test_erzeugen_folgt_nicht_der_alten_datei(self):
        # Das Gerät ist jetzt frei: Die neue Datei bekommt den PPS samt eingestelltem Delay.
        self.char("1:5", "pps", tty="")
        self.write_conf(OSError(errno.EPERM, "Operation not permitted"))
        text = self.write_conf()
        self.assertIn("refclock PPS /dev/zero", text)
        self.assertIn(" delay 0.03 ", text)
        self.assertIn(" delay 0.2 ", self.write_conf(OSError(errno.EPERM, "Operation not permitted")))


class HwTimestampTest(Case):
    def hw(self, name, ethtool=None):
        with mock.patch.object(devices, "_ethtool", lambda _name: ethtool):
            text, warnings = self.render(self.cfg(ntp_hw_timestamp=True, ntp_hw_timestamp_interface=name))
        return "hwtimestamp" in text, warnings

    def nic(self):
        os.makedirs(os.path.join(self.sys, "class", "net", "eth0"))

    def test_stern_bleibt(self):
        self.assertEqual(self.hw("*"), (True, ""))

    def test_unbekanntes_interface(self):
        written, warnings = self.hw("eth9", ETHTOOL_HW)
        self.assertFalse(written)
        self.assertIn("Die Netzwerkkarte eth9 gibt es im Container nicht", warnings)
        self.assertIn("chrony läuft ohne Hardware-Zeitstempel", warnings)

    def test_interface_ohne_zeitstempel(self):
        self.nic()
        for output in (ETHTOOL_SW, None):
            written, warnings = self.hw("eth0", output)
            self.assertFalse(written)
            self.assertIn("eth0 kann laut ethtool keine Hardware-Zeitstempel", warnings)

    def test_geeignetes_interface(self):
        self.nic()
        written, warnings = self.hw("eth0", ETHTOOL_HW)
        self.assertFalse(written)
        self.assertIn("/dev/ptp0 von eth0 fehlt", warnings)
        os.symlink("/dev/null", os.path.join(self.dev, "ptp0"))
        self.char("1:3", "ptp")
        self.assertEqual(self.hw("eth0", ETHTOOL_HW), (True, ""))
        self.caps(CAPS_DEFAULT)
        written, warnings = self.hw("eth0", ETHTOOL_HW)
        self.assertFalse(written)
        self.assertIn("NET_ADMIN", warnings)


class NtsOptionTest(Case):
    def test_nts_im_optionsfeld_einer_quelle(self):
        (source,) = settings.validate({"ntp_sources": [
            {"type": "server", "host": "time.example.org", "options": "nts minpoll 4"}]})["ntp_sources"]
        self.assertEqual((source["nts"], source["options"]), (True, "minpoll 4"))
        text, _ = self.render(self.cfg(ntp_sources=[source], nts_nocerttimecheck=True))
        self.assertIn("ntsdumpdir", text)
        self.assertIn("nocerttimecheck 1", text)

    def test_nts_fuer_alle_quellen(self):
        sources = settings._as_sources([{"type": "server", "host": "time.example.org"},
                                        {"type": "peer", "host": "192.168.1.20"}])
        text, warnings = self.render(self.cfg(ntp_sources=sources, ntp_source_options="iburst nts",
                                              nts_nocerttimecheck=True))
        self.assertIn("server time.example.org iburst nts\n", text)
        self.assertIn("peer 192.168.1.20 iburst\n", text)
        self.assertIn("nocerttimecheck 1", text)
        self.assertIn("peer 192.168.1.20 läuft ohne NTS", warnings)
        text, _ = self.render(self.cfg(ntp_sources=sources[1:], ntp_source_options="iburst nts"))
        self.assertNotIn("ntsdumpdir", text)

    def test_peer_mit_nts_wird_beim_speichern_abgelehnt(self):
        peer = [{"type": "peer", "host": "192.168.1.20", "options": "nts"}]
        with self.assertRaises(settings.ValidationError):
            settings.validate({"ntp_sources": peer})
        # Schon gespeichert: Die übrigen Quellen gelten weiter.
        saved = {"ntp_sources": peer + [{"type": "server", "host": "time.example.org"}]}
        entry = settings.effective({}, saved=saved)["ntp_sources"]
        self.assertIsNone(entry["error"])
        self.assertEqual(len(entry["value"]), 2)


    def test_rechner_heisst_wie_eine_option(self):
        def lines(*sources):
            entries = settings._as_sources([dict(zip(("type", "host", "nts"), source)) for source in sources])
            return self.render(self.cfg(ntp_sources=entries, ntp_source_options="iburst", nts_nocerttimecheck=True))
        text, warnings = lines(("peer", "nts", False), ("server", "nts", False))
        self.assertIn("peer nts iburst\n", text)
        self.assertIn("server nts iburst\n", text)
        self.assertNotIn("ntsdumpdir", text)
        self.assertNotIn("nocerttimecheck", text)
        self.assertNotIn("ohne NTS", warnings)
        self.assertIn("server nts iburst nts\n", lines(("server", "nts", True))[0])


class RefidTest(unittest.TestCase):
    def test_pps_ist_als_name_reserviert(self):
        for name in ("PPS", "pps"):
            with self.assertRaises(settings.ValidationError):
                settings.validate({"gps_refid": name})
        self.assertEqual(settings.validate({"gps_refid": "NMEA"})["gps_refid"], "NMEA")


if __name__ == "__main__":
    unittest.main()
