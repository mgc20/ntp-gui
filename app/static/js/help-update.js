// Erklärungen zum Update-Hinweis (System → Einstellungen → Dashboard & Zugang, Banner oben). Wird in help.js in HELP
// übernommen; die Schlüssel stehen gesammelt in HELP_GROUP_UPDATE, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_UPDATE = {
  update_check: {
    title: "Update-Hinweis",
    text: "Eingeschaltet fragt ntp-gui **einmal am Tag** zu einer zufälligen Uhrzeit bei GitHub nach den letzten 20 "
      + "Releases (`api.github.com/repos/mgc20/ntp-gui/releases?per_page=20`, eine Anfrage) und vergleicht sie hier im "
      + "Container mit der installierten Version. Ist eine neuere da, erscheint oben ein Banner und in der Übersicht ein Hinweis mit Link "
      + "zu den Release-Notizen. Die zufällige Uhrzeit verteilt die Anfragen vieler Installationen über den Tag; ist sie "
      + "beim Einschalten für heute schon vorbei, kommt die erste Prüfung innerhalb einer Minute. "
      + "**Was GitHub sieht – ehrlich:** einmal am Tag deine öffentliche IP-Adresse (per GeoIP grob ortbar, meist "
      + "Stadt oder Region) und dass dort vermutlich ntp-gui läuft. Mehr nicht: Die Anfrage ist fest verdrahtet, "
      + "der User-Agent heißt nur „ntp-gui“ – ohne Version, ohne Kennung, ohne Daten dieser Instanz. Der Datenschutzfilter "
      + "(Zweck „update_check“) lässt nichts anderes hinaus. Weiterleitungen werden nicht befolgt, nach 10 s wird "
      + "abgebrochen, die Antwort ist auf 512 KiB begrenzt. Darum ist der Hinweis **aus**, bis du ihn einschaltest. "
      + "**Kein Download, kein automatisches Update** – du entscheidest, wann du das Image tauschst.",
  },
  update_banner: {
    title: "Neue Version verfügbar",
    text: "GitHub nennt eine neuere ntp-gui-Version als die installierte. Aktualisieren: neues Image ziehen und den "
      + "Container neu erstellen (`docker compose pull && docker compose up -d`). Einstellungen, Verlauf und "
      + "Ereignisse liegen im Volume und bleiben erhalten; Änderungen an gespeicherten Einstellungen nennt die "
      + "Einstellungsseite danach unter „Was sich beim Update geändert hat“. „✕“ blendet das Banner für diese Version "
      + "in diesem Browser aus. "
      + "Wer Updates automatisch gemeldet oder eingespielt haben will, nimmt **Diun** (meldet neue Image-Tags per "
      + "E-Mail, ntfy, Gotify …) oder **What's up Docker (WUD)**. Watchtower ist seit Dezember 2025 archiviert und bekommt "
      + "keine Fehlerbehebungen mehr – dafür nicht mehr einsetzen.",
  },
  update_attention: {
    title: "Achtung beim Update",
    text: "Der Release-Text enthält „BREAKING“ oder „Achtung“: Bei dieser Version musst du vor oder nach dem Update etwas "
      + "selbst tun oder prüfen – z. B. eine umbenannte Umgebungsvariable, ein geändertes Volume oder ein neuer Port. "
      + "Gezählt werden alle Versionen zwischen der installierten und der neuesten (die neueste eingeschlossen): Springst "
      + "du von 1.10 auf 1.12.1 und hatte 1.11 eine markierte Zeile, steht diese mit Versionsnummer im Hinweis, auch "
      + "wenn 1.12.1 selbst keine hat. Gelesen wird nur der GitHub-Release-Text: Dort steht jeder Punkt des "
      + "CHANGELOG-Abschnitts „Achtung beim Update“ als Zeile „Achtung: …“. Ältere Release-Texte enthalten keine "
      + "solchen Zeilen; für sie gelten die Abschnitte „Von … auf …“ der README. Lies vor dem Tausch des Images die "
      + "vollständigen Release-Notizen.",
  },
  update_skipped: {
    title: "Übersprungene Versionen",
    text: "Zwischen der installierten und der neuesten Version liegen weitere Releases. Lies für jeden Sprung den "
      + "Abschnitt „Von … auf …“ unter **Update-Hinweise** in der README – die Links führen direkt dorthin. "
      + "„mindestens“ heißt: Die Liste der letzten 20 Releases reicht nicht bis zu deiner Version zurück. "
      + "Vorabversionen und Entwürfe zählen nicht; reine Fehlerbehebungen (z. B. 1.12.0 → 1.12.1) haben keinen eigenen "
      + "Abschnitt.",
  },
  update_current: {
    title: "Installierte Version",
    text: "Die Version dieses Containers (aus dem Image). „unbekannt“ bei selbst gebauten Images ohne Versionsnummer – "
      + "dann kann der Update-Hinweis nicht vergleichen und zeigt nur die neueste Version an.",
  },
  update_latest: {
    title: "Neueste Version auf GitHub",
    text: "Das höchste Release in der Liste, die GitHub bei der letzten erfolgreichen Prüfung lieferte, mit Titel. "
      + "Vorabversionen (Release Candidates), Entwürfe und fehlerhafte Einträge zählen nicht. Der Link führt immer zu `github.com/mgc20/ntp-gui/releases` – er wird "
      + "aus der Versionsnummer gebaut, nie aus der Antwort übernommen.",
  },
  update_last: {
    title: "Letzte Prüfung",
    text: "Wann ntp-gui zuletzt gefragt hat und ob es geklappt hat. Scheitert eine Prüfung (kein Internet, DNS, "
      + "GitHub-Limit), wird es erst am nächsten Tag wieder versucht – nie öfter als einmal am Tag.",
  },
  update_next: {
    title: "Nächste Prüfung",
    text: "Die für heute bzw. morgen ausgewürfelte Uhrzeit. Nach einem Neustart des Containers wird neu gewürfelt; "
      + "eine schon erledigte Prüfung des Tages zählt trotzdem.",
  },
  update_whatsnew: {
    title: "Was ist neu nach dem Update",
    text: "Nach dem ersten Start einer neuen Version zeigt die Übersicht einmal den Hinweis „Was ist neu“; ✕ blendet "
      + "ihn aus (für alle, nicht nur in diesem Browser). **Was sich je Version ändert, steht nicht hier**, sondern in "
      + "der README im Abschnitt **Update-Hinweise** (je Versionssprung ein Abschnitt „Von … auf …“: was du tun musst "
      + "und was sich am Verhalten ändert) und in den Release-Notizen auf GitHub; ntp-gui lädt beides nicht nach. "
      + "Geänderte gespeicherte Einstellungen nennt die Einstellungsseite unter „Was sich beim Update geändert hat“. "
      + "Der Hinweis selbst fragt nirgends nach – er kommt allein aus dem Vergleich mit der Version des letzten Laufs. "
      + "Vor dem ersten Start einer neuen Version sichert ntp-gui Einstellungen und Datenbank in "
      + "`sicherungen/vor-update-<alte Version>-<Zeit>` (siehe „Sicherung vor einem Update“); im Ereignisprotokoll und "
      + "in der Zeitleiste (Marker „Neustart“) steht „Update von X auf Y“. Das geht an keinen Benachrichtigungskanal. "
      + "Die Version des letzten Laufs steht in `versionswechsel.json`; fehlt die Datei (die alte Version kannte sie "
      + "noch nicht), nimmt ntp-gui sie aus dem letzten Start-Ereignis. Das Protokoll behält Ereignisse 90 Tage: Lief "
      + "die alte Version länger ohne Neustart, heißt der Ordner `vor-update-unbekannt-<Zeit>` und der Hinweis nennt "
      + "keine Vorversion – die Sicherung ist trotzdem da.",
  },
  update_downgrade: {
    title: "Ältere Version gestartet",
    text: "Die laufende Version ist älter als die zuletzt gelaufene. Die neuere hat Einstellungen und Datenbank "
      + "womöglich schon umgestellt; eine ältere Version liest das meist, kennt aber neue Werte nicht. Sauber zurück "
      + "geht es mit dem Ordner `vor-update-<diese Version>-<Zeit>` unter `sicherungen` – er entstand beim Update von "
      + "dieser Version und enthält ihren Stand von damals (spätere Änderungen fehlen dann). So spielst du ihn zurück: "
      + "Container stoppen (`docker compose stop`), dann `docker compose run --rm --no-deps --entrypoint sh ntp-gui -c "
      + "'cd /var/lib/chrony/ntp-gui && cp sicherungen/vor-update-…/settings.json . && cp "
      + "sicherungen/vor-update-…/ntp-gui.db . && rm -f ntp-gui.db-wal ntp-gui.db-shm'` (Ordnernamen einsetzen, Dienstname "
      + "wie in deiner Compose-Datei) und wieder starten (`docker compose up -d`). Beim Downgrade selbst hat ntp-gui "
      + "den neueren Stand ebenfalls gesichert (`vor-update-<neuere Version>-…`).",
  },
};

export const HELP_GROUP_UPDATE = {
  id: "update",
  title: "Update-Hinweis",
  keys: ["update_check", "update_banner", "update_attention", "update_current", "update_latest", "update_skipped", "update_last",
    "update_next", "update_whatsnew", "update_downgrade"],
};

