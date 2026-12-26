"""Geräteverwaltung (1.20): Übernahme, Lernen, Namen, Alarme, Entfernen, Sicherung und API. Nur Beispieladressen."""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time  # noqa: F401 – World stellt die Uhr
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

import _isolation  # noqa: E402,F401 – vor jedem App-Import: Host-Pfade umlenken
import backup  # noqa: E402
import chrony  # noqa: E402
import clientdev  # noqa: E402
import clientinfo  # noqa: E402
import clientmon  # noqa: E402
import clients3  # noqa: E402
import diagnostics  # noqa: E402
import egress  # noqa: E402
import events  # noqa: E402
import notify  # noqa: E402
import owndevices  # noqa: E402
import server  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402

EXAMPLE = json.loads((ROOT / "tests" / "ui" / "devices_beispiel.json").read_text(encoding="utf-8"))
IP1, IP2, IP3, IP4 = "192.0.2.21", "192.0.2.44", "192.0.2.45", "192.0.2.60"
V6 = "2001:db8::21"
MAC_A, MAC_B, MAC_C = "02:00:5e:00:53:01", "02:00:5e:00:53:02", "02:00:5e:00:53:03"
MAC_RE = re.compile(r"\b[0-9a-f]{2}(:[0-9a-f]{2}){5}\b", re.I)
H = 3600.0
DAY = 86400.0


class World(unittest.TestCase):
    """Eigenes Datenverzeichnis, laufende Messung ohne Socket und eine gestellte Uhr (Wanduhr und monoton getrennt)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.t, self.mono = 1_790_000_000.0, 1_000_000.0
        self.sink = []
        data = os.path.join(self.tmp, "data")
        for patch in (mock.patch.object(settings, "DATA_DIR", data),
                      mock.patch.object(settings, "SETTINGS_FILE", os.path.join(data, "settings.json")),
                      mock.patch("time.time", lambda: self.t), mock.patch("time.monotonic", lambda: self.mono),
                      mock.patch.object(clientmon, "_alive", lambda monitor: monitor is not None),
                      mock.patch.object(clientmon, "_MONITOR", None),
                      mock.patch.object(clientmon, "default_gateway", lambda: None),
                      mock.patch.object(clientdev, "gateway_mac", lambda: self.gateway),
                      mock.patch.object(owndevices, "ensure_running", lambda: False),
                      mock.patch.object(owndevices, "POLLER", owndevices.Poller(clock=lambda: self.mono, wall=lambda: self.t)),
                      mock.patch.object(chrony, "clients", lambda *a, **k: list(self.chronyd)),
                      mock.patch.object(events, "emit", self.emit)):
            patch.start()
            self.addCleanup(patch.stop)
        self.gateway, self.chronyd = None, []
        self.reset()
        self.addCleanup(self.reset)
        self.monitor()

    def reset(self):
        store.close_all()
        clientdev.reset()
        owndevices._READY["db"] = None
        notify._READY["db"] = None
        events._STATE["ready_for"] = None
        clients3._drop_group_cache()
        clients3._QUALITY_CACHE.update(t=None, data=None)
        clients3._BACKFILL.clear()
        clients3._TICK["hourly"] = None
        clients3.INVENTORY.reset()
        clients3.WATCH._live.clear()
        clientinfo._reset_probe_limits()
        server.STATE_WATCH.clients({}, 0)

    def emit(self, kind, level, title, data=None, *_rest, **_kw):
        self.sink.append({"kind": kind, "level": level, "title": title, "data": dict(data or {}), "t": self.t})

    def monitor(self):
        """(Neu) starten: Messstand aus der Datenbank."""
        monitor = clientmon.Monitor(123)
        monitor.available = True
        clientmon._MONITOR = monitor
        clientmon.reload_from_store()
        return monitor

    def restart(self):
        clientmon._MONITOR._persist()
        clientmon._MONITOR.flush_samples()
        self.mono += 5
        self.t += 5
        self.reset()
        self.monitor()

    @property
    def table(self):
        return clientmon._MONITOR.table

    def pass_time(self, seconds):
        self.t += seconds
        self.mono += seconds

    def ask(self, ip, mac=None, n=1, gap=64.0, offset=0.002, **req):
        for _ in range(n):
            self.pass_time(gap)
            self.table.update(ip, {"version": 4, "poll": 6, "precision": -20, "bare": True, "stratum": 0, "xmit": 1 << 60,
                                   **({"mac": mac} if mac else {}), **req}, offset, self.t)

    def tick(self):
        """Ein Durchlauf wie in server.collector()."""
        changes = clientdev.learn(clientmon.private_snapshot(), self.t)
        clients3.tick({}, self.emit, self.t)
        return changes

    def run_for(self, seconds, *askers, step=600.0):
        end = self.t + seconds
        while self.t < end:
            self.pass_time(step)
            for ip, mac in askers:
                self.ask(ip, mac, gap=0.01)
            self.tick()

    def names(self):
        return clientinfo.names()

    def device(self, ip):
        own = clientdev.owner(ip)
        return own["device"] if own else None

    def known(self, ip=IP1, mac=MAC_A, name="Tablet", rule=None):
        """Ein benanntes Gerät, das ntp-gui seit über einem Tag kennt."""
        self.run_for(DAY + H, (ip, mac))
        clientinfo.set_meta(ip, name)
        if rule:
            clients3.save_rule(ip, rule, emit=self.emit)
        return self.device(ip)["id"]

    def act(self, action, *items, **fields):
        return clientdev.act({"action": action, "items": list(items), **fields}, lambda: self.chronyd)

    def row(self, ident):
        return clientdev.View(self.chronyd).find(ident)

    def item(self, ip):
        return {"id": f"ip:{ip}", "rev": clientdev.revision(clientmon.macs().get(ip))}

    def refused(self, code, action, *items, **fields):
        with self.assertRaises(clientdev.DeviceApiError) as caught:
            self.act(action, *items, **fields)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def alarms(self, rule=None):
        return [(e["level"], e["data"]["address"], e["data"].get("subject")) for e in self.sink if e["kind"] == "clients"
                and e["data"].get("rule") != "new_device" and rule in (None, e["data"].get("rule"))]


def old_tables(*rows):
    """Zeilen, wie sie 1.19 schrieb: (ip, Name, Notiz, Regel|None, updated)."""
    clients3._migrate(store)
    with store.transaction() as conn:
        for ip, name, note, rule, updated in rows:
            conn.execute("INSERT OR REPLACE INTO clientmon_meta VALUES(?, ?, ?, ?)", (ip, name, note, updated))
            if rule:
                conn.execute("INSERT OR REPLACE INTO client_rules(ip, silent_h, offset_ms, offset_min, mute, expect, state, updated) "
                             "VALUES(?, ?, ?, ?, ?, ?, ?, ?)", (ip, *rule, updated))


def dump(*tables):
    return [store.query(f"SELECT * FROM {table} ORDER BY 1, 2") for table in tables]


class AdoptTest(World):
    """Punkt 1 und 2: Update von 1.19, Rückweg und erneutes Update."""

    RULE = (6.0, 250.0, 5, 1, "chrony", json.dumps({"silent": True, "silent_last": 1.0}))

    def test_update_uebernimmt_alles_und_nur_einmal(self):
        self.ask(IP1, MAC_A, 5, gap=400)
        self.table.clients[IP1].pop("mac_since")   # 1.19 kannte die Felder nicht
        self.table.clients[IP1].pop("mac_watch")
        clientmon._MONITOR._persist()
        clientmon._MONITOR.flush_samples()
        old_tables((IP1, "Drucker", "Flur", self.RULE, self.t), (IP2, "Kamera", "", None, self.t))
        self.reset()
        self.monitor()
        self.assertEqual(self.names(), {IP1: "Drucker", IP2: "Kamera"})
        self.assertEqual(clientinfo.all_meta()[IP1]["note"], "Flur")
        rule = clients3.rules()[IP1]
        self.assertEqual({k: rule[k] for k in ("silent_h", "offset_ms", "offset_min", "mute", "expect")},
                         {"silent_h": 6.0, "offset_ms": 250.0, "offset_min": 5, "mute": True, "expect": "chrony"})
        self.assertEqual(rule["state"], {"silent": True, "silent_last": 1.0, "silent_at": IP1})
        self.assertEqual(len(clientinfo.detail(IP1, {})["samples"]), 5)
        self.assertEqual(store.query("SELECT mac, how, since FROM client_addresses WHERE ip=?", (IP1,)), [(MAC_A, "alt", 0.0)])
        tables = ("client_devices", "client_addresses", "clientmon_meta", "client_rules")
        before = dump(*tables)
        self.assertEqual(before[2:], [[], []])
        self.restart()
        self.names()
        self.assertEqual(dump(*tables), before)

    def test_fremdes_geraet_waehrend_des_updates(self):
        self.ask(IP1, MAC_A, 3)
        clientmon._MONITOR._persist()
        old_tables((IP1, "Drucker", "", self.RULE, self.t))
        self.reset()
        self.monitor()
        self.ask(IP1, MAC_B)
        self.assertEqual(self.names(), {})
        self.assertEqual(clients3.rules(), {})
        self.assertIs(clientdev.event_data(IP1)["notify"], False)   # war stumm: bis zur Trennung bleibt es das

    def test_zurueck_auf_1_19_und_wieder_vor(self):
        clientinfo.set_meta(IP1, "Alt")
        clients3.save_rule(IP1, {"silent_h": 4})
        self.pass_time(100)
        old_tables((IP1, "Neu", "", (8.0, None, 0, 0, "", "{}"), self.t))
        self.restart()
        self.assertEqual((self.names(), clients3.rules()[IP1]["silent_h"]), ({IP1: "Neu"}, 8.0))
        self.assertEqual(len(store.query("SELECT * FROM client_devices")), 1)
        old_tables((IP1, "Uralt", "", (2.0, None, 0, 0, "", "{}"), self.t - 5000))
        self.restart()
        self.assertEqual((self.names(), clients3.rules()[IP1]["silent_h"]), ({IP1: "Neu"}, 8.0))

    def test_name_aus_1_19_fuer_ein_anderes_geraet_an_derselben_adresse(self):
        """Zurück auf 1.19, dort bekommt ein anderes Gerät die Adresse und einen Namen: Der gilt nicht für das alte Gerät."""
        old = self.known(rule={"silent_h": 3})
        self.ask(IP1, MAC_B, 3)
        clientmon._MONITOR._persist()
        with store.transaction() as conn:      # 1.19 speichert den Beginn der MAC nicht
            entry = json.loads(conn.execute("SELECT data FROM clientmon_clients WHERE ip=?", (IP1,)).fetchone()[0])
            conn.execute("UPDATE clientmon_clients SET data=? WHERE ip=?", (json.dumps(
                {k: v for k, v in entry.items() if k not in ("mac_since", "mac_watch", "mac_n")}), IP1))
        old_tables((IP1, "Drucker", "", (None, None, 0, 1, "", "{}"), self.t + 5))
        self.pass_time(10)
        self.reset()
        self.monitor()
        self.assertEqual(self.names(), {IP1: "Drucker"})
        self.assertTrue(clients3.is_muted(IP1))
        dev = clientdev.state().devices[old]
        self.assertEqual((dev["name"], dev["silent_h"], dev["mute"]), ("Tablet", 3.0, False))
        self.ask(IP1, MAC_B, 3)
        self.ask(IP2, MAC_A, 2)
        self.tick()
        self.assertEqual(self.names(), {IP1: "Drucker"})
        self.assertEqual(self.row(f"ip:{IP2}")["suggestion"], {"kind": "move", "device": f"d:{old}", "name": "Tablet"})

    def test_leere_mac_wird_nach_einem_tag_nachgetragen(self):
        clientinfo.set_meta(IP1, "Drucker")
        mac = "SELECT mac FROM client_addresses"
        self.run_for(20 * H, (IP1, MAC_A))
        self.assertEqual(store.query(mac), [("",)])
        self.run_for(5 * H, (IP1, MAC_A))
        self.assertEqual(store.query(mac), [(MAC_A,)])


class MoveTest(World):
    """Punkt 3 bis 5: Umzug von selbst, und wann nichts wandert."""

    def test_umzug_erst_vorschlag_dann_name(self):
        ident = self.known(rule={"silent_h": 2})
        self.run_for(1800, (IP2, MAC_A))
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.assertEqual(self.row(f"ip:{IP2}")["suggestion"], {"kind": "move", "device": f"d:{ident}", "name": "Tablet"})
        self.run_for(H, (IP2, MAC_A))
        self.assertEqual(self.names(), {IP2: "Tablet"})
        self.assertEqual(self.device(IP2)["id"], ident)
        self.run_for(10 * H, (IP2, MAC_A))
        self.assertEqual(self.alarms("silent"), [])
        self.assertNotIn(IP1, clientdev.visible(clientmon.status()["clients"]))
        spans = store.query("SELECT ip, how, until IS NULL FROM client_addresses ORDER BY since")
        self.assertEqual(spans, [(IP1, "name", 0), (IP2, "mac", 1)])

    def test_offener_alarm_schliesst_mit_altem_betreff(self):
        self.known(rule={"silent_h": 0.5})
        self.run_for(H)
        self.run_for(H, (IP2, MAC_A))
        self.assertEqual(self.names(), {IP2: "Tablet"})
        self.assertEqual(self.alarms("silent"), [("warn", IP1, f"{IP1}#still"), ("info", IP1, f"{IP1}#still")])

    def stays(self, *askers, seconds=30 * H, suggestion="move"):
        self.run_for(seconds, *(askers or [(IP2, MAC_A)]))
        self.assertNotIn(IP2, self.names())
        found = self.row(f"ip:{IP2}")["suggestion"]
        self.assertEqual((found or {}).get("kind"), suggestion)

    def test_stille_nicht_waehrend_die_mac_woanders_fragt(self):
        """Tausch oder Umzug, der Name noch nicht mitgegangen: Das Gerät fragt ja, nur unter einer anderen Adresse."""
        self.run_for(DAY + H, (IP1, MAC_A), (IP3, MAC_B))
        for ip, name, hours in ((IP1, "Tablet", 0.5), (IP3, "Drucker", 2)):
            clientinfo.set_meta(ip, name)
            clients3.save_rule(ip, {"silent_h": hours}, emit=self.emit)
        self.run_for(50 * 60, (IP2, MAC_A), (IP3, MAC_B))
        self.assertEqual(self.names(), {IP1: "Tablet", IP3: "Drucker"})   # noch nicht umgezogen
        self.assertEqual(self.alarms("silent"), [])
        self.run_for(5 * H, (IP1, MAC_B), (IP3, MAC_A))                   # tauschen
        self.assertEqual(self.names(), {})
        self.assertEqual(self.alarms("silent"), [])
        self.run_for(H, (IP1, MAC_B))                                     # das Tablet verstummt wirklich
        self.assertEqual([level for level, *_rest in self.alarms("silent")], ["warn"])

    def test_tausch_nach_einem_ruecksprung_der_uhr(self):
        """Die letzte Anfrage an der alten Adresse liegt dann in der Zukunft: Der Verlauf zeigt sie nicht, und das Gerät gilt
        nicht als still, wenn es unter einer anderen Adresse fragt."""
        self.run_for(DAY + H, (IP1, MAC_A), (IP3, MAC_B))
        for ip, name in ((IP1, "Tablet"), (IP3, "Drucker")):
            clientinfo.set_meta(ip, name)
            clients3.save_rule(ip, {"silent_h": 2}, emit=self.emit)
        self.tick()
        self.t -= 20 * H
        self.run_for(H, (IP1, MAC_B), (IP3, MAC_A), step=60.0)
        self.assertEqual(self.names(), {})
        self.run_for(8 * H, (IP1, MAC_B), (IP3, MAC_A))
        self.assertEqual(self.alarms("silent"), [])
        self.run_for(3 * H, (IP1, MAC_B))                                 # das Tablet verstummt wirklich
        self.assertEqual([level for level, *_rest in self.alarms("silent")], ["warn"])

    def test_verlauf_im_zweifel_ohne_werte_aus_der_zukunft(self):
        self.known()
        self.run_for(DAY, (IP1, MAC_A))
        self.t -= 20 * H
        self.ask(IP1, MAC_B, offset=0.005)
        clientmon._MONITOR.flush_samples()
        self.assertEqual([p[1] for p in clientinfo.detail(IP1, {})["samples"]], [0.005])

    def test_repeater_gleich_nach_dem_update_keine_frage(self):
        """1.19 merkte sich nicht, wer gleichzeitig fragte. Bis das klar ist, fragt keine Zeile „Ist das …?“."""
        ips = (IP1, IP2, IP3)
        self.run_for(DAY + H, *((ip, MAC_A) for ip in ips))
        for ip in ips:
            for key in ("mac_since", "mac_watch", "mac_n"):
                self.table.clients[ip].pop(key)
        clientmon._MONITOR._persist()
        old_tables((IP1, "Handy", "", None, self.t))
        self.pass_time(4 * H)      # auch, wenn der Dienst länger stand
        self.reset()
        self.monitor()

        def asked():
            return [ip for ip in (IP2, IP3) if self.row(f"ip:{ip}")["suggestion"]]
        self.assertEqual(asked(), [])
        for ip in (*ips, *ips):
            self.ask(ip, MAC_A)
            self.tick()
            self.assertEqual(asked(), [], ip)
        self.assertIn(MAC_A, clientdev.neutral())

    def test_umzug_vor_dem_update_fragt_nach_zwei_stunden(self):
        self.run_for(DAY + H, (IP1, MAC_A))
        self.ask(IP2, MAC_A, 2)
        for ip in (IP1, IP2):
            for key in ("mac_since", "mac_watch", "mac_n"):
                self.table.clients[ip].pop(key)
        clientmon._MONITOR._persist()
        old_tables((IP1, "Tablet", "", None, self.t))
        self.reset()
        self.monitor()
        self.ask(IP2, MAC_A, 50, version=3)      # andere Kennung: wandert nicht von selbst
        self.assertIsNone(self.row(f"ip:{IP2}")["suggestion"])
        self.ask(IP2, MAC_A, 80, version=3)
        self.assertEqual(self.row(f"ip:{IP2}")["suggestion"]["kind"], "move")

    def test_ohne_mac(self):
        self.known(mac=None)
        self.stays((IP2, None), suggestion=None)

    def test_drei_ipv4_mit_einer_mac(self):
        self.known()
        self.run_for(2 * H, (IP1, MAC_A), (IP2, MAC_A), (IP3, MAC_A))
        self.assertFalse(self.device(IP1)["auto"])
        self.stays((IP2, MAC_A), (IP3, MAC_A), suggestion=None)
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.restart()   # die Einsicht überlebt den Neustart
        self.stays((IP2, MAC_A), suggestion=None)

    def test_ntp_gui_war_aus(self):
        self.known()
        clientmon._MONITOR._persist()
        self.pass_time(10 * H)
        self.reset()
        self.monitor()
        self.run_for(1800, (IP2, MAC_A))
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.assertEqual(self.row(f"ip:{IP2}")["suggestion"]["kind"], "move")

    def test_messung_war_aus(self):
        """Nur die Messung aus, ntp-gui lief weiter: Die Pause ist keine Stille."""
        self.known()
        self.tick()
        clientmon._MONITOR._persist()
        self.pass_time(10 * H)
        self.monitor()
        self.run_for(1800, (IP2, MAC_A))
        self.assertEqual(self.names(), {IP1: "Tablet"})

    def test_ohne_messwert_der_alten_adresse_nur_vorschlag(self):
        self.known()
        self.table.forget([IP1])
        self.stays()

    def test_uhrsprung(self):
        self.known()
        self.ask(IP2, MAC_A, 2)
        self.t += 50 * H   # nur die Wanduhr
        self.ask(IP2, MAC_A, 2)
        self.tick()
        self.assertEqual(self.names(), {IP1: "Tablet"})

    def test_anderer_fingerabdruck(self):
        self.known()
        for _ in range(30):
            self.ask(IP2, MAC_A, gap=H, version=3)
            self.tick()
        self.stays((IP3, MAC_B), seconds=600)

    def test_mac_nur_ueber_hand(self):
        self.run_for(DAY + H, (IP1, MAC_A), (IP4, MAC_B))
        clientinfo.set_meta(IP1, "Tablet")
        self.act("join", {"id": f"d:{self.device(IP1)['id']}"}, self.item(IP4))
        self.stays((IP1, MAC_A), (IP2, MAC_B))

    def test_alte_adresse_zeigt_fremde_mac(self):
        self.known()
        self.stays((IP1, MAC_B), (IP2, MAC_A), seconds=5 * H)
        self.assertEqual(self.names(), {})

    def test_neue_mac_wartet_einen_tag(self):
        self.run_for(H, (IP1, MAC_A))
        clientinfo.set_meta(IP1, "Tablet")
        self.stays(seconds=10 * H)

    def test_hin_und_her(self):
        self.known()
        self.run_for(2 * H, (IP2, MAC_A))
        self.assertEqual(self.names(), {IP2: "Tablet"})
        self.ask(IP1, MAC_A)
        self.tick()
        self.assertEqual(self.names(), {IP1: "Tablet"})   # Rückkehr: sofort
        self.ask(IP2, MAC_A)
        self.tick()
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.assertFalse(self.device(IP1)["auto"])
        self.run_for(30 * H, (IP1, MAC_A), (IP2, MAC_A))
        self.assertEqual(self.names(), {IP1: "Tablet"})

    def test_rueckkehr_nach_kurzem_umzug(self):
        self.known()
        self.run_for(2 * H, (IP2, MAC_A))
        self.run_for(5 * H, (IP1, MAC_A))
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.assertTrue(self.device(IP1)["auto"])

    def test_vor_dem_stellen_der_uhr_lernt_nichts(self):
        self.known()
        snapshot = {IP1: {}, IP2: {"mac": MAC_A, "mac_n": 9, "last_seen": 1000.0, "mac_since": 0.0}}
        self.assertEqual(clientdev.learn(snapshot, 5000.0), 0)

    def test_learn_wirft_nie(self):
        with mock.patch.object(clientdev, "_learn", side_effect=ValueError("x")), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(clientdev.learn({}, self.t), 0)

    def test_gateway_mac_lernt_nichts(self):
        self.gateway = MAC_A
        self.known()
        self.stays(suggestion=None)
        self.ask(IP1, MAC_A)
        self.assertEqual(self.names(), {IP1: "Tablet"})


class V6Test(World):
    EUI = "fe80::5eff:fe00:5301"   # aus MAC_A gebildet

    def test_eui64_sofort_andere_erst_nach_bestaetigung(self):
        ident = self.known()
        self.ask(self.EUI, MAC_A)
        self.ask(V6, MAC_A)
        self.tick()
        self.assertEqual(self.row(f"d:{ident}")["addresses"], [IP1, self.EUI])
        self.assertIsNone(next(r for r in clientdev.View().rows() if r["id"] == f"ip:{V6}")["suggestion"])   # nur im Dialog
        self.assertEqual(self.row(f"ip:{V6}")["suggestion"]["kind"], "v6")
        self.act("confirm", self.item(V6), device=f"d:{ident}")
        self.ask("2001:db8::99", MAC_A)
        self.tick()
        self.assertIn("2001:db8::99", self.row(f"d:{ident}")["addresses"])

    def test_fremde_eui64_macht_die_mac_neutral(self):
        self.known()
        self.ask("fe80::5eff:fe00:5399", MAC_A)
        self.tick()
        self.assertFalse(self.device(IP1)["auto"])

    def test_ipv6_endet_nach_sieben_tagen(self):
        ident = self.known()
        self.ask(self.EUI, MAC_A)
        self.tick()
        self.run_for(6 * DAY, (IP1, MAC_A), step=H)
        self.assertIn(self.EUI, self.row(f"d:{ident}")["addresses"])
        self.run_for(2 * DAY, (IP1, MAC_A), step=H)
        self.assertEqual(self.row(f"d:{ident}")["addresses"], [IP1])


class ForeignTest(World):
    """Punkt 6 bis 8: fremde MAC, Alarme und Namen in Meldungen, Verlauf."""

    def test_name_sofort_weg_auch_nach_neustart(self):
        ident = self.known()
        self.ask(IP1, MAC_B)
        self.assertEqual(self.names(), {})
        row = self.row(f"ip:{IP1}")
        self.assertEqual((row["name"], row["suggestion"]), ("", {"kind": "changed", "device": f"d:{ident}", "name": "Tablet"}))
        self.restart()
        self.assertEqual(self.names(), {})
        self.ask(IP1, MAC_B)
        self.tick()
        self.assertIsNone(clientdev.owner(IP1))   # abgetrennt
        self.assertEqual(self.row(f"ip:{IP1}")["suggestion"]["kind"], "changed")
        self.assertEqual(self.row(f"d:{ident}")["addresses"], [])

    def test_einzelnes_fremdpaket(self):
        self.known(rule={"mute": True, "silent_h": 3})
        self.ask(IP1, MAC_B, gap=5)
        self.assertIs(clientdev.event_data(IP1)["notify"], False)
        self.tick()
        self.ask(IP1, MAC_A, gap=5)
        self.pass_time(120)
        self.tick()
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.assertTrue(clients3.is_muted(IP1))
        self.assertEqual(self.alarms(), [])

    def test_alarm_nennt_nie_den_neuen_namen(self):
        ident = self.known(rule={"silent_h": 1})
        self.ask(IP1, MAC_B, 3)
        self.tick()
        clientinfo.set_meta(IP1, "Fernseher")
        self.run_for(2 * H, (IP1, MAC_B))
        event = next(e for e in self.sink if e["data"].get("rule") == "silent")
        self.assertEqual((event["level"], event["data"]["address"], event["data"]["device"]), ("warn", IP1, ident))
        texts = [clientinfo.with_display_titles([event])[0]["display_title"]]
        with mock.patch.object(notify, "_known", return_value=([], {})):
            texts.append(notify.outgoing(notify.ChannelRouter._message(event, event["title"]))["title"])
            late = {"title": event["title"], "time": self.t + 99}
            texts.append(notify.outgoing({**notify.ChannelRouter._message(event, event["title"]), **late})["title"])
            with mock.patch.object(events, "level_counts", return_value={"warn": 1}), \
                    mock.patch.object(events, "query", return_value=[event]):
                digest = notify.build_digest({}, "2026-09-21", self.t - DAY, self.t)
            lines, withheld = notify._digest_lines(digest["digest"])
        self.assertEqual(withheld, 0)
        for text in [*texts, *lines]:
            self.assertIn("Tablet", text)
            self.assertNotIn("Fernseher", text)
        self.assertNotIn("device_id", egress.NOTIFY_FIELDS)
        # Gelöschtes Gerät: kein Name, nicht der des Nachfolgers.
        self.act("remove", {"id": f"d:{ident}"})
        self.assertEqual(clientdev.name_for(IP1, event["t"], ident), "")
        self.assertEqual(clientdev.name_for(IP1), "Fernseher")

    def test_ereignis_ohne_id_gehoert_dem_damaligen_besitzer(self):
        self.known()
        before = self.t
        self.ask(IP1, MAC_B, 3)
        self.tick()
        clientinfo.set_meta(IP1, "Fernseher")
        self.assertEqual((clientdev.name_for(IP1, before), clientdev.name_for(IP1, self.t)), ("Tablet", "Fernseher"))

    def test_ersatzeintrag_und_adresswechsel_sind_keine_anfrage(self):
        self.known(rule={"silent_h": 1})
        self.run_for(2 * H)
        self.assertEqual(len(self.alarms("silent")), 1)
        self.run_for(2 * H, (IP1, MAC_B))     # Ersatzeintrag: ein anderes Gerät fragt an der Adresse
        self.assertEqual(len(self.alarms("silent")), 1)
        self.restart()
        self.run_for(H, (IP1, MAC_B))
        self.assertEqual(len(self.alarms("silent")), 1)
        self.ask(IP2, MAC_A, 2)
        clientinfo.set_meta(IP2, None)
        self.act("confirm", self.item(IP2), device=self.row(f"ip:{IP2}")["suggestion"]["device"])
        self.tick()
        self.assertEqual(self.alarms("silent")[-1], ("info", IP1, f"{IP1}#still"))

    def test_ersatzeintrag_mit_aelterem_zeitpunkt(self):
        self.known(rule={"silent_h": 1})
        self.run_for(2 * H)
        store.execute("UPDATE client_addresses SET seen = seen - 200")    # wird nur alle 5 min geschrieben
        self.restart()
        self.ask(IP1, MAC_B)
        clients3.tick({}, self.emit, self.t)
        self.assertEqual([level for level, _ip, _subject in self.alarms("silent")], ["warn"])

    def test_verlauf_und_uhrguete_beginnen_mit_dem_geraet(self):
        self.known()
        self.ask(IP1, MAC_B, 30, offset=0.9)
        start = clientmon.macs()[IP1]["mac_since"]
        self.tick()
        clientinfo.set_meta(IP1, "Fernseher")
        clientmon._MONITOR.flush_samples()
        detail = clientinfo.detail(IP1, {})
        self.assertTrue(detail["samples"])
        self.assertGreaterEqual(min(p[0] for p in detail["samples"]), start)
        self.assertGreaterEqual(detail["entry"]["first_seen"], start)
        self.assertEqual(detail["entry"]["requests"], 30)
        self.assertAlmostEqual(clients3.quality_all(fresh=True)[IP1]["median"], 0.9, 3)
        self.assertGreaterEqual(min(p[0] for p in clients3._recent_from_samples(IP1, self.t)), start)
        old = clientdev.spans(next(k for k, d in clientdev.state().devices.items() if d["name"] == "Tablet"))
        points = clientmon.samples(IP1, 0, spans=old)
        self.assertTrue(points)
        self.assertLess(max(p[0] for p in points), start)

    def test_namenloser_nachfolger_erbt_keinen_messpunkt(self):
        self.known()
        self.run_for(3 * H, (IP2, MAC_A))      # das benannte Gerät ist umgezogen
        self.run_for(H, (IP1, MAC_B))
        view = clientmon.macs()[IP1]
        self.assertGreaterEqual(clientdev.start_of(IP1), view["mac_since"])
        points = clientdev.detail({"ip": IP1}, {}, 0, [])["samples"]
        self.assertGreaterEqual(points[0][0], view["mac_since"])

    def test_stundenwerte_nur_ganze_stunden(self):
        clients3._migrate(store)
        rows = [(IP1, h, n, 0.1, 0.1, 0.1, 0.1) for h, n in ((10, 5), (11, 5), (12, 5))] + [(IP2, 11, 9, 0.2, 0.2, 0.2, 0.2)]
        with store.transaction() as conn:
            conn.executemany("INSERT INTO client_hourly VALUES(?, ?, ?, ?, ?, ?, ?)", rows)
        found = clients3.hourly(IP1, 0, spans=[(IP1, 10 * H + 1, 12.5 * H), (IP2, 0, None)])
        self.assertEqual([(int(r[0] // H), r[1]) for r in found], [(11, 9)])

    def test_pendler_uebernimmt_nicht_den_namen_an_einer_fremden_adresse(self):
        self.known(name="Tablet")
        self.run_for(DAY + H, (IP3, MAC_B))
        clientinfo.set_meta(IP3, "Drucker")
        self.run_for(2 * H, (IP1, MAC_A), (IP2, MAC_A))   # pendelt: Die MAC gilt jetzt als geteilt
        self.assertIn(MAC_A, clientdev.neutral())
        self.ask(IP3, MAC_B)
        self.assertEqual(self.names(), {IP1: "Tablet", IP3: "Drucker"})
        self.ask(IP3, MAC_A)
        self.assertTrue(clientdev.owner(IP3)["doubt"])
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.assertEqual(self.row(f"ip:{IP3}")["name"], "")
        self.run_for(H, (IP3, MAC_A))
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.assertEqual(self.row(f"ip:{IP3}")["suggestion"]["name"], "Drucker")   # fragt nach, statt zu raten
        self.ask(IP3, MAC_B)
        self.tick()
        self.assertEqual(self.names(), {IP1: "Tablet", IP3: "Drucker"})

    def test_geteilte_mac_ohne_geraet_bleibt_neutral(self):
        self.known()
        self.run_for(H, (IP2, MAC_C), (IP3, MAC_C))   # Repeater, zu dem nichts angelegt ist
        self.assertIn(MAC_C, clientdev.neutral())
        self.run_for(H, (IP1, MAC_C))
        self.assertEqual(self.names(), {IP1: "Tablet"})

    def test_gateway_mac_bleibt_neutral_auch_mit_eigenem_namen(self):
        self.known(IP4, MAC_C, "Router")
        self.known()
        self.gateway = MAC_C
        self.run_for(H, (IP1, MAC_C), (IP4, MAC_C))
        self.assertEqual(self.names(), {IP1: "Tablet", IP4: "Router"})

    def test_entfernen_laesst_die_adresse_dem_pendler(self):
        self.known(name="Tablet")
        ident = self.known(IP3, MAC_B, "Drucker")
        self.run_for(2 * H, (IP1, MAC_A), (IP2, MAC_A))
        self.run_for(H, (IP3, MAC_A))
        self.act("remove", {"id": f"d:{ident}"})
        self.assertIsNotNone(self.row(f"ip:{IP3}"))

    def test_schreiben_trennt_zuerst(self):
        ident = self.known()
        self.ask(IP1, MAC_B)
        clientinfo.set_meta(IP1, "Fernseher")
        clients3.save_rule(IP1, {"silent_h": 5})
        devices = clientdev.state().devices
        self.assertEqual((devices[ident]["name"], devices[ident]["silent_h"]), ("Tablet", None))
        self.assertEqual(self.names(), {IP1: "Fernseher"})


    def test_messwert_des_vorgaengers_gilt_nicht_fuer_das_geraet(self):
        """Umzug auf (oder Name für) eine Adresse, an der vorher ein anderes Gerät mit falscher Uhr fragte."""
        self.known()
        self.ask(IP2, MAC_B, 20, offset=5.0)
        for _ in range(6):
            self.ask(IP2, MAC_A, gap=1024.0, offset=0.001)
            self.tick()
        self.assertEqual(self.names(), {IP2: "Tablet"})
        self.assertAlmostEqual(self.row(f"ip:{IP2}")["entry"]["ewma"], 0.001)
        self.ask(IP3, MAC_B, 20, offset=5.0)
        self.ask(IP3, MAC_C, 3, offset=0.001)
        clientinfo.set_meta(IP3, "Laptop")
        self.assertAlmostEqual(self.row(f"ip:{IP3}")["entry"]["ewma"], 0.001)

    def test_entwarnung_nennt_nicht_das_neue_geraet(self):
        """Offener Alarm der allgemeinen Schwelle: Bekommt ein anderes Gerät die Adresse, schließt er still."""
        self.known()
        with mock.patch.object(settings, "values", lambda: {"clients_alarm_ms": 100}), \
                mock.patch.object(server.STATE_WATCH, "_emit", self.emit), \
                mock.patch.object(server, "_client_alarms_persist", lambda **_kw: None):
            for _ in range(3):
                self.ask(IP1, MAC_A, offset=9.0)
                self.tick()
                server.client_alarms()
            self.assertEqual([e["level"] for e in self.sink], ["warn"])
            self.ask(IP1, MAC_B, offset=0.001)
            clientinfo.set_meta(IP1, "Drucker")
            for _ in range(4):
                self.tick()
                server.client_alarms()
                self.ask(IP1, MAC_B, offset=0.001)
        self.assertEqual([(e["level"], e["data"].get("notify")) for e in self.sink], [("warn", None), ("info", False)])
        self.assertNotIn("wieder im Rahmen", self.sink[-1]["title"])


    def test_erste_messung_und_letzter_punkt_genau_getrennt(self):
        """Die Messzeit ist auf ms gerundet, der Wechsel nicht: Die erste Anfrage gehört trotzdem dem neuen Gerät."""
        ident = self.known()
        self.t = float(int(self.t)) + 0.0004
        self.ask(IP1, MAC_B, 2, gap=128.0, offset=0.4)
        since = clientmon.macs()[IP1]["mac_since"]
        clientmon._MONITOR.flush_samples()
        self.assertLess(max(p[0] for p in clientmon.samples("", 0, spans=clientdev.spans(ident))), since)
        self.tick()
        self.assertEqual(clientmon.client(IP1)["count"], 2)
        self.assertLess(max(p[0] for p in clientmon.samples("", 0, spans=clientdev.spans(ident))), since)

    def test_uhr_zurueck_und_dann_anderes_geraet(self):
        """Nach einem Rücksprung liegen Werte des Vorgängers zeitlich nach dem Wechsel. Sie gehören trotzdem ihm."""
        self.known()
        self.run_for(DAY, (IP1, MAC_A))
        self.t -= 20 * H
        self.ask(IP1, MAC_A, 3, offset=0.4)
        self.ask(IP1, MAC_B, 3, gap=130.0, offset=0.005)
        since = clientmon.macs()[IP1]["mac_since"]
        clientmon._MONITOR.flush_samples()
        self.tick()
        self.assertEqual({p[1] for p in clientmon.client(IP1)["recent"]}, {0.005})
        clientinfo.set_meta(IP1, "Uhr")
        points = clientinfo.detail(IP1, {})["samples"]
        self.assertEqual([p[1] for p in points], [0.005] * 3)
        self.assertTrue(store.query("SELECT 1 FROM clientmon_samples WHERE ip=? AND t < ?", (IP1, since)))   # davor bleibt alles

    def test_liste_mischt_keine_werte_zweier_geraete(self):
        self.known()
        self.ask(IP1, MAC_A, 5, offset=0.001)
        self.ask(IP1, MAC_B, offset=0.4)
        entry = self.row(f"ip:{IP1}")["entry"]
        self.assertAlmostEqual(entry["ewma"], 0.4)
        self.assertEqual((entry["count"], entry["requests"]), (1, 1))
        self.assertFalse({"mac", "recent", "mac_since"} & set(entry))


class RemoveTest(World):
    """Punkt 9: Entfernen und Verstecken."""

    def test_entfernen_waehrend_persist(self):
        ident = self.known(rule={"silent_h": 1})
        clientmon._MONITOR.flush_samples()
        monitor, real = clientmon._MONITOR, store.transaction
        fired = []

        @contextlib.contextmanager
        def late():
            if not fired:      # _persist hat seinen Stand schon genommen
                fired.append(1)
                self.act("remove", {"id": f"d:{ident}"})
            with real() as conn:
                yield conn
        with mock.patch.object(store, "transaction", late):
            monitor._persist()
        self.assertTrue(fired)
        for table in ("clientmon_clients", "client_devices", "client_addresses", "clientmon_samples", "client_inventory"):
            self.assertEqual(store.query(f"SELECT * FROM {table}"), [], table)
        self.assertEqual(clientmon.status()["clients"], {})

    def test_chronyd_zeile_bleibt_weg_bis_neu_gefragt_wird(self):
        self.known()
        self.chronyd = [{"address": IP1, "ntp_packets": 9, "ntp_last_rx": 30, "ntp_interval": 6}]
        self.assertEqual(self.act("remove", {"id": f"d:{self.device(IP1)['id']}"}), {"removed": 1})
        self.assertEqual(self.act("remove", self.item(IP1)), {"removed": 1})   # schon weg zählt mit
        self.assertEqual((clientdev.View(self.chronyd).rows(), server._visible_rows(self.chronyd)), ([], []))
        self.pass_time(100)
        self.chronyd[0]["ntp_last_rx"] = 1
        self.assertEqual([r["id"] for r in clientdev.View(self.chronyd).rows()], [f"ip:{IP1}"])
        self.assertEqual(len(server._visible_rows(self.chronyd)), 1)

    def test_fremdes_geraet_entfernen_gibt_den_namen_nicht_zurueck(self):
        ident = self.known()
        self.ask(IP1, MAC_B)
        self.chronyd = [{"address": IP1, "ntp_packets": 9, "ntp_last_rx": 0, "ntp_interval": 6}]
        self.act("remove", self.item(IP1))
        self.assertEqual(self.names(), {})
        self.assertEqual([(r["id"], r["addresses"]) for r in clientdev.View(self.chronyd).rows()], [(f"d:{ident}", [])])

    def test_geteilte_mac_kein_neues_geraet(self):
        self.known()
        self.run_for(H, (IP1, MAC_A), (IP2, MAC_A))
        clientinfo.set_meta(IP2, "Steckdose")
        self.act("remove", {"id": f"d:{self.device(IP1)['id']}"})
        self.assertEqual(self.names(), {IP2: "Steckdose"})
        self.assertIn(IP2, clientmon.status()["clients"])
        count = clients3.INVENTORY.status()["known"]
        self.run_for(H, (IP2, MAC_A))
        self.assertEqual(clients3.INVENTORY.status()["known"], count)

    def test_entferntes_geraet_ist_danach_neu(self):
        self.known()
        self.act("remove", {"id": f"d:{self.device(IP1)['id']}"})
        self.run_for(700, (IP1, MAC_A))
        self.assertEqual(self.names(), {})
        self.assertTrue(store.query("SELECT 1 FROM client_inventory WHERE key=? AND first_seen > ?", ("mac:" + MAC_A, self.t - H)))

    def test_alte_adresse_taucht_nach_31_tagen_nicht_auf(self):
        self.known()
        self.run_for(2 * H, (IP2, MAC_A))
        self.chronyd = [{"address": IP1, "ntp_packets": 9, "ntp_last_rx": 2 * H, "ntp_interval": 6}]
        for _ in range(65):
            self.run_for(12 * H, (IP2, MAC_A), step=2 * H)
            self.chronyd[0]["ntp_last_rx"] += 12 * H
            ids = [r["id"] for r in clientdev.View(self.chronyd).rows()]
            self.assertEqual(ids, [f"d:{self.device(IP2)['id']}"])
        self.assertNotIn(IP1, clientmon.status()["clients"])

    def test_offene_alarme_schliessen_still(self):
        self.known(rule={"silent_h": 1})
        self.run_for(2 * H)
        self.act("remove", {"id": f"d:{self.device(IP1)['id']}"})
        last = self.sink[-1]
        self.assertEqual((last["level"], last["data"]["subject"], last["data"]["notify"]), ("info", f"{IP1}#still", False))


class BackupTest(World):
    """Punkt 10 (Schema 1 und 2 prüft zusätzlich test_backup)."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(owndevices, "target_reason", lambda ip, env=None: None)
        patch.start()
        self.addCleanup(patch.stop)

    def test_sicherung_ohne_reine_pruefungen(self):
        self.known(rule={"silent_h": 3, "mute": True})
        self.act("update", name="Geheimer Schrank", check={"address": "192.0.2.77"})
        before = dump("client_devices", "client_addresses")
        path = os.path.join(self.tmp, "s.tar.gz")
        backup.create(path, "1.20.0-test")
        blob = Path(path).read_bytes()
        staged = backup.stage_upload(io.BytesIO(blob), len(blob))
        self.assertEqual((staged["preview"]["names"], staged["preview"]["rules"]), (1, 1))
        parts = backup._PENDING[staged["token"]]["parts"]
        content = b"".join((Path(parts) / name).read_bytes() for name in os.listdir(parts))
        self.assertIn(b"Tablet", content)
        self.assertNotIn("Geheimer Schrank".encode(), content)
        self.assertNotIn(b"192.0.2.77", content)
        clientinfo.set_meta(IP1, "Anders")
        backup.apply(staged["token"])
        self.assertEqual(self.names(), {IP1: "Tablet"})
        self.assertEqual(dump("client_devices", "client_addresses"), before)
        self.assertEqual([c["name"] for c in owndevices.list_raw()], ["Geheimer Schrank"])

    def test_alte_sicherung_loest_keinen_stille_alarm_aus(self):
        self.known(rule={"silent_h": 3})
        path = os.path.join(self.tmp, "s.tar.gz")
        clientmon._MONITOR._persist()
        rule = (3.0, None, 0, 0, "", "{}")
        ident = self.device(IP1)["id"]
        backup.create(path, "1.20.0-test")
        self.run_for(2 * DAY, (IP1, MAC_A))
        blob = Path(path).read_bytes()

        def as_old(conn):      # wie eine Sicherung aus 1.19: Namen und Regeln je Adresse, neue Geräte-Kennungen
            conn.execute("DELETE FROM main.client_devices")
            conn.execute("DELETE FROM main.client_addresses")
            conn.execute("INSERT INTO main.clientmon_meta VALUES(?, 'Tablet', '', 1)", (IP1,))
            conn.execute("INSERT INTO main.client_rules(ip, silent_h, offset_ms, offset_min, mute, expect, state, updated) "
                         "VALUES(?, ?, ?, ?, ?, ?, ?, 1)", (IP1, *rule))
            tidy(conn)
        tidy = clientdev.tidy_restored
        with mock.patch.object(clientdev, "tidy_restored", as_old):
            backup.apply(backup.stage_upload(io.BytesIO(blob), len(blob))["token"])
        self.assertNotEqual(self.device(IP1)["id"], ident)
        self.tick()
        self.assertEqual(self.alarms("silent"), [])
        self.run_for(4 * H)
        self.assertEqual([level for level, *_rest in self.alarms("silent")], ["warn"])

    def test_einspielen_behaelt_wer_dort_gerade_fragt(self):
        self.known()
        clientmon._MONITOR._persist()
        path = os.path.join(self.tmp, "s.tar.gz")
        backup.create(path, "1.20.0-test")
        blob = Path(path).read_bytes()
        self.ask(IP1, MAC_B, 3)
        self.tick()
        self.assertEqual(self.names(), {})
        backup.apply(backup.stage_upload(io.BytesIO(blob), len(blob))["token"])
        self.assertEqual(self.names(), {})
        self.tick()
        self.assertIsNone(clientdev.owner(IP1))

    def test_manipulierte_zeilen(self):
        good = ("0123456789", "Name", "", None, None, 0, 0, "", "{}", 1, 1.0, 1.0)
        self.assertEqual(backup._valid_device(good), good)
        for at, value in ((0, "x"), (0, None), (1, "a\x00b"), (3, "viel"), (5, 1.5), (7, "DROP"), (9, 7), (11, None)):
            bad = tuple(value if i == at else v for i, v in enumerate(good))
            self.assertIsNone(backup._valid_device(bad), bad)
        state = backup._valid_device(good[:8] + (json.dumps({"silent": True, "silent_at": "<b>"}),) + good[9:])[8]
        self.assertEqual(json.loads(state), {"silent": True})
        good = (IP1, "0123456789", MAC_A, "name", 1.0, None, None)
        self.assertEqual(backup._valid_address(good), good)
        for at, value in ((0, "nas"), (1, "zz"), (2, "keine"), (2, None), (3, "x"), (4, -1.0), (4, None), (5, "x"), (6, 0.5)):
            bad = tuple(value if i == at else v for i, v in enumerate(good))
            self.assertIsNone(backup._valid_address(bad), bad)

    def test_verwaistes_wird_aufgeraeumt(self):
        ident = self.known()
        self.act("update", {"id": f"d:{ident}"}, check={"kind": "ntp"})
        with store.transaction() as conn:
            conn.execute("DELETE FROM client_devices")
            conn.execute("INSERT INTO client_devices(id, name, created, updated) VALUES('00000000aa', 'Allein', 1, 1)")
            conn.execute("INSERT INTO client_removed VALUES('192.0.2.9', 1)")
            clientdev.tidy_restored(conn)
        self.assertEqual(dump("client_devices", "client_addresses", "client_removed"), [[], [], []])
        self.assertEqual(store.query("SELECT device FROM own_devices"), [(None,)])


class PrivacyTest(World):
    """Punkt 11: Was das Gerät nie verlässt."""

    def test_mac_name_und_kennung(self):
        ident = self.known(name="Zimmer Beispielkind", rule={"silent_h": 1})
        self.ask(IP1, MAC_B, 3)
        self.tick()   # Gerät ohne aktuelle Adresse
        self.assertEqual(self.names(), {})
        self.run_for(2 * H, (IP1, MAC_B))
        view = clientdev.View(self.chronyd)
        texts = [json.dumps(view.payload()), json.dumps(self.act("update", self.item(IP1), name="Fernseher"))]
        for key in (f"d:{ident}", f"d:{self.device(IP1)['id']}"):
            detail = clientdev.detail({"id": key}, {}, 0, [])
            texts.append(json.dumps({k: v for k, v in detail.items() if k != "mac"}))
        texts += [json.dumps(e) for e in self.sink]
        for text in texts:
            self.assertIsNone(MAC_RE.search(text), text[:300])
            self.assertNotIn("mac_", text)
        self.assertNotIn("Beispielkind", json.dumps(self.sink))
        self.assertIn("Zimmer Beispielkind", diagnostics._client_names())
        with mock.patch.object(clientdev, "State", side_effect=OSError("kaputt")):
            clientdev.drop_cache()
            self.assertIn("Zimmer Beispielkind", diagnostics._client_names())   # letzte bekannte Liste
        import mqtt
        import opsmetrics
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            clientdev.learn(clientmon.private_snapshot(), self.t)
            metrics = repr(opsmetrics.collect({"metrics_group_names": True}, server.STATE_WATCH)) + repr(mqtt.status())
        for text in (metrics, out.getvalue()):
            for secret in ("Beispielkind", "Fernseher", ident, MAC_A, MAC_B):
                self.assertNotIn(secret, text)

    def test_neuer_name_gilt_sofort_im_filter(self):
        notify._KNOWN["t"] = self.mono
        clientinfo.set_meta(IP1, "Neu")
        self.assertEqual(notify._KNOWN["t"], float("-inf"))


class ApiTest(World):
    """Punkt 12 und die Schnittstelle: Aktionen, Felder, Fehler."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(owndevices, "target_reason",
                                  lambda ip, env=None: "gesperrt" if str(ip).startswith("203.") else None)
        patch.start()
        self.addCleanup(patch.stop)

    def test_teilweises_update(self):
        ident = {"id": f"d:{self.known(rule={'silent_h': 3, 'offset_ms': 50, 'expect': 'chrony'})}"}
        self.act("update", ident, note="Regal")
        row = self.act("update", ident, rule={"offset_ms": 80})["device"]
        self.assertEqual(row["name"], "Tablet")
        rule = clients3.rules()[IP1]
        self.assertEqual((rule["silent_h"], rule["offset_ms"], rule["expect"]), (3.0, 80, "chrony"))
        self.assertEqual(clientinfo.all_meta()[IP1]["note"], "Regal")
        self.act("update", ident, check={"address": IP1, "tolerance_ms": 20})
        with mock.patch.object(owndevices.Poller, "_soon") as soon:
            self.act("update", ident, name="iPad", check={"tolerance_ms": 20})
            soon.assert_not_called()       # nichts an der Prüfung geändert
            row = self.act("update", ident, check={"interval_s": 128})["device"]
            soon.assert_called_once()
        self.assertEqual((row["check"]["tolerance_ms"], row["check"]["interval_s"]), (20, 128))
        self.assertEqual(owndevices.list_raw()[0]["name"], "iPad")

    def test_fehler_in_check_aendert_nichts(self):
        ident = {"id": f"d:{self.known()}"}
        before = dump("client_devices", "client_addresses", "own_devices", "own_devices_meta")
        for check, field, code in (({"address": "203.0.113.1"}, "address", "NETGUARD_BLOCKED"),
                                   ({"interval_s": 1}, "interval_s", "VALIDATION"), ({"kind": "x"}, "kind", "VALIDATION")):
            error = self.refused(code, "update", ident, name="Anders", check=check, checks_enabled=True)
            self.assertEqual((error.status, error.extra["field"]), (422, field))
            if field == "address":
                self.assertEqual(str(error), "gesperrt")   # „Adresse“ steht schon am Feld
        self.refused("VALIDATION", "update", ident, name="Anders", check={"address": IP1}, server_ip="kein")
        self.assertEqual(dump("client_devices", "client_addresses", "own_devices", "own_devices_meta"), before)
        self.assertEqual(self.names(), {IP1: "Tablet"})

    def test_veraltete_rev(self):
        self.ask(IP1, MAC_A)
        item = self.item(IP1)
        self.ask(IP1, MAC_B)
        self.assertEqual(self.refused("DEVICE_CHANGED", "update", item, name="X").status, 409)
        self.refused("DEVICE_CHANGED", "remove", item)
        self.refused("VALIDATION", "update", {"id": f"ip:{IP1}"}, name="X")
        self.assertEqual(self.names(), {})
        row = self.act("update", self.item(IP1), name="X")["device"]
        self.assertTrue(row["id"].startswith("d:"))

    def test_neu_nur_als_pruefung(self):
        self.assertEqual(self.refused("VALIDATION", "update", name="NAS").extra["field"], "address")
        self.assertEqual(self.refused("VALIDATION", "update", check={"address": "nas.example.org"}).extra["field"], "name")
        row = self.act("update", name="NAS", check={"address": "nas.example.org"}, checks_enabled=True)["device"]
        self.assertEqual((row["name_from"], row["main"], row["addresses"], row["check"]["state"]), ("check", None, [], "pending"))
        self.assertEqual(self.names(), {})      # nie über die alten Wege
        self.assertEqual(store.query("SELECT * FROM client_devices"), [])
        for field in ({"note": "x"}, {"rule": {"silent_h": 1}}):
            self.assertEqual(self.refused("VALIDATION", "update", {"id": row["id"]}, **field).status, 422)
        self.assertTrue(self.act("update", {"id": row["id"]}, mute=True, name="NAS 2")["device"]["mute"])
        self.assertTrue(owndevices.list_raw()[0]["muted"])
        event = owndevices.Poller._event(owndevices.list_raw()[0], "down", "warn", "x", False)
        self.assertIs(event[3]["notify"], False)
        self.assertEqual(self.act("update", {"id": row["id"]}, check=None), {"device": None})

    def test_geprueft_und_fragend_verbinden(self):
        row = self.act("update", name="NAS", check={"address": IP1})["device"]
        self.ask(IP1, MAC_A)
        ask = self.row(f"ip:{IP1}")
        self.assertEqual(ask["suggestion"], {"kind": "same_address", "device": row["id"], "name": "NAS"})
        done = self.act("confirm", self.item(IP1), device=row["id"])["device"]
        self.assertEqual((done["name"], done["name_from"], done["check"]["current"]), ("NAS", "check", True))
        self.assertEqual(self.row(row["id"])["id"], done["id"])     # own: einer verknüpften Prüfung führt zu d:
        self.assertEqual(self.names(), {})
        back = self.act("split", {"id": done["id"]}, check=True)["device"]
        self.assertEqual((back["id"], back["check"], back["suggestion"]), (f"ip:{IP1}", None, None))

    def test_von_selbst_verknuepfen(self):
        self.act("update", name="NAS", check={"address": IP1}, checks_enabled=True)
        self.ask(IP1, MAC_A, 2)
        self.tick()
        self.assertEqual(clientdev.state().devices, {})     # noch kein Ergebnis
        check = owndevices.list_raw()[0]
        poll = owndevices.poller()
        poll.results[check["id"]] = {**poll._blank(), "state": "ok", "last_attempt": self.t, "last_ok": self.t}
        self.tick()
        row = self.row(f"ip:{IP1}")
        self.assertEqual((row["check"]["id"], row["name"], self.names()), (check["id"], "NAS", {}))
        self.assertEqual(self.act("remove", {"id": row["id"]}), {"removed": 1})
        self.assertEqual(owndevices.list_raw(), [])

    def test_zusammenlegen(self):
        self.run_for(H, (IP1, MAC_A), (IP2, MAC_B))
        clientinfo.set_meta(IP1, "Laptop", "WLAN")
        clients3.save_rule(IP1, {"mute": True})
        clientinfo.set_meta(IP2, "Laptop Kabel")
        clients3.save_rule(IP2, {"silent_h": 4})
        a, b = ({"id": f"d:{self.device(ip)['id']}"} for ip in (IP1, IP2))
        error = self.refused("JOIN_CONFLICT", "join", a, b)
        self.assertEqual((error.status, error.extra["fields"]), (409, ["name"]))
        row = self.act("join", a, b, confirm=True)["device"]
        self.assertEqual((row["id"], row["name"], row["mute"], sorted(row["addresses"])), (a["id"], "Laptop", False, [IP1, IP2]))
        self.assertEqual(clients3.rules()[IP1]["silent_h"], 4.0)
        row = self.act("split", a, address=IP2)["device"]
        self.assertEqual(row["addresses"], [IP1])
        self.assertEqual(self.refused("VALIDATION", "split", a, address=IP1).status, 422)

    def test_pruefung_mit_gleichem_namen_verbinden(self):
        ident = self.known(name="NAS")
        own = self.act("update", name="NAS", check={"address": IP4})["device"]
        row = self.act("join", {"id": own["id"]}, {"id": f"d:{ident}"})["device"]
        self.assertEqual((row["name"], row["name_from"], self.names()), ("NAS", "device", {IP1: "NAS"}))

    def test_viele_auf_einmal_lesen_die_tabellen_nicht_je_eintrag(self):
        ident = {"id": f"d:{self.known()}"}
        with mock.patch.object(clientdev, "State", side_effect=clientdev.State) as read:
            self.act("mute", *[ident] * clientdev.MAX_ITEMS, mute=True)
        self.assertLess(read.call_count, 5)

    def test_pruefung_auf_beiden_seiten(self):
        a = self.act("update", name="A", check={"address": IP1})["device"]
        b = self.act("update", name="B", check={"address": IP2})["device"]
        self.assertEqual(self.refused("CHECK_BOTH", "join", {"id": a["id"]}, {"id": b["id"]}).status, 409)

    def test_vorschlag_ablehnen(self):
        ident = self.known()
        self.ask(IP2, MAC_A, 2)
        self.tick()
        self.act("reject", self.item(IP2), device=f"d:{ident}")
        self.assertIsNone(self.row(f"ip:{IP2}")["suggestion"])
        self.assertFalse(clientdev.state().devices[ident]["auto"])
        self.ask(IP1, MAC_B)
        self.act("reject", self.item(IP1), device=f"d:{ident}")
        self.assertIsNone(self.row(f"ip:{IP1}")["suggestion"])
        self.assertIsNone(clientdev.owner(IP1))

    def test_vorschlag_bestaetigen(self):
        ident = self.known()
        self.ask(IP2, MAC_A, 2)
        row = self.act("confirm", self.item(IP2), device=f"d:{ident}")["device"]
        self.assertEqual((row["id"], row["addresses"]), (f"d:{ident}", [IP2]))

    def test_stumm_und_alles_oder_nichts(self):
        self.ask(IP1, MAC_A)
        self.ask(IP2, MAC_B)
        self.assertEqual(self.act("mute", self.item(IP1), self.item(IP2), mute=True), {"updated": 2})
        self.assertEqual({ip for ip in (IP1, IP2) if clients3.is_muted(ip)}, {IP1, IP2})
        a = {"id": f"d:{self.device(IP1)['id']}"}
        self.assertEqual(self.refused("NOT_FOUND", "mute", a, {"id": "d:0000000000"}, mute=False).status, 404)
        self.assertTrue(clients3.is_muted(IP1))
        self.act("mute", a, mute=False)
        self.assertEqual(self.row(f"ip:{IP1}")["id"], f"ip:{IP1}")     # leere Zeile verschwindet wieder

    def test_ungueltige_eingaben(self):
        for body in ([], {}, {"action": []}, {"action": "x"}, {"action": "mute", "items": "x"}, {"action": "mute", "items": [1]},
                     {"action": "mute", "items": [], "mute": True}, {"action": "remove", "items": [{"id": 5}]},
                     {"action": "remove", "items": [{"id": "ip:a", "rev": 0}]}, {"action": "mute", "items": [{}] * 201, "mute": True},
                     {"action": "join", "items": []}, {"action": "confirm", "items": [{"id": "d:0000000000"}]}):
            with self.assertRaises(clientdev.DeviceApiError) as caught:
                clientdev.act(body)
            self.assertIn(caught.exception.status, (404, 422), body)
        for rev in (float("nan"), float("inf"), "1", True, []):
            self.refused("VALIDATION", "mute", {"id": f"ip:{IP1}", "rev": rev}, mute=True)
        ident = {"id": f"d:{self.known()}"}
        for fields in ({"name": 5}, {"name": "x" * 500}, {"mute": 1}, {"rule": []}, {"rule": {"mute": True}}, {"rule": {"silent_h": "x"}},
                       {"check": 5}, {"check": {"x": 1}}, {"foo": 1}, {"checks_enabled": "ja"}):
            self.refused("VALIDATION", "update", ident, **fields)

    def test_pruefungen_nicht_lesbar(self):
        self.known()
        with mock.patch.object(owndevices, "list_raw", side_effect=OSError("x")), contextlib.redirect_stdout(io.StringIO()):
            answer = clientdev.View().payload()
        self.assertTrue(answer["checks"]["error"])
        self.assertEqual(len(answer["devices"]), 1)

    def test_neu_markierung(self):
        self.run_for(3 * DAY, (IP1, MAC_A), step=H)
        self.ask(IP2, MAC_B)
        self.ask(V6)
        self.tick()
        new = {r["main"]: r["new"] for r in clientdev.View().rows()}
        self.assertEqual(new, {IP1: False, IP2: True, V6: False})
        clientinfo.set_meta(IP2, "Gast")
        self.assertFalse(self.row(f"ip:{IP2}")["new"])


class ShapeTest(World):
    """§4: gleiche Felder und Typen wie die Beispieldatei, gegen die die Oberfläche gebaut wird."""

    def kinds(self, values):
        return {type(v) if not isinstance(v, (int, float)) or isinstance(v, bool) else float for v in values}

    def same(self, example, real, path):
        """example, real: Listen gleichartiger Objekte."""
        keys = {k for e in example for k in e}
        for item in real:
            self.assertEqual(set(item) - keys, set(), path)
            self.assertEqual({k for k in keys if all(k in e for e in example)} - set(item), set(), path)
        for key in keys:
            want = self.kinds(e[key] for e in example if key in e)
            got = self.kinds(r[key] for r in real if key in r)
            self.assertLessEqual(got, want | {type(None)} if path.endswith(("entry", "chrony")) else want, f"{path}.{key}")

    def test_felder_und_typen(self):
        with mock.patch.object(owndevices, "target_reason", lambda ip, env=None: None):
            old = self.known(rule={"silent_h": 1})
            clients3.save_group({"name": "Werkstatt", "network": "192.0.2.0/25"})
            self.act("update", {"id": f"d:{old}"}, check={"address": IP1, "kind": "chrony"}, checks_enabled=True, server_ip="192.0.2.2")
            self.act("update", name="Schalter", check={"address": "192.0.2.90"})
            self.act("update", name="Doppelt", check={"address": IP4})
            for check in owndevices.list_raw()[:2]:
                poll = owndevices.poller()
                poll.results[check["id"]] = {**poll._blank(), "state": "ok", "last_attempt": self.t, "last_ok": self.t,
                                             "offset_s": 0.001, "follows": True}
        self.run_for(2 * H)
        self.ask(IP2, MAC_A, 2)
        self.ask(IP4, MAC_C, 2)
        self.ask(V6, MAC_A)
        self.chronyd = [{"address": IP2, "ntp_packets": 5, "ntp_last_rx": 3, "ntp_interval": 6}]
        view = clientdev.View(self.chronyd, alarm_ips=[IP4])
        answer, example = view.payload(), EXAMPLE["devices"]
        self.assertEqual(json.loads(json.dumps(answer, allow_nan=False)), json.loads(json.dumps(answer)))
        self.same([example], [answer], "devices")
        self.same([example["checks"]], [{**answer["checks"], "error": None}], "checks")
        self.same(example["groups"], answer["groups"], "groups")
        rows = answer["devices"]
        kinds = {(r["suggestion"] or {}).get("kind") for r in rows}
        self.assertEqual(kinds, {None, "move", "same_address"})
        self.assertEqual({r["id"].split(":")[0] for r in rows}, {"d", "ip", "own"})
        example_rows = example["devices"] + EXAMPLE["devices_off"]["devices"] + [d["device"] for d in EXAMPLE["details"].values()]
        self.same(example_rows, rows, "device")
        for part in ("entry", "chrony", "check", "suggestion"):
            self.same([r[part] for r in example_rows if r[part]], [r[part] for r in rows if r[part]], part)
        details = list(EXAMPLE["details"].values())
        real = [clientdev.detail({"id": r["id"], "check_range": "604800"}, {}, 0, self.chronyd) for r in rows]
        # mac gab es schon vor 1.20 (Hersteller, nur im selben Netz); die Beispieldatei enthält absichtlich keine.
        self.assertEqual({"mac", "vendor", "random", "vendor_list"}, set(next(r["mac"] for r in real if r["mac"])))
        self.same([{**d, "mac": None} for d in details], [{**r, "mac": None} for r in real], "detail")
        for r in real:
            self.assertEqual(r["address"], r["device"]["main"])
        self.same([a for d in details for a in d["address_list"]], [a for d in real for a in d["address_list"]], "address_list")
        self.same([d["check_detail"] for d in details if d["check_detail"]], [d["check_detail"] for d in real if d["check_detail"]],
                  "check_detail")
        self.ask(IP1, MAC_B, 3)
        self.tick()
        former = clientdev.detail({"ip": IP1}, {}, 0, [])["former"]
        self.same([d["former"] for d in details if d["former"]], [former], "former")


class LoadTest(World):
    """Punkt 13: Paketweg ohne Datenbank, Liste und Lernen mit voller Tabelle."""

    def test_paketweg_ohne_datenbank(self):
        self.known()
        with mock.patch.object(store, "query", side_effect=AssertionError("Datenbank im Paketweg")), \
                mock.patch.object(store, "connect", side_effect=AssertionError("Datenbank im Paketweg")), \
                mock.patch.object(store, "execute", side_effect=AssertionError("Datenbank im Paketweg")):
            self.ask(IP1, MAC_B, 3)
            self.ask(IP3, MAC_A, 3)

    def test_zweitausend_geraete(self):
        for i in range(clientmon.MAX_CLIENTS):
            self.ask(f"198.51.{i // 250}.{i % 250 + 1}", f"02:00:5e:00:{i // 250:02x}:{i % 250:02x}", 2, gap=0.1)
        clientdev.ensure()
        with store.transaction() as conn:
            for i in range(clientmon.MAX_CLIENTS // 2):
                clientdev._op_add(conn, f"198.51.{i // 250}.{i % 250 + 1}", f"{i:010x}", f"02:00:5e:00:{i // 250:02x}:{i % 250:02x}",
                                  "name", 0.0, None)
                conn.execute("INSERT INTO client_devices(id, name, created, updated) VALUES(?, ?, 1, 1)", (f"{i:010x}", f"G {i}"))
        clientdev.drop_cache()
        start = time.perf_counter()
        self.tick()
        rows = clientdev.View().rows()
        self.assertEqual(len(rows), clientmon.MAX_CLIENTS)
        self.assertLess(time.perf_counter() - start, 10.0)     # großzügig: Testrechner unter Last


if __name__ == "__main__":
    unittest.main()
