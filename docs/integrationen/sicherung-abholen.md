# Sicherung abholen lassen: NAS, restic, rclone, systemd-Timer

Eine Sicherung, die nur auf dem Zeitserver liegt, hilft nicht, wenn die SD-Karte stirbt. Lass sie darum von deinem
NAS oder Sicherungsserver abholen. ntp-gui schickt selbst nichts hinaus, es antwortet nur.

## Schlüssel anlegen

Lege unter **System → Einstellungen → Dashboard & Zugang → API-Schlüssel** einen Schlüssel mit dem Recht
**nur Sicherung abholen** (`backup`) an. Nimm je Ziel einen eigenen, dann kannst du ihn einzeln widerrufen.

| Anfrage | Ergebnis |
|---|---|
| `GET /api/v1/backup` | neue Sicherung als `.tar.gz` |
| `GET /api/v1/backup?name=<name>` | gespeicherte Sicherung aus der Liste |
| `GET /api/v1/backup/list` | Liste der gespeicherten Sicherungen |
| alles andere, auch Zurückspielen | `403` |

- **Höchstens eine Abholung je Minute und Schlüssel.** Sonst kommt `429` mit `Retry-After`. Die Liste zählt nicht.
- **Jede Abholung steht im Ereignisprotokoll:** „Sicherung per API-Schlüssel abgeholt (Kennung abcd1234)“. Die
  Kennung findest du in der Schlüsselliste. Eine Benachrichtigung gibt es nicht.
- Ein Schlüssel mit dem Recht `admin` geht auch, kann aber viel mehr. Nimm lieber `backup`.

## Was steht in der Sicherung?

**Keine Geheimnisse:** Passwort, API-Schlüssel, Zugangsdaten der Kanäle, Schlüssel deiner anderen Server und
NTS-Schlüssel fehlen, ebenso die GPS-Position. Was fehlt, steht in `manifest.json` unter `excluded` (im Code:
`SECRET_SETTINGS` in `app/backup.py`). Beim Zurückspielen nennt die Vorschau, was du neu eingibst.

**Trotzdem ist die Sicherung vertraulich.** Sie enthält Einstellungen, Verlauf, Ereignisse und deine Clients: ihre
IP-Adressen, Namen und Notizen. Darum:

- Hol sie nur über [HTTPS](https.md) oder im eigenen Netz ab. Über HTTP ist alles mitlesbar.
- Leg den Schlüssel beim Ziel in eine Datei (`chmod 600`), nicht in die Kommandozeile.
- Schütz auch das Ziel, z. B. mit einem verschlüsselten restic-Repository.

## Grundrezept: curl mit Schlüssel aus einer Datei

Die Rezepte nutzen ein eigenes Konto `sicherung`. Lege es einmal auf dem Ziel an. Die dritte Zeile fragt nach dem
Schlüssel. Füg ihn ein (er wird nicht angezeigt) und drück Enter.

```bash
sudo useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin sicherung   # falls es noch fehlt
sudo install -d -m 700 -o sicherung -g sicherung /etc/ntp-gui /srv/sicherung/ntp-gui
sudo sh -c 'umask 077; printf "Schlüssel: " >&2; stty -echo; IFS= read -r k; stty echo; echo >&2; printf "Authorization: Bearer %s\n" "$k" > /etc/ntp-gui/backup.header'
sudo chown sicherung:sicherung /etc/ntp-gui/backup.header
```

Das Konto braucht Zugriff auf den **Ordner** `/etc/ntp-gui`, nicht nur auf die Datei. Sonst meldet curl „error
encountered when reading a file“. Mit einem Editor geht es auch: `sudoedit /etc/ntp-gui/backup.header`, dort die
Zeile `Authorization: Bearer <schlüssel>`. Setz danach `chmod 600` und das Konto als Eigentümer.

Abholen:

```bash
curl -fsS --max-time 300 -H @/etc/ntp-gui/backup.header \
     -o /srv/sicherung/ntp-gui/ntp-gui-$(date +%Y%m%d-%H%M).tar.gz \
     https://zeitserver.lan/api/v1/backup
```

`-f` meldet einen Fehler, statt eine Datei mit Fehlertext zu schreiben. `-H @datei` braucht curl ab 7.55.

Du kannst auch die letzte **nächtliche Sicherung** abholen. Schalte sie vorher unter **System → Einstellungen →
Sichern** ein:

```bash
set -eu
name=$(curl -fsS -H @/etc/ntp-gui/backup.header https://zeitserver.lan/api/v1/backup/list \
       | python3 -c 'import json,sys; print(next((b["name"] for b in json.load(sys.stdin)["backups"] if b.get("download") and b.get("kind") == "nightly"), ""))')
[ -n "$name" ] || { echo "keine nächtliche Sicherung – im Dashboard „Nächtliche Sicherung“ einschalten" >&2; exit 1; }
curl -fsS -H @/etc/ntp-gui/backup.header -o "/srv/sicherung/ntp-gui/$name" \
     "https://zeitserver.lan/api/v1/backup?name=$name"
```

## Prüfsumme: ist das Archiv vollständig?

Dieses kleine Programm prüft jede Datei im Archiv, ohne etwas zu entpacken. Leg es als
`/usr/local/bin/ntp-gui-sicherung-pruefen` ab und mach es ausführbar. Rückgabewert 0 heißt: alles in Ordnung.

```python
#!/usr/bin/env python3
"""Prüft eine ntp-gui-Sicherung: Format und SHA-256 jedes Teils aus manifest.json."""
import hashlib
import json
import sys
import tarfile

def pruefen(pfad):
    with tarfile.open(pfad, "r:gz") as archiv:
        manifest = json.load(archiv.extractfile("manifest.json"))
        if manifest.get("format") != "ntp-gui-sicherung":
            return "kein ntp-gui-Archiv"
        for teil in manifest["parts"]:
            info = archiv.getmember(teil["name"])
            if not info.isfile() or info.size != teil["size"]:
                return f"{teil['name']}: Größe passt nicht"
            summe = hashlib.sha256()
            datei = archiv.extractfile(info)
            for stueck in iter(lambda: datei.read(1 << 20), b""):
                summe.update(stueck)
            if summe.hexdigest() != teil["sha256"]:
                return f"{teil['name']}: Prüfsumme passt nicht"
    return None

fehler = pruefen(sys.argv[1])
print(f"FEHLER: {fehler}" if fehler else "ok")
sys.exit(1 if fehler else 0)
```

Willst du später Schäden auf dem Datenträger finden, speichere eigene Prüfsummen:
`sha256sum ntp-gui-*.tar.gz > SHA256SUMS`. Prüfen: `sha256sum -c --ignore-missing SHA256SUMS`. `--ignore-missing`
überspringt gelöschte Archive.

## systemd-Timer

`/etc/systemd/system/ntp-gui-sicherung.service`:

```ini
[Unit]
Description=ntp-gui-Sicherung abholen
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=sicherung
ExecStart=/usr/local/bin/ntp-gui-sicherung-abholen
```

`/etc/systemd/system/ntp-gui-sicherung.timer`:

```ini
[Unit]
Description=ntp-gui-Sicherung täglich abholen

[Timer]
OnCalendar=*-*-* 04:17
RandomizedDelaySec=15m
Persistent=true

[Install]
WantedBy=timers.target
```

`/usr/local/bin/ntp-gui-sicherung-abholen` holt ab, prüft und behält 30 Tage (Rotation):

```bash
#!/bin/sh
set -eu
ZIEL=/srv/sicherung/ntp-gui
DATEI="$ZIEL/ntp-gui-$(date +%Y%m%d-%H%M).tar.gz"
curl -fsS --max-time 300 -H @/etc/ntp-gui/backup.header -o "$DATEI.part" https://zeitserver.lan/api/v1/backup
/usr/local/bin/ntp-gui-sicherung-pruefen "$DATEI.part"
mv "$DATEI.part" "$DATEI"
( cd "$ZIEL" && sha256sum "$(basename "$DATEI")" >> SHA256SUMS )
# Rotation: Archive älter als 30 Tage löschen, die neuesten 7 aber immer behalten
ls -1t "$ZIEL"/ntp-gui-*.tar.gz | tail -n +8 | while read -r alt; do
  find "$alt" -mtime +30 -delete
done
# Zeilen gelöschter Archive aus SHA256SUMS streichen (die übrigen Prüfsummen bleiben unverändert)
( cd "$ZIEL" && while read -r summe datei; do [ ! -e "$datei" ] || printf '%s  %s\n' "$summe" "$datei"; done \
    < SHA256SUMS > SHA256SUMS.neu && mv SHA256SUMS.neu SHA256SUMS )
```

Einschalten: `sudo systemctl daemon-reload && sudo systemctl enable --now ntp-gui-sicherung.timer`. Konto und Ordner
legt das [Grundrezept](#grundrezept-curl-mit-schlüssel-aus-einer-datei) an. Einmal am Tag reicht fast immer.

## restic (Sicherung direkt ins Repository)

restic liest die Sicherung direkt ein, ohne Zwischendatei. Mit `--stdin-from-command` (ab restic 0.17) entsteht bei
einem Fehler von curl **kein** Schnappschuss.

```bash
export RESTIC_REPOSITORY=/srv/restic/ntp-gui
export RESTIC_PASSWORD_FILE=/etc/restic/ntp-gui.pass
restic backup --tag ntp-gui --stdin-filename ntp-gui.tar.gz --stdin-from-command -- \
  curl -fsS --max-time 300 -H @/etc/ntp-gui/backup.header https://zeitserver.lan/api/v1/backup
restic forget --tag ntp-gui --keep-daily 14 --keep-weekly 8 --keep-monthly 12 --prune
```

Ältere Versionen: `curl … | restic backup --stdin --stdin-filename ntp-gui.tar.gz`, in bash mit
`set -o pipefail`. Prüfen:
`restic dump latest ntp-gui.tar.gz > /tmp/n.tar.gz && ntp-gui-sicherung-pruefen /tmp/n.tar.gz`.

## rclone (in einen eigenen Speicher)

Erst abholen und prüfen, dann kopieren. So landet nie ein abgebrochenes Archiv im Ziel.

```bash
#!/bin/sh
set -eu
ZIEL=nas:sicherung/ntp-gui
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
curl -fsS --max-time 300 -H @/etc/ntp-gui/backup.header -o "$TMP/ntp-gui.tar.gz" https://zeitserver.lan/api/v1/backup
ntp-gui-sicherung-pruefen "$TMP/ntp-gui.tar.gz"
rclone copyto "$TMP/ntp-gui.tar.gz" "$ZIEL/ntp-gui-$(date +%Y%m%d-%H%M).tar.gz"
# Rotation: Archive älter als 30 Tage löschen, die neuesten 7 aber immer behalten
rclone lsf --files-only --include 'ntp-gui-*.tar.gz' "$ZIEL" | sort -r | head -n 7 > "$TMP/behalten"
rclone lsf --files-only --include 'ntp-gui-*.tar.gz' --min-age 30d "$ZIEL" > "$TMP/alt"
grep -vxF -f "$TMP/behalten" "$TMP/alt" | while read -r alt; do
  rclone deletefile "$ZIEL/$alt"
done
```

`nas:` ist dein rclone-Ziel, z. B. SFTP, WebDAV, SMB oder S3. Bei einem fremden Anbieter schalte ein `crypt`-Ziel
davor, denn die Sicherung ist vertraulich.

## Synology (Aufgabenplaner und Hyper Backup)

Hyper Backup kann nichts über HTTP abholen. So geht es trotzdem:

1. Lege unter **Systemsteuerung → Aufgabenplaner → Erstellen → Geplante Aufgabe → Benutzerdefiniertes Skript** eine
   tägliche Aufgabe an, mit eigenem Benutzer statt `root`. Nimm das Abholskript von oben und als Ziel z. B.
   `/volume1/sicherung/ntp-gui`. Nur dieser Benutzer darf die Datei mit dem Schlüssel lesen.
2. Fehlt `python3`, prüf wenigstens mit
   `gzip -t "$DATEI.part" && tar -tzf "$DATEI.part" manifest.json`.
3. Wähle bei „Ausführungsdetails per E-Mail senden“ nur „wenn das Skript abnormal beendet wird“. Dann meldet die
   Synology Fehler selbst.
4. **Hyper Backup** sichert den Ordner dann wie jeden anderen.

## Rotation beim Ziel

ntp-gui behält nur die letzten 7 nächtlichen Sicherungen. Ältere bewahrt dein Ziel auf. Behalte dort immer einige
der neuesten Archive, egal wie alt sie sind. Sonst löscht die Rotation bei einer längeren Störung irgendwann alles.

## Fehler und was sie bedeuten

| Antwort | Bedeutung |
|---|---|
| `401` | Schlüssel fehlt, ist falsch oder widerrufen. |
| `403` mit `FORBIDDEN_SCOPE` | Der Schlüssel hat ein anderes Recht, oder der Pfad ist falsch. |
| `429` mit `Retry-After` | Du hast in der letzten Minute schon abgeholt, oder es läuft gerade eine andere Sicherung (`Retry-After: 15`). Warte die genannte Zeit in Sekunden ab. |
| `404` | Diese gespeicherte Sicherung gibt es nicht mehr. Frag die Liste neu ab. |
