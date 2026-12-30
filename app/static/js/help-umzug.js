// Erklärungen zu „Auf ein neues Gerät umziehen“ (Einstellungen → Sichern und Willkommens-Assistent, 1.22). Wird in help.js
// in HELP übernommen; die Schlüssel stehen gesammelt in HELP_GROUP_UMZUG, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_UMZUG = {
  umzug: {
    title: "Umziehen",
    text: "Auf dem **alten Gerät** wählst du **Umziehen** und lädst eine verschlüsselte Datei herunter. Auf dem **neuen** wählst "
      + "du sie aus und gibst ihr Passwort ein. Du siehst erst eine Vorschau, dann ersetzt die Datei alles auf dem neuen "
      + "Gerät. Mit dabei sind Passwörter und Schlüssel, nie dein Standort. Schlägt etwas fehl, bleibt alles, wie es war.",
  },
  umzug_password: {
    title: "Passwort der Umzugsdatei",
    text: "ntp-gui denkt es sich aus und zeigt es nur einmal. Strich, Leerzeichen und Groß- oder Kleinschreibung sind egal. Ist es "
      + "weg, lade auf dem alten Gerät eine neue Datei herunter. **Vorsicht:** Wer Datei und Passwort hat, hat auch deine "
      + "Schlüssel. Bewahre beides getrennt auf und lösch die Datei nach dem Umzug.",
  },
  umzug_nts: {
    title: "Code für das NTS-Zertifikat",
    text: "Nur nötig, wenn das alte Gerät sein NTS-Zertifikat selbst erzeugt. Der Code steht allein im Container-Log des alten "
      + "Geräts. So kommt niemand über das Dashboard an den Schlüssel. Ohne Code geht der Umzug auch. Dann brauchen deine "
      + "Geräte die neue Zertifikatsdatei.",
  },
  umzug_address: {
    title: "Die alte Adresse übernehmen",
    text: "Schalte zuerst das alte Gerät aus. Öffne dann die Liste der Geräte in deinem Router, wähl das neue und gib ihm fest die "
      + "Adresse des alten, etwa `192.168.1.10`. Starte das neue Gerät neu. Deine Geräte merken nichts davon. Geht das nicht, "
      + "trag die neue Adresse in jedem Gerät ein oder verteil sie im Router per **DHCP-Option 42**.",
  },
  umzug_http: {
    title: "Umziehen ohne HTTPS",
    text: "Über `http://` kann jemand im selben Netz Datei und Passwort mitlesen. In deinem eigenen Netz ist das meist in "
      + "Ordnung, in einem fremden nicht. Sicher ist HTTPS oder ein SSH-Tunnel: `ssh -L 8080:localhost:8080 benutzer@server`, danach "
      + "öffnest du `http://localhost:8080`.",
  },
};

export const HELP_GROUP_UMZUG = {
  id: "umzug",
  title: "Umziehen",
  keys: ["umzug", "umzug_password", "umzug_nts", "umzug_address", "umzug_http"],
};
