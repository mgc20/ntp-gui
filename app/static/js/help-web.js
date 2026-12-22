// Erklärungen zu HTTPS per Reverse Proxy, vertrauenswürdigen Proxys und der Sprache des Dashboards.
// Wird in help.js in HELP übernommen; die Schlüssel stehen gesammelt in HELP_GROUP_WEB.
export const HELP_WEB = {
  https_proxy: {
    title: "HTTPS fürs Dashboard",
    text: "ntp-gui spricht selbst nur HTTP. Passwort und API-Schlüssel gehen dann **lesbar** durchs Netz. "
      + "Schalte für HTTPS einen Reverse Proxy davor, zum Beispiel Caddy, Traefik oder Nginx Proxy Manager. Er "
      + "muss den Host-Kopf unverändert weitergeben, sonst lehnt ntp-gui das Speichern ab. Die Anleitung mit "
      + "fertigem Beispiel steht in `docs/integrationen/https.md`.",
  },
  trusted_proxies: {
    title: "Vertrauenswürdige Proxys",
    text: "Trage hier die Adresse deines Reverse Proxys ein, zum Beispiel `192.168.1.2/32`; auf demselben "
      + "Rechner `127.0.0.1/32,::1/128`. Dann erkennt ntp-gui die echte Browser-Adresse und ob HTTPS genutzt "
      + "wird. Standard: keiner. **Vorsicht:** Trage nie das ganze Netz ein, sonst kann jedes Gerät darin eine "
      + "falsche Adresse vorgeben. Anmeldung und Zugriffsschutz hängen nicht davon ab.",
  },
  allowed_hosts: {
    title: "Erlaubte Namen",
    text: "Hat das Dashboard kein Passwort, antwortet es nur unter bekannten Namen. IP-Adressen und lokale Namen "
      + "wie `.lan` gehen immer; andere trägst du hier ein, etwa `zeit.example.org`. So können fremde "
      + "Webseiten keine Daten über deinen Browser auslesen (DNS-Rebinding). `WEB_ALLOWED_HOSTS=*` schaltet "
      + "den Schutz ab. Wirst du abgelehnt, öffne das Dashboard über die IP-Adresse.",
  },
  ui_language: {
    title: "Sprache des Dashboards",
    text: "Deutsch oder Englisch, nur für **diesen Browser**. Ohne Auswahl gilt Deutsch. Englisch ist noch eine "
      + "Beta: Fehlt eine Übersetzung, steht dort der deutsche Text. Das betrifft vor allem Erklärungen, "
      + "Hinweise und Ereignisse.",
  },
  ui_tabstate: {
    title: "Zustand im Browser-Tab",
    text: "Zeigt den Zustand des Servers im Symbol und die Zahl der Hinweise im Titel des Tabs. Grüner Punkt: in "
      + "Ordnung. Gelbes Dreieck: Warnung. Roter Punkt: kritisch. Grauer Ring: seit mindestens 10 Sekunden "
      + "keine Verbindung. Gilt nur für **diesen Browser**, Standard ist an.",
  },
};

export const HELP_GROUP_WEB = {
  id: "web",
  title: "Zugang und Sprache",
  keys: ["https_proxy", "trusted_proxies", "allowed_hosts", "ui_language", "ui_tabstate"],
};
