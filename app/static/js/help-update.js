// Erklärungen zum Update-Hinweis (System → Einstellungen → Dashboard & Zugang, Banner oben). Wird in help.js in HELP
// übernommen; die Schlüssel stehen gesammelt in HELP_GROUP_UPDATE, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_UPDATE = {
  update_check: {
    title: "Update-Hinweis",
    text: "Fragt **einmal am Tag** bei GitHub, ob es eine neuere Version gibt, und zeigt dann ein Banner. "
      + "Standard ist **aus**; ohne deine Zustimmung wird nichts gesendet. GitHub sieht dabei deine "
      + "öffentliche IP-Adresse und dass dort vermutlich ntp-gui läuft, aber weder Version noch Daten. ntp-gui "
      + "lädt nichts herunter und **aktualisiert sich nie selbst**.",
  },
  update_banner: {
    title: "Neue Version verfügbar",
    text: "Es gibt eine neuere Version als die installierte. Aktualisieren: `docker compose pull && docker "
      + "compose up -d`. Einstellungen, Verlauf und Ereignisse bleiben erhalten. „✕“ blendet das Banner für "
      + "diese Version in diesem Browser aus. Willst du Updates automatisieren, nimm Diun (nur melden) oder "
      + "What's up Docker. Watchtower wird nicht mehr gepflegt.",
  },
  update_attention: {
    title: "Achtung beim Update",
    text: "Bei diesem Update musst du selbst etwas tun oder prüfen. Das kann auch eine übersprungene Version "
      + "betreffen. Lies vorher die Release-Notizen. Bei älteren Versionen fehlt diese Markierung manchmal; "
      + "dann hilft der Abschnitt „Von … auf …“ in der README.",
  },
  update_skipped: {
    title: "Übersprungene Versionen",
    text: "Versionen zwischen der installierten und der neuesten. Lies für jede den Abschnitt „Von … auf …“ "
      + "unter **Update-Hinweise** in der README; die Links führen dorthin. „mindestens“ heißt: Es können noch "
      + "mehr sein, weil nur die letzten 20 Veröffentlichungen geprüft werden.",
  },
  update_current: {
    title: "Installierte Version",
    text: "Die Version dieses Containers. „unbekannt“ steht bei selbst gebauten Images ohne Versionsnummer. Dann "
      + "zeigt der Update-Hinweis nur die neueste Version, ohne zu vergleichen.",
  },
  update_latest: {
    title: "Neueste Version",
    text: "Die höchste Version auf GitHub bei der letzten erfolgreichen Prüfung. Vorabversionen und Entwürfe "
      + "zählen nicht. Der Link führt immer zur Release-Seite von ntp-gui.",
  },
  update_last: {
    title: "Letzte Prüfung",
    text: "Wann ntp-gui zuletzt bei GitHub gefragt hat und ob es geklappt hat. Nach einem Fehler versucht es "
      + "ntp-gui erst am nächsten Tag wieder.",
  },
  update_next: {
    title: "Nächste Prüfung",
    text: "Zeitpunkt der nächsten Anfrage. Die Uhrzeit ist zufällig, damit nicht alle Installationen "
      + "gleichzeitig fragen.",
  },
  update_whatsnew: {
    title: "Neu nach dem Update",
    text: "Erscheint einmal nach dem ersten Start einer neuen Version. Was sich geändert hat, steht in der "
      + "README unter **Update-Hinweise** und in den **Release-Notizen** auf GitHub. Vorher sichert ntp-gui "
      + "den alten Stand unter `sicherungen/vor-update-<alte Version>-<Zeit>`. Lief die alte Version über 90 "
      + "Tage ohne Neustart, heißt der Ordner eventuell `vor-update-unbekannt-<Zeit>`.",
  },
  update_downgrade: {
    title: "Ältere Version gestartet",
    text: "Diese Version kennt neuere Daten womöglich nicht. Alten Stand zurückspielen: `docker compose stop`, "
      + "dann `docker compose run --rm --no-deps --entrypoint sh ntp-gui -c 'cd /var/lib/chrony/ntp-gui && cp "
      + "sicherungen/vor-update-…/settings.json . && cp sicherungen/vor-update-…/ntp-gui.db . && rm -f "
      + "ntp-gui.db-wal ntp-gui.db-shm'` und `docker compose up -d`. Setze bei „…“ den Ordner dieser Version "
      + "ein. Spätere Änderungen gehen verloren.",
  },
};

export const HELP_GROUP_UPDATE = {
  id: "update",
  title: "Update-Hinweis",
  keys: ["update_check", "update_banner", "update_attention", "update_current", "update_latest", "update_skipped", "update_last",
    "update_next", "update_whatsnew", "update_downgrade"],
};

