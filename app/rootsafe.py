"""Dateizugriffe des Supervisors (root) in Verzeichnissen, die dem Benutzer ntpgui gehören (1.9).

Das Dashboard läuft als ntpgui und kann in seinem Datenverzeichnis und in REQUEST_DIR beliebige
Namen anlegen, umbenennen und ersetzen. Prüft root dort erst einen Pfad und öffnet ihn danach,
kann sich zwischen beiden Schritten das Objekt ändern. Darum arbeitet dieses Modul nur über
Dateideskriptoren: erst öffnen (ohne Links zu folgen, ohne zu blockieren), dann am geöffneten
Objekt prüfen und handeln.

  hold <datei>              gibt die ersten 16 Zeichen einer gewöhnlichen Datei aus (reload.hold);
                            Links, Pipes und andere Dateiarten ergeben eine leere Ausgabe.
  list <datei>              gibt höchstens LIST_MAX Bytes einer gewöhnlichen Datei aus (noselect.list);
                            sonst eine leere Ausgabe wie bei hold.
  chown <verzeichnis> <benutzer> [name …]
                            übergibt Verzeichnisse und Dateien mit genau einem Namen an den
                            Benutzer; die angegebenen Namen direkt im Verzeichnis bleiben samt
                            Inhalt unberührt. Dateien mit weiteren Namen (Hardlinks) bleiben unverändert,
                            sie könnten auf Dateien außerhalb des Verzeichnisses zeigen, und
                            werden ausgegeben. Links, Pipes und Sockets bleiben ebenfalls, wie sie sind.
  own <verzeichnis> <benutzer> <rechte>
                            übergibt nur das Verzeichnis selbst und setzt seine Rechte (oktal).

Ein Verzeichnis, das direkt eine Datei ca.pem von root mit privatem Schlüssel enthält, ist die eigene Zertifizierungsstelle
(ntsca.py). Sie bleibt bei chown und own samt Inhalt unverändert, egal wie das Verzeichnis gerade heißt:
Der Benutzer _chrony darf es umbenennen, aber nie an den Schlüssel kommen. own meldet das mit Exit-Code 3.

Nur Standardbibliothek; sonst Exit-Code 0, auch wenn einzelne Einträge übersprungen wurden.
"""

from __future__ import annotations

import os
import stat
import sys

HOLD_MAX = 16
CA_FILE = "ca.pem"
CA_MAX = 64 * 1024   # wie ntsca.FILE_MAX
ROOT_UID = 0
LIST_MAX = 4096


def read_hold(path: str, limit: int = HOLD_MAX) -> str:
    """Inhalt (höchstens limit Zeichen) einer gewöhnlichen Datei, sonst ""."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError:
        return ""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        return os.read(fd, limit).decode("ascii", "replace")
    except OSError:
        return ""
    finally:
        os.close(fd)


def protected(dir_fd: int) -> bool:
    """Enthält das geöffnete Verzeichnis die Zertifizierungsstelle (ca.pem von root mit privatem Schlüssel)?
    Ein bloßes Zertifikat gleichen Namens zählt nicht: So darf die CA-Datei für MQTT oder E-Mail heißen."""
    try:
        st = os.stat(CA_FILE, dir_fd=dir_fd, follow_symlinks=False)
        if st.st_uid != ROOT_UID or not stat.S_ISREG(st.st_mode):
            return False
        fd = os.open(CA_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC, dir_fd=dir_fd)
        try:
            return b"PRIVATE KEY" in os.read(fd, CA_MAX)
        finally:
            os.close(fd)
    except FileNotFoundError:
        return False
    except OSError:
        return True   # nicht feststellbar: lieber nichts anfassen


def own_dir(path: str, uid: int, gid: int, mode: int) -> int:
    """Nur das Verzeichnis selbst übergeben. 0 = erledigt, 1 = nicht möglich, 3 = geschützt."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return 1
    try:
        if protected(fd):
            return 3
        os.fchown(fd, uid, gid)
        os.fchmod(fd, mode)
        return 0
    except OSError:
        return 1
    finally:
        os.close(fd)


def _chown_entry(dir_fd: int, name: str, uid: int, gid: int, chown=os.chown) -> str:
    """Einen Eintrag übergeben -> "ok", "skip-links", "skip-type", "protected" oder "gone"."""
    try:
        fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError:
        return "gone"
    try:
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode) and protected(fd):
            return "protected"
        if st.st_uid == uid and st.st_gid == gid:
            return "ok"
        if stat.S_ISREG(st.st_mode):
            if st.st_nlink != 1:
                return "skip-links"
        elif not stat.S_ISDIR(st.st_mode):
            return "skip-type"   # Links, Pipes, Sockets: weder nötig noch sicher
        # Über den Deskriptor: trifft genau das geprüfte Objekt, auch wenn der Name inzwischen
        # auf etwas anderes zeigt.
        chown(f"/proc/self/fd/{fd}", uid, gid)
        return "ok"
    except OSError:
        return "gone"
    finally:
        os.close(fd)


def chown_tree(top: str, uid: int, gid: int, chown=os.chown, exclude=()) -> list[str]:
    """Verzeichnisbaum übergeben (fwalk: folgt keinen Links). Gibt die übersprungenen Pfade zurück.
    exclude: Namen direkt unter top, die samt Inhalt unverändert bleiben."""
    skipped: list[str] = []
    exclude = frozenset(exclude)
    try:
        top_fd = os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return skipped
    try:
        parent, base = os.path.split(os.path.abspath(top))
        parent_fd = os.open(parent or "/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            result = _chown_entry(parent_fd, base, uid, gid, chown)
            if result == "protected":
                return skipped
            if result == "skip-links":
                skipped.append(top)
        finally:
            os.close(parent_fd)
    finally:
        os.close(top_fd)
    for dirpath, dirnames, filenames, dir_fd in os.fwalk(top, follow_symlinks=False):
        if protected(dir_fd):   # noch einmal: Der Name kann inzwischen auf ein anderes Verzeichnis zeigen
            dirnames[:] = []
            continue
        if exclude and dirpath == top:
            dirnames[:] = [name for name in dirnames if name not in exclude]
            filenames = [name for name in filenames if name not in exclude]
        for name in list(dirnames) + filenames:
            result = _chown_entry(dir_fd, name, uid, gid, chown)
            if result == "protected":
                dirnames.remove(name)
            if result == "skip-links":
                skipped.append(os.path.join(dirpath, name))
    return skipped


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "hold":
        sys.stdout.write(read_hold(argv[1]))
        return 0
    if len(argv) == 2 and argv[0] == "list":
        sys.stdout.write(read_hold(argv[1], LIST_MAX))
        return 0
    if len(argv) >= 3 and argv[0] == "chown":
        import pwd
        entry = pwd.getpwnam(argv[2])
        for path in chown_tree(argv[1], entry.pw_uid, entry.pw_gid, exclude=argv[3:]):
            print(path)
        return 0
    if len(argv) == 4 and argv[0] == "own":
        import pwd
        entry = pwd.getpwnam(argv[2])
        return own_dir(argv[1], entry.pw_uid, entry.pw_gid, int(argv[3], 8))
    print("Aufruf: rootsafe.py hold <datei> | list <datei> | chown <verzeichnis> <benutzer> [name …] | "
          "own <verzeichnis> <benutzer> <rechte>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
