# Sicherung abholen lassen: NAS, restic, rclone, systemd-Timer

ntp-gui legt auf Wunsch jede Nacht eine Sicherung im eigenen Datenverzeichnis ab (**System → Einstellungen → Sichern →
Nächtliche Sicherung**). Liegt sie nur dort, hilft sie nicht, wenn die SD-Karte stirbt. Darum holt dein
eigenes Sicherungsziel – NAS, Sicherungsserver, restic, rclone – die Sicherung regelmäßig ab. ntp-gui schickt
dabei nichts von sich aus hinaus: Das Ziel fragt, ntp-gui antwortet. Auf ntp-gui wird nichts installiert.

## Schlüssel anlegen

Unter **System → Einstellungen → Dashboard & Zugang → API-Schlüssel und Instanz** einen Schlüssel mit Recht
**nur Sicherung abholen** (`backup`) anlegen – je Ziel einer, dann lässt sich jedes einzeln widerrufen.

| Anfrage | mit `backup`-Schlüssel |
|---|---|
| `GET /api/v1/backup` – neue Sicherung als `.tar.gz` | erlaubt |
| `GET /api/v1/backup?name=<name>` – gespeicherte Sicherung aus der Liste | erlaubt |
| `GET /api/v1/backup/list` – gespeicherte Sicherungen im Datenverzeichnis | erlaubt |
| Zurückspielen (`POST /api/v1/restore/…`), Einstellungen, Status, Metriken, Diagnosepaket, alle anderen Seiten | `403` |
| Passwort und Schlüssel verwalten | `403` (geht nur mit Benutzer und Passwort) |

Weitere Regeln:

- **Höchstens eine Abholung je Minute und Schlüssel.** Jede neue Sicherung kostet Rechenzeit und
  Schreibzugriffe; ein zweiter Abruf innerhalb von 60 s bekommt `429` mit `Retry-After`. Die Liste ist davon
  ausgenommen.
- **Jede Abholung steht im Ereignisprotokoll** (Art „Sicherung“, Stufe Info): „Sicherung per API-Schlüssel
  abgeholt (Kennung abcd1234)“. Dort steht nur die öffentliche Kennung des Schlüssels – nie das Geheimnis und auch
  nicht der frei gewählte Name. Die Kennung findest du in der Schlüsselliste wieder. Benachrichtigungen löst
  eine Abholung nicht aus.
- Ein Schlüssel mit Recht `admin` darf die Sicherung ebenfalls abholen (gleiche Drossel, gleicher Eintrag) –
  für ein Sicherungsziel ist `backup` aber die richtige Wahl: Gerät er in falsche Hände, lässt sich damit nichts
  verstellen. Die Drossel gilt je Schlüssel für neue und gespeicherte Sicherungen (`?name=`) gleichermaßen: Wer
  mehrere gespeicherte Sicherungen nacheinander spiegelt, wartet zwischen zwei Abrufen jeweils `Retry-After` ab.

## Enthält die Sicherung Geheimnisse?

**Nein.** Die Sicherung lässt alles weg, was ntp-gui als Geheimnis führt: Passwort-Hash, API-Schlüssel,
Kanal-Tokens und das Passwort eines E-Mail-Kanals, ntfy-Themen, Webhook-Pfade, DNS-over-HTTPS-Adressen mit
Konto-Kennung, die Schlüssel eigener Instanzen im Verbund, NTS-Schlüssel und -Zertifikate. Auch die gelernte
GPS-Position und Satellitenwinkel fehlen. Welche Einstellungen das sind, legt `SECRET_SETTINGS` in
`app/backup.py` fest; `manifest.json` im Archiv zählt unter `excluded` auf, was fehlt. Nach dem Zurückspielen
nennt die Vorschau, was neu einzugeben ist.

**Trotzdem ist die Sicherung vertraulich.** Sie enthält deine Einstellungen (Netze, Quellen, Kanäle ohne
Tokens), den Verlauf, das Ereignisprotokoll und die Clients: ihre IP-Adressen mit den Messreihen, die Namen, die
du ihnen gegeben hast, und deine Notizen dazu. Darum:

- den Schlüssel **nur über HTTPS** (Reverse-Proxy, siehe [https.md](https.md)) **oder im eigenen Netz**
  verwenden – über reines HTTP gehen Schlüssel und Sicherung im Klartext durchs Netz;
- den Schlüssel beim Ziel **in einer Datei** ablegen (`chmod 600`), nicht in die Kommandozeile schreiben –
  sonst steht er in der Prozessliste und im Verlauf der Shell;
- das Ziel selbst schützen (verschlüsseltes restic-Repository, Freigabe nur für das Sicherungskonto).

## Grundrezept: curl mit Schlüssel aus einer Datei

Die Rezepte holen mit einem eigenen Konto `sicherung` ab (nicht `root`). Einmal auf dem Ziel das Konto, den
Zielordner und die Kopfzeile anlegen. Die dritte Zeile fragt nach dem Schlüssel: den Schlüssel aus dem Dashboard
einfügen (er wird nicht angezeigt) und Enter drücken.

```bash
sudo useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin sicherung   # falls es noch fehlt
sudo install -d -m 700 -o sicherung -g sicherung /etc/ntp-gui /srv/sicherung/ntp-gui
sudo sh -c 'umask 077; printf "Schlüssel: " >&2; stty -echo; IFS= read -r k; stty echo; echo >&2; printf "Authorization: Bearer %s\n" "$k" > /etc/ntp-gui/backup.header'
sudo chown sicherung:sicherung /etc/ntp-gui/backup.header
```

Das Konto `sicherung` muss **den Ordner** `/etc/ntp-gui` betreten und die Datei darin lesen dürfen – gehört der
Ordner `root` mit Modus 700, scheitert curl trotz lesbarer Datei („error encountered when reading a file“). Der
Zielordner `/srv/sicherung/ntp-gui` muss für das Konto beschreibbar sein. Wer ein anderes Konto nimmt, setzt
dessen Namen in beiden `install`/`chown`-Zeilen ein.

Der Schlüssel kommt über die Eingabe, nicht über die Kommandozeile: Er steht weder im Shell-Verlauf
(`~/.bash_history`) noch in der Prozessliste (`read` und `printf` sind in der Shell eingebaut). Wer lieber einen
Editor nimmt: `sudoedit /etc/ntp-gui/backup.header` mit der einen Zeile `Authorization: Bearer <schlüssel>`,
danach `sudo chmod 600` und `sudo chown sicherung:sicherung` auf die Datei. Abholen:

```bash
curl -fsS --max-time 300 -H @/etc/ntp-gui/backup.header \
     -o /srv/sicherung/ntp-gui/ntp-gui-$(date +%Y%m%d-%H%M).tar.gz \
     https://zeitserver.lan/api/v1/backup
```

`-f` sorgt dafür, dass ein Fehler (`401`, `403`, `429`) zu einem Rückgabewert ungleich 0 führt statt zu einer
Datei mit Fehlertext. `-H @datei` liest die Kopfzeile aus der Datei (curl ab 7.55).

Statt einer neuen Sicherung kannst du auch die letzte **nächtliche** abholen – dann muss ntp-gui nichts neu
erstellen. Die nächtliche Sicherung ist standardmäßig aus; gibt es keine, bricht das Rezept mit einer klaren
Meldung ab:

```bash
set -eu
name=$(curl -fsS -H @/etc/ntp-gui/backup.header https://zeitserver.lan/api/v1/backup/list \
       | python3 -c 'import json,sys; print(next((b["name"] for b in json.load(sys.stdin)["backups"] if b.get("download") and b.get("kind") == "nightly"), ""))')
[ -n "$name" ] || { echo "keine nächtliche Sicherung – im Dashboard „Nächtliche Sicherung“ einschalten" >&2; exit 1; }
curl -fsS -H @/etc/ntp-gui/backup.header -o "/srv/sicherung/ntp-gui/$name" \
     "https://zeitserver.lan/api/v1/backup?name=$name"
```

## Prüfsumme: ist das Archiv vollständig?

Jedes Archiv enthält `manifest.json` mit Größe und SHA-256 jedes Teils. Das kleine Prüfprogramm unten (nur
Python-Standardbibliothek, nichts wird entpackt) prüft das Format und jede Prüfsumme und endet mit Rückgabewert 0
nur, wenn alles stimmt. Als `/usr/local/bin/ntp-gui-sicherung-pruefen` ablegen und ausführbar machen:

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

Zusätzlich lohnt eine eigene Prüfsumme beim Ziel, um später stille Veränderungen auf dem Datenträger zu erkennen:
`sha256sum ntp-gui-*.tar.gz > SHA256SUMS` und später `sha256sum -c --ignore-missing SHA256SUMS`.
`--ignore-missing` (GNU coreutils) überspringt Archive, die die Rotation inzwischen gelöscht hat – ohne den
Schalter meldet die Prüfung nach der ersten Rotation für jedes gelöschte Archiv „FAILED“. Das Abholskript unten
streicht die Zeilen gelöschter Archive zusätzlich selbst aus `SHA256SUMS`.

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

`/usr/local/bin/ntp-gui-sicherung-abholen` – holt ab, prüft, und behält 30 Tage (Rotation):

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

Einschalten: `sudo systemctl daemon-reload && sudo systemctl enable --now ntp-gui-sicherung.timer`. Das Konto
`sicherung` braucht den Ordner `/etc/ntp-gui` samt Kopfzeilen-Datei und den beschreibbaren Zielordner
`/srv/sicherung/ntp-gui` – beides legt das [Grundrezept](#grundrezept-curl-mit-schlüssel-aus-einer-datei) so an.
Den Takt nicht enger als einmal je Minute wählen – eine Abholung am Tag reicht fast immer.

## restic (Sicherung direkt ins Repository)

restic nimmt die Sicherung über die Standardeingabe entgegen, ohne Zwischendatei. Ab restic 0.17 am besten mit
`--stdin-from-command`: Scheitert curl, legt restic **keinen** Schnappschuss an.

```bash
export RESTIC_REPOSITORY=/srv/restic/ntp-gui
export RESTIC_PASSWORD_FILE=/etc/restic/ntp-gui.pass
restic backup --tag ntp-gui --stdin-filename ntp-gui.tar.gz --stdin-from-command -- \
  curl -fsS --max-time 300 -H @/etc/ntp-gui/backup.header https://zeitserver.lan/api/v1/backup
restic forget --tag ntp-gui --keep-daily 14 --keep-weekly 8 --keep-monthly 12 --prune
```

Bei älteren restic-Versionen geht `curl … | restic backup --stdin --stdin-filename ntp-gui.tar.gz` – dann mit
`set -o pipefail` in bash, sonst bemerkt das Skript einen Fehler von curl nicht. Zum Prüfen eines
Schnappschusses: `restic dump latest ntp-gui.tar.gz > /tmp/n.tar.gz && ntp-gui-sicherung-pruefen /tmp/n.tar.gz`.
restic verschlüsselt das Repository selbst und erkennt Veränderungen mit `restic check`.

## rclone (in einen eigenen Speicher)

Erst lokal abholen und prüfen, dann mit rclone kopieren – so landet nie ein abgebrochenes Archiv im Ziel:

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

`set -eu` bricht beim ersten Fehler ab – dann wird auch nichts rotiert. Die Dateinamen enthalten Datum und
Uhrzeit, darum ergibt `sort -r` die neuesten zuerst.

`nas:` ist ein eigenes rclone-Ziel (SFTP, WebDAV, SMB oder ein eigener S3-kompatibler Speicher). Mit
`rclone check` oder `rclone hashsum sha256` lässt sich das Ziel später abgleichen. Für einen fremden
Speicheranbieter ein `crypt`-Ziel davorschalten – die Sicherung ist vertraulich.

## Synology (Aufgabenplaner und Hyper Backup)

Hyper Backup kann keine Datei über HTTP abholen. Der übliche Weg auf einer Synology:

1. **Systemsteuerung → Aufgabenplaner → Erstellen → Geplante Aufgabe → Benutzerdefiniertes Skript**, als
   eigener Benutzer (nicht `root`), täglich. Als Skript das Abholskript von oben, mit einem Zielordner in einem
   freigegebenen Ordner, z. B. `/volume1/sicherung/ntp-gui`. Die Kopfzeilen-Datei liegt in einem Ordner, auf den
   nur dieser Benutzer zugreifen darf. Fehlt `python3` für die Prüfung, reicht als Mindestprüfung
   `gzip -t "$DATEI.part" && tar -tzf "$DATEI.part" manifest.json`.
2. Bei „Ausführungsdetails per E-Mail senden“ nur „wenn das Skript abnormal beendet wird“ wählen – dann meldet
   die Synology einen Fehlschlag selbst.
3. **Hyper Backup** sichert diesen Ordner dann wie jeden anderen weiter (mit Versionierung und Rotation dort).

## Rotation beim Ziel

ntp-gui hält im eigenen Datenverzeichnis nur wenige Sicherungen vor (nächtlich 7, siehe `keep_nightly` in
`/api/v1/backup/list`). Die Aufbewahrung über Wochen und Monate gehört zum Ziel: `find -mtime` im Skript,
`restic forget --keep-…`, `rclone lsf --min-age` mit `rclone deletefile` oder die Versionierung in Hyper Backup. Behalte immer
mindestens einige der neuesten Archive, auch wenn sie älter sind als die Frist – sonst löscht eine längere
Störung beim Abholen irgendwann alles.

## Fehler und was sie bedeuten

| Antwort | Bedeutung |
|---|---|
| `401` | Schlüssel fehlt, ist falsch oder widerrufen. |
| `403` mit `FORBIDDEN_SCOPE` | Der Schlüssel hat ein anderes Recht – oder es wurde ein anderer Pfad als die beiden Sicherungs-Endpunkte abgefragt. |
| `429` mit `Retry-After` | Mit diesem Schlüssel wurde gerade erst abgeholt (höchstens einmal je Minute, `Retry-After` nennt die Restzeit) – oder eine andere Sicherung wird gerade erstellt oder heruntergeladen (`Retry-After: 15`). Nach der genannten Zeit erneut versuchen. |
| `404` | Die gespeicherte Sicherung mit diesem `name` gibt es nicht (mehr) – die Liste neu abfragen. |
