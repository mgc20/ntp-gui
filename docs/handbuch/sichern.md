# Sichern und umziehen

## Umziehen

Mit einer Datei zieht alles auf ein neues Gerät um: Einstellungen, Verlauf, Login, Passwörter, Kanäle, API-Schlüssel, „Meine Server“,
„Eigene Geräte“, Lebenszeichen und das selbst erzeugte NTS-Zertifikat. **Nie dabei** sind GPS-Position und Satellitenwinkel. Beide
Geräte brauchen mindestens Version 1.22.

1. **Altes Gerät:** **Einstellungen → Sichern → Umziehen**. Schreib das angezeigte Passwort auf und lade die Datei herunter. Dafür
   muss das Dashboard ein Passwort haben.
2. **Neues Gerät:** Starte ntp-gui, öffne es im Browser und wähl **Von altem Gerät umziehen**. Hast du dort schon etwas eingerichtet,
   findest du den Weg unter **Einstellungen → Sichern → Umzugsdatei einspielen**.
3. Wähl die Datei, gib ihr Passwort ein und sieh dir die Vorschau an. **Übernehmen** ersetzt alles auf dem neuen Gerät.
4. Die Karte **Umzug fertig** auf der Übersicht führt durch den Rest: altes Gerät ausschalten, Adresse im Router, Test-Meldung.

Bis **Übernehmen** ändert sich nichts. Schlägt dabei etwas fehl, bleibt alles, wie es war. Das alte Gerät verändert der Umzug nie.

- **Passwort weg:** Lade auf dem alten Gerät eine neue Datei herunter.
- **Altes Gerät kaputt:** Spiel deine letzte [Sicherung](#sichern) ein und gib Passwörter und Schlüssel neu ein.
- **Eigenes NTS-Zertifikat:** Dafür brauchst du zusätzlich einen Code. Er steht nur im Container-Log des alten Geräts, die Seite
  zeigt den Befehl dazu. Ohne Code brauchen deine Geräte die neue Zertifikatsdatei.
- **Ohne Zertifikat umziehen:** Lässt es sich nicht einpacken, wähl **Ohne NTS-Zertifikat herunterladen**.
- **Nur in der Compose-Datei:** Werte wie `WEB_PORT` und `EXTRA_CHRONY_CONF` überträgst du von Hand. Die Vorschau nennt sie.
- **Mehr als 30 Tage Verlauf:** Trag `HISTORY_DAYS` in die neue Compose-Datei ein, bevor du die Karte **Umzug fertig** schließt.
  Danach löscht ntp-gui, was älter als 30 Tage ist.
- **Ohne HTTPS** kann jemand im selben Netz Datei und Passwort mitlesen. Sicher geht es über [HTTPS](../integrationen/https.md) oder
  einen SSH-Tunnel. Danach öffnest du `http://localhost:8080`:

  ```sh
  ssh -L 8080:localhost:8080 benutzer@server
  ```

> **Wer Datei und Passwort hat, hat deine Schlüssel.** Lösch die Datei nach dem Umzug und nach einer Woche auch die Daten auf dem alten
> Gerät. Die Datei ist verschlüsselt, ntp-gui lädt sie nirgendwohin hoch.

## Sichern

**Einstellungen → Sichern → Sicherung herunterladen** speichert alles in einer Datei: Einstellungen, Verlauf,
Jahreskalender, Ereignisse, Geräte mit Namen und Notizen, Gruppen, Regeln, GPS-Kalibrierung und Benachrichtigungskanäle.

Geräte, die ntp-gui nur prüft („Eigene Geräte“), sind nicht dabei. Fragt ein geprüftes Gerät auch selbst nach der Zeit, sichert
ntp-gui davon nur den Namen, den du dem Gerät gegeben hast, nicht die Prüfung.

**Nie enthalten** sind GPS-Position, Passwörter, API-Schlüssel, Tokens und Ziele der Kanäle, eigene DNS-Server, NTS-Schlüssel und
-Zertifikate, „Meine Server“, „Eigene Geräte“ und empfangene Lebenszeichen. Das trägst du auf einem neuen Gerät neu ein.

> **Nicht teilen:** Die Sicherung enthält IP- und MAC-Adressen, Namen und Notizen der Geräte in deinem Netz und wann sie
> nach der Zeit gefragt haben. Für Fehlerberichte nimm das gefilterte [Diagnosepaket](diagnose.md#diagnosepaket). ntp-gui lädt die Sicherung
> nirgendwohin hoch.
>
> **Sicherungen aus Versionen vor 1.16.1** enthalten auch Satellitenzahlen und Empfangswerte. Daraus lässt sich über Tage deine
> Region eingrenzen. Lösche sie oder bewahre sie sicher auf.

## Nächtliche Sicherung

Der Schalter steht im selben Reiter, Standard ist aus. Gegen 3 Uhr legt ntp-gui eine Sicherung unter
`/var/lib/chrony/ntp-gui/sicherungen/` ab und behält die letzten 7. Unter **Gespeicherte Sicherungen** lädst du sie herunter.

**Achtung:** Sie liegt auf demselben Datenträger. Geht die Karte kaputt, ist sie auch weg. Lade regelmäßig eine herunter oder
[lass sie abholen](#sicherung-abholen-lassen).

Schlägt eine Sicherung fehl oder ist die letzte älter als 48 Stunden, steht das in der Übersicht. Fehlschläge gehen auch an
deine Benachrichtigungskanäle.

## Wiederherstellen

1. **Wiederherstellen …** wählen und die Datei hochladen (höchstens 200 MiB). ntp-gui prüft sie und zeigt, was sich ändert.
2. **Übernehmen** schreibt die Daten. Den jetzigen Stand sichert ntp-gui vorher; die letzten 5 davon bleiben.
3. Gib fehlende Passwörter und Tokens ein. Neue Kanäle sind ausgeschaltet, bis du sie geprüft hast.

Ältere Sicherungen wandelt ntp-gui um. Sicherungen aus einer neueren Version lehnt es ab: Eine
Sicherung aus 1.17 lässt sich in 1.16 nicht einspielen.

Der [Jahreskalender](uhrqualitaet.md#jahreskalender) ist enthalten. Beim Einspielen ersetzt ntp-gui die Tage vor der Sicherung.
Hat eine ältere Sicherung keine Tageswerte, bleibt der vorhandene Kalender stehen.

## Eigene NTS-Zertifizierungsstelle

Hast du das [Zertifikat für NTS selbst erzeugt](nts.md#zertifikat-selbst-erzeugen), steht die Zertifizierungsstelle **nicht** in der
Sicherung, sonst könnte jeder mit der Datei gefälschte Zertifikate ausstellen.

**Nach dem Wiederherstellen** auf einem neuen Gerät erzeugt ntp-gui von selbst eine neue Stelle. Deine Geräte brauchen dann die
neue Datei, und die alte gehört dort gelöscht.

**Umzug mit derselben Stelle:** Nimm [Umziehen](#umziehen). Startet ntp-gui auf dem alten Gerät nicht mehr, geht es von Hand: Nimm das ganze Volume `chrony-data` mit. Oder kopiere bei gestopptem Container als root nur den
Ordner `nts-ca` aus dem Volume. Er muss auf dem neuen Gerät root gehören, der Ordner mit Rechten `0700`, die Dateien mit `0600`:

```sh
# auf dem neuen Gerät als root, im Ordner des Volumes
chown -R root:root nts-ca && chmod 700 nts-ca && chmod 600 nts-ca/*
```

Behandle den Ordner wie ein Passwort und lösch ihn danach auf dem alten Gerät.

**Zurück auf 1.20:** Diese Version kennt die eigene Stelle nicht. NTS geht aus, normales NTP läuft weiter. Kommst du später auf eine
neuere Version zurück, stell das Zertifikat neu aus: Alle Geräte brauchen dann die neue Datei.

## Vor einem Update

Startet ntp-gui mit einer anderen Version als zuletzt, kopiert es vorher `settings.json` und `ntp-gui.db` nach
`sicherungen/vor-update-<alte Version>-<Zeit>/`. Die letzten 3 bleiben. Abschalten geht mit `BACKUP_BEFORE_UPDATE=false`.

Diese Kopie enthält auch Passwort-Hash, Tokens und Position. Deshalb kannst du sie nicht herunterladen. **Alte Geheimnisse
bleiben darin**, auch wenn du das Passwort änderst oder einen Schlüssel widerrufst. So löschst du die Ordner:

```sh
docker compose exec ntp-gui sh -c 'rm -rf /var/lib/chrony/ntp-gui/sicherungen/vor-update-*'
```

Danach kommst du nicht mehr auf den alten Stand zurück.

## Zurück auf eine ältere Version

Die Übersicht warnt, wenn du eine ältere Version startest, und nennt den passenden Ordner. Änderungen seit dem Update gehen
beim Zurückspielen verloren. Beispiel für 1.15.0:

1. Trag in der Compose-Datei das alte Image ein, etwa `ghcr.io/mgc20/ntp-gui:1.15.0`.
2. Spiel den Ordner zurück. `<Zeit>` ersetzt du durch den Namen bei dir:

   ```sh
   docker compose stop
   docker compose run --rm --no-deps --entrypoint sh ntp-gui -c 'cd /var/lib/chrony/ntp-gui \
     && cp sicherungen/vor-update-1.15.0-<Zeit>/settings.json . \
     && cp sicherungen/vor-update-1.15.0-<Zeit>/ntp-gui.db . \
     && rm -f ntp-gui.db-wal ntp-gui.db-shm'
   docker compose up -d
   ```

Kennt ntp-gui die alte Version nicht, heißt der Ordner `vor-update-unbekannt-<Zeit>`.

### Sicherung abholen lassen

Dein NAS, restic oder ein systemd-Timer kann die Sicherung regelmäßig abholen. ntp-gui schickt von sich aus nichts. Leg dafür
einen Schlüssel mit Recht **nur Sicherung abholen** (`backup`) an. Er kann nichts zurückspielen und nichts anderes lesen.

```bash
# Schlüssel aus einer Datei (chmod 600), nicht in der Kommandozeile
curl -fsS -H @/etc/ntp-gui/backup.header -o ntp-gui.tar.gz http://<host>:8080/api/v1/backup
```

- Je Schlüssel geht eine Abholung pro Minute, sonst kommt `429` mit `Retry-After`. Das gilt auch für `admin`-Schlüssel.
- Jede Abholung steht im Ereignisprotokoll.
- `GET /api/v1/backup/list` nennt gespeicherte Sicherungen, `?name=` holt eine davon.
- Nutz den Schlüssel nur über HTTPS oder im eigenen Netz.

Rezepte für systemd, restic, rclone und Synology:
[docs/integrationen/sicherung-abholen.md](../integrationen/sicherung-abholen.md).
