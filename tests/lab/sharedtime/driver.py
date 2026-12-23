"""Ablauf des Labors „Gemeinsame Zeit“ (run.sh): startet die Container, spielt die Ausfälle durch und prüft jeden Stand."""

import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "app"))
import clientinfo  # noqa: E402

HERE = Path(__file__).resolve().parent
LAB = "ntpgui-shared"
NET, NET2 = f"{LAB}-net", f"{LAB}-net2"
PREFIX = "10.0.77."
SOURCE = PREFIX + "5"
LOCAL_REFID = "7F7F0101"
USER, PASSWORD = "admin", "lab-nur-fuer-diesen-test-1"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
FAILED: list = []


def docker(*args, check=True, quiet=False):
    out = subprocess.run(["docker", *args], capture_output=True, text=True)
    if check and out.returncode:
        raise RuntimeError(f"docker {' '.join(args)}: {out.stderr.strip()}")
    return "" if quiet else out.stdout.strip()


def cleanup():
    for kind, remove in (("ps -aq", "rm -f"), ("network ls -q", "network rm"), ("volume ls -q", "volume rm")):
        ids = docker(*kind.split(), "--filter", f"name={LAB}-", check=False).split()
        if ids:
            docker(*remove.split(), *ids, check=False)


def verdict(ok, text):
    print(f"  {'✓' if ok else '✗'} {text}", flush=True)
    if not ok:
        FAILED.append(text)
    return ok


class Node:
    """Ein ntp-gui-Container. address: Dashboard und NTP von außen; refs: Adressen, unter denen andere ihn kennen."""

    sources = (SOURCE,)
    extra = "maxclockerror 50000"

    def __init__(self, name, address, run_args, place):
        self.name, self.address, self.run_args, self.place = name, address, run_args, place
        self.box = f"{LAB}-{name}"
        self.partners: list = []
        self.peers: dict = {}

    def start(self, image):
        docker("run", "-d", "--name", self.box, *self.run_args, "-v", f"{self.box}:/var/lib/chrony",
               "-e", "NTP_POOLS=", "-e", f"NTP_SERVERS={','.join(self.sources)}", "-e", "NTP_SERVER_OPTIONS=iburst minpoll 0 maxpoll 0",
               "-e", f"EXTRA_CHRONY_CONF={self.extra}", "-e", "READY_MAX_ERROR_MS=10000", "-e", "HISTORY_INTERVAL=2",
               "-e", f"WEB_USER={USER}", "-e", f"WEB_PASSWORD={PASSWORD}", image)
        self.wait_web()

    def wait_web(self):
        until = time.monotonic() + 60
        while time.monotonic() < until:
            try:
                self.api("GET", "/api/apikeys")
                return
            except (OSError, ValueError):
                time.sleep(0.5)
        raise RuntimeError(f"{self.name}: Dashboard antwortet nicht")

    def stop(self):
        docker("stop", "-t", "10", self.box)

    def back(self):
        docker("start", self.box)

    def api(self, method, path, body=None):
        """(Status, JSON). Wirft OSError, wenn niemand antwortet."""
        token = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        request = urllib.request.Request(f"http://{self.address}:8080{path}", method=method,
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Authorization": f"Basic {token}", "Content-Type": "application/json",
                                                  "X-NTP-GUI": "1"})
        try:
            with OPENER.open(request, timeout=30) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def chronyc(self, *args):
        return docker("exec", self.box, "chronyc", *args, check=False)

    def fast(self):
        """Partner im Sekundentakt fragen – nur zur Laufzeit, die erzeugte chrony.conf bleibt unverändert."""
        until = time.monotonic() + 20
        while time.monotonic() < until and "200 OK" not in self.chronyc("burst", "1/1", *self.sources[:1]):
            time.sleep(0.3)
        for partner in self.partners:
            self.chronyc("minpoll", partner, "0")
            self.chronyc("maxpoll", partner, "0")
            self.chronyc("burst", "1/2", partner)

    def chronyd(self):
        return docker("exec", self.box, "pgrep", "-o", "-x", "chronyd", check=False)

    def serving(self):
        """Was ein Gerät bekommt: Stratum der gelieferten Zeit oder None (keine Antwort bzw. „nicht synchron“)."""
        reply = clientinfo.ntp_query(self.address, 123, 1.0)
        if not reply or reply.get("leap") == 3 or not reply.get("stratum"):
            return None
        return reply["stratum"]

    def reference(self):
        """Adresse der gewählten Quelle, „local“ für die eigene Uhr, None ohne Referenz."""
        refid = self.chronyc("-c", "tracking").split(",")[0]
        if refid == LOCAL_REFID:
            return "local"
        if len(refid) != 8 or refid == "00000000":
            return None
        return ".".join(str(int(refid[n:n + 2], 16)) for n in range(0, 8, 2))

    def ready(self):
        try:
            return self.api("GET", "/readyz")[0]
        except OSError:
            return None

    def loops(self):
        try:
            events = self.api("GET", "/api/events?kinds=source")[1]["events"]
            return self.api("GET", "/api/loops")[1]["loops"] \
                + [e["title"] for e in events if (e.get("data") or {}).get("state") == "loop"]
        except OSError:
            return []

    def hints(self):
        return [h["title"] for h in self.api("GET", "/api/status")[1].get("insights", [])]

    def state(self):
        return (self.api("GET", "/api/status")[1].get("tracking") or {}).get("reference_state")


def snapshot(nodes):
    return {n.name: (n.serving(), n.reference(), n.ready()) for n in nodes}


def ordered(nodes, shot):
    """Kein Kreis: Wer einem eigenen Server folgt, folgt einem mit kleinerem Platz."""
    places = {n.address: n.place for n in nodes}
    return all(places.get(shot[n.name][1], 0) < n.place for n in nodes)


def expect(title, nodes, want, timeout=150, hold=20):
    """want: Name → (Strata oder None, /readyz). Muss eintreten und dann stehen bleiben; ein Kreis darf nie auftreten."""
    print(f"{title}", flush=True)
    start = time.monotonic()
    reached = None
    circle = False

    def matches(shot):
        return all((shot[name][0] in stratum if stratum else shot[name][0] is None) and shot[name][2] == ready
                   for name, (stratum, ready) in want.items())

    while True:
        shot = snapshot(nodes)
        circle = circle or not ordered(nodes, shot)
        now = time.monotonic()
        if matches(shot):
            reached = reached or now
            if now - reached >= hold:
                break
        else:
            if reached is not None:
                print(f"    wieder verlassen: {shot}", flush=True)
            reached = None
        if now - start > timeout + hold:
            break
        time.sleep(1)
    for node in nodes:
        stratum, reference, ready = shot[node.name]
        try:
            state = node.state()
        except OSError:
            state = None
        print(f"    {node.name} Platz {node.place}: Stratum {stratum or '–'}, Referenz {reference or '–'}, /readyz {ready}, "
              f"Zustand {state}", flush=True)
    verdict(reached is not None and now - reached >= hold,
            f"{title}: erwarteter Stand" + (f" nach {reached - start:.0f} s, {hold} s gehalten" if reached else ""))
    verdict(not circle, f"{title}: kein Kreis")
    loops = {n.name: n.loops() for n in nodes}
    verdict(not any(loops.values()), f"{title}: kein Schleifen-Alarm" + (f" – aber {loops}" if any(loops.values()) else ""))


def link(node, other):
    """other unter „Meine Server“ von node eintragen (Schlüssel mit Recht „summary“)."""
    status, key = other.api("POST", "/api/apikeys", {"name": f"lab-{node.name}", "scope": "summary"})
    assert status == 200, key
    status, answer = node.api("POST", "/api/peers", {"name": f"lab-{other.name}", "url": f"http://{other.address}:8080",
                                                     "key": key["token"]})
    assert status == 200, answer
    node.peers[other.name] = answer["peer"]["id"]


def refresh(node):
    for peer_id in node.peers.values():
        node.api("POST", "/api/peers", {"id": peer_id})


def set_place(node, place, partners):
    """Platz speichern; wartet, bis die Partner geantwortet haben (Abfrage höchstens alle 60 s)."""
    changes = {"shared_time_place": place, "shared_time_servers": [p.address for p in partners]}
    refresh(node)
    until = time.monotonic() + 100
    while True:
        status, answer = node.api("POST", "/api/settings", {"changes": changes})
        if status == 200 or time.monotonic() > until:
            break
        time.sleep(3)
    if not verdict(status == 200, f"{node.name}: Platz {place} gespeichert" + ("" if status == 200 else f" – {answer}")):
        raise RuntimeError("ohne Platz sind die weiteren Punkte sinnlos")
    node.place, node.partners = place, [p.address for p in partners]
    time.sleep(4)   # chronyd startet neu
    node.fast()


def start_source():
    docker("rm", "-f", f"{LAB}-source", check=False)
    docker("run", "-d", "--name", f"{LAB}-source", "--network", NET, "--ip", SOURCE, "--entrypoint", "sh", IMAGE, "-c",
           "mkdir -p /run/chrony; printf 'local stratum 1\\nallow\\n' > /tmp/c.conf; exec chronyd -d -x -f /tmp/c.conf")


def stop_source():
    docker("rm", "-f", f"{LAB}-source", check=False)


def lan_node(name, octet, place):
    return Node(name, PREFIX + octet, ["--network", NET, "--ip", PREFIX + octet], place)


def fresh(*nodes):
    """Netz und Container neu aufsetzen und auf die Zeitquelle warten."""
    cleanup()
    docker("network", "create", "--subnet", PREFIX + "0/24", NET)
    start_source()
    for node in nodes:
        node.start(IMAGE)


def restart(node, wait=True):
    node.back()
    if wait:
        node.wait_web()
        node.fast()


OK, NO = 200, 503


def points_1_to_6():
    a, b, c = nodes = [lan_node("A", "11", 1), lan_node("B", "12", 2), lan_node("C", "13", 3)]
    fresh(*nodes)
    for node, other in ((b, a), (c, a), (c, b), (a, b)):
        link(node, other)
    set_place(a, 1, [])
    set_place(b, 2, [a])
    set_place(c, 3, [a, b])
    for node in nodes:
        lines = [x for x in docker("exec", node.box, "cat", "/etc/chrony/chrony.conf").splitlines()
                 if x.startswith(("server ", "local "))]
        print(f"    {node.name}: {lines}", flush=True)
    expect("0 Alles läuft", nodes, dict.fromkeys("ABC", ((2,), OK)))
    stop_source()
    expect("1 Quelle weg", nodes, {"A": ((10,), NO), "B": ((11,), NO), "C": ((11, 12), NO)})
    a.stop()
    expect("2 Platz 1 weg", nodes, {"A": (None, None), "B": ((11,), NO), "C": ((12,), NO)})
    restart(a)
    for node in (b, c):
        node.fast()
    expect("3 Platz 1 zurück ohne Quelle", nodes, {"A": (None, NO), "B": ((11,), NO), "C": ((12,), NO)}, hold=60)
    for node in nodes:
        node.stop()
    for node in nodes:
        restart(node)
    expect("4 Alle neu ohne Quelle", nodes, dict.fromkeys("ABC", (None, NO)), hold=60)
    start_source()
    expect("5 Quelle zurück", nodes, dict.fromkeys("ABC", ((2,), OK)))
    print("6 Doppelter Platz", flush=True)
    set_place(c, 2, [a])
    title = "Reihenfolge der Server prüfen"
    refresh(c)
    until = time.monotonic() + 90
    while time.monotonic() < until and title not in c.hints():
        time.sleep(3)
    verdict(title in c.hints(), f"6 Doppelter Platz: Hinweis „{title}“ auf C")
    stop_source()
    expect("6 Doppelter Platz, Quelle weg", nodes, {"A": ((10,), NO), "B": ((11,), NO), "C": ((11,), NO)})
    start_source()
    expect("6 Doppelter Platz, Quelle zurück", nodes, dict.fromkeys("ABC", ((2,), OK)), hold=5)
    set_place(c, 3, [a, b])
    verdict(title not in c.hints(), "6 Doppelter Platz: Hinweis verschwindet nach der Korrektur")


def point_7():
    """Zwei Container im Bridge-Netz, erreichbar nur über Adressen des Rechners (Ports veröffentlicht)."""
    hosts = (PREFIX + "1", "10.0.78.1")
    p, q = nodes = [Node(name, host, ["--network", NET, "-p", f"{host}:123:123/udp", "-p", f"{host}:8080:8080"], place)
                    for name, host, place in zip("PQ", hosts, (1, 2))]
    cleanup()
    docker("network", "create", "--subnet", PREFIX + "0/24", NET)
    docker("network", "create", "--subnet", "10.0.78.0/24", NET2)
    start_source()
    for node in nodes:
        node.start(IMAGE)
    link(q, p)
    link(p, q)
    set_place(p, 1, [])
    set_place(q, 2, [p])
    expect("7 Bridge: alles läuft", nodes, dict.fromkeys("PQ", ((2,), OK)))
    stop_source()
    expect("7 Bridge: Quelle weg", nodes, {"P": ((10,), NO), "Q": ((11,), NO)}, hold=90)
    p.stop()
    expect("7 Bridge: Platz 1 weg", nodes, {"P": (None, None), "Q": ((11,), NO)})
    restart(p)
    q.fast()
    expect("7 Bridge: Platz 1 zurück ohne Quelle", nodes, {"P": (None, NO), "Q": ((11,), NO)}, hold=60)
    start_source()
    expect("7 Bridge: Quelle zurück", nodes, dict.fromkeys("PQ", ((2,), OK)))


def point_8():
    """Neustart im synchronen Zustand, Quelle verschwindet gleichzeitig: Die gesicherten Messwerte sind dann noch gut."""
    a = lan_node("A", "11", 1)
    fresh(a)
    set_place(a, 1, [])
    expect("8 Vorher", [a], {"A": ((2,), OK)}, hold=30)
    for how in ("Container", "Zeitdienste"):
        dumps = "?"
        stop_source()
        if how == "Container":
            a.stop()
            dumps = docker("run", "--rm", "--volumes-from", a.box, "--entrypoint", "sh", IMAGE, "-c",
                           "ls /var/lib/chrony/*.dat 2>/dev/null | wc -l")
            a.back()
        else:
            old = a.chronyd()
            a.api("POST", "/api/reload", {})
            until = time.monotonic() + 30
            while time.monotonic() < until and a.chronyd() in ("", old):   # der alte antwortet bis zuletzt richtig
                time.sleep(0.1)
            assert a.chronyd() not in ("", old), "chronyd nicht neu gestartet"
        served, seen = [], 0
        until = time.monotonic() + 75
        while time.monotonic() < until:
            stratum = a.serving()
            seen += 1
            if stratum is not None:
                served.append((round(75 - (until - time.monotonic())), stratum))
            time.sleep(0.5)
        a.wait_web()
        args = docker("exec", a.box, "sh", "-c", "tr '\\0' ' ' < /proc/$(pgrep -o chronyd)/cmdline", check=False)
        print(f"    {how} neu: {args.strip()} · gesicherte Messwerte: {dumps} Datei(en) · {seen} Abfragen", flush=True)
        verdict(not served, f"8 {how} neu ohne Quelle: stumm geblieben" + (f" – aber Zeit geliefert {served[:5]}" if served else ""))
        verdict(a.ready() == NO, f"8 {how} neu ohne Quelle: /readyz 503")
        start_source()
        expect(f"8 {how}: Quelle zurück", [a], {"A": ((2,), OK)}, hold=30)


def point_9():
    """Gute eigene Quellen (± 18 ms) neben Platz 1 im LAN: frei laufend verliert er, mit GPS gewinnt er.

    Die Quellen von B gehen 8 ms anders als Platz 1. So zeigt die Uhr von B, wem sie wirklich folgt – auch dann, wenn
    chrony die Zeit von Platz 1 nur einmitteln würde."""
    offset_ms, own = 8.0, [PREFIX + str(n) for n in (21, 22, 23)]
    sock = "/var/run/chrony/lab.sock"
    a, b = nodes = [lan_node("A", "11", 1), lan_node("B", "12", 2)]
    mount = ["-v", f"{HERE}/quellen.py:/quellen.py:ro"]
    a.run_args, a.sources = a.run_args + mount, ()
    # Weniger gerafft als sonst: Der angegebene Fehler wächst damit auch zwischen zwei Messungen und verdeckte das GPS.
    a.extra = f"maxclockerror 5000\\nrefclock SOCK {sock} refid GPS poll 0"
    b.sources, b.extra = own, os.environ.get("LAB_B_EXTRA", "")
    cleanup()
    docker("network", "create", "--subnet", PREFIX + "0/24", NET)
    for n, (addr, shift) in enumerate(zip(own, (0.0, 0.5, -0.5))):
        docker("run", "-d", "--name", f"{LAB}-own{n}", "--network", NET, "--ip", addr, *mount, "--entrypoint", "python3",
               IMAGE, "/quellen.py", "ntp", "2", "36", str(offset_ms + shift))
    for node in nodes:
        node.start(IMAGE)

    def gps(on):
        if on:
            docker("exec", "-d", a.box, "python3", "/quellen.py", "gps", sock)
        else:
            docker("exec", a.box, "pkill", "-f", "quellen.py")

    def follows(title, addresses, clock_ms):
        rows = [r.split(",") for r in b.chronyc("-n", "-c", "sources").splitlines()]
        for r in rows:
            print(f"    B sieht {r[2]}: Zustand {r[1]}, Stratum {r[3]}, ± {float(r[9]) * 1000:.1f} ms", flush=True)
        reference = b.reference()
        verdict(reference in addresses, f"{title}: B folgt {reference}")
        used = [r[2] for r in rows if r[1] in "*+"]
        verdict(set(used) <= set(addresses), f"{title}: B nutzt nur {', '.join(used)}")
        shown = abs(float(b.chronyc("-c", "tracking").split(",")[4])) * 1000
        verdict(abs(shown - clock_ms) < 2, f"{title}: Uhr von B {shown:.1f} ms neben Platz 1, erwartet {clock_ms:.0f} ms")

    gps(True)
    link(b, a)
    link(a, b)
    set_place(a, 1, [])
    set_place(b, 2, [a])
    lines = docker("exec", b.box, "cat", "/etc/chrony/chrony.conf").splitlines()
    print(f"    B: {[x for x in lines if x.startswith(('server ', 'local ', 'stratumweight ', 'combinelimit '))]}", flush=True)
    with_gps, alone = {"A": ((1,), OK), "B": ((2,), OK)}, {"A": ((10,), NO), "B": ((3,), OK)}
    expect("9 Platz 1 mit GPS", nodes, with_gps)
    follows("9 Platz 1 mit GPS", [a.address], 0)
    gps(False)
    expect("9 Platz 1 frei laufend", nodes, alone, timeout=360, hold=90)
    follows("9 Platz 1 frei laufend", own, offset_ms)
    verdict(b.state() == "own", "9 Platz 1 frei laufend: Zustand von B ist own")
    gps(True)
    expect("9 GPS zurück", nodes, with_gps)
    follows("9 GPS zurück", [a.address], 0)


if __name__ == "__main__":
    IMAGE = sys.argv[1] if len(sys.argv) > 1 else "ntp-gui:lab"
    wanted = sys.argv[2:] or ["1", "7", "8", "9"]
    try:
        if set(wanted) & set("123456"):
            points_1_to_6()
        if "7" in wanted:
            point_7()
        if "8" in wanted:
            point_8()
        if "9" in wanted:
            point_9()
    finally:
        cleanup()
    print(f"\n{len(FAILED)} Fehler" + "".join(f"\n  ✗ {text}" for text in FAILED))
    sys.exit(1 if FAILED else 0)
