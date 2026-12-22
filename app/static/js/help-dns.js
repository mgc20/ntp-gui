// Erklärungen zu „DNS für ntp-gui“ (1.4). Wird in help.js in HELP übernommen; die Schlüssel stehen
// gesammelt in HELP_GROUP_DNS, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_DNS = {
  dns: {
    title: "DNS für ntp-gui",
    text: "Legt fest, welche DNS-Server ntp-gui **selbst** fragt, vor allem für die Namen seiner Zeitquellen. "
      + "Wichtig ist das, wenn AdGuard Home oder Pi-hole Zeitserver-Namen auf ntp-gui umschreibt: Sonst fragt "
      + "ntp-gui am Ende sich selbst. Eigene DNS-Server verhindern das.",
  },
  dns_modes: {
    title: "Welcher Modus?",
    text: "**System-DNS**: der DNS aus Docker oder vom Router. **Eigene DNS-Server**: feste Adressen, "
      + "unverschlüsselt und umleitbar (Port 53). **DNS-over-TLS** (Port 853) und **DNS-over-HTTPS** (Port "
      + "443): verschlüsselt und geprüft, im LAN nicht umleitbar. Mit AdGuard oder Pi-hole im Netz nimm "
      + "DNS-over-TLS mit zwei Servern, etwa `dns.quad9.net` und `one.one.one.one`.",
  },
  dns_state: {
    title: "Zustand",
    text: "**läuft**: Die eigenen Server antworten. **wartet auf erste Anfrage**: noch nichts aufgelöst. "
      + "**System-DNS als Ersatz**: Die eigenen Server antworten nicht, ntp-gui fragt den ursprünglichen DNS. "
      + "**keine Auflösung**: Auch dieser antwortet nicht. **nicht gestartet**: Es gilt wieder der System-DNS. "
      + "Lade die Seite neu, um den aktuellen Stand zu sehen.",
  },
  dns_resolv: {
    title: "resolv.conf",
    text: "In dieser Datei steht, welchen DNS-Server Linux fragt. Mit eigenen Servern trägt ntp-gui dort "
      + "127.0.0.1 ein und stellt das Original später wieder her. Ist die Datei schreibgeschützt, setze `dns: "
      + "127.0.0.1` in der Compose-Datei. Verschlüsselte DNS-Server brauchen dann einen Eintrag unter „Feste "
      + "Adressen“, zum Beispiel `dns.quad9.net=9.9.9.9`.",
  },
  dns_upstreams: {
    title: "Eigene Server",
    text: "Zeigt je Server Antworten, letzte Antwortzeit und den letzten Fehler. Ist einer nicht erreichbar oder "
      + "antwortet dreimal zu spät, fragt ntp-gui 30 Sekunden lang nur die anderen. Bei DNS-over-HTTPS steht "
      + "nur der Servername da, weil die Adresse eine Konto-Kennung enthalten kann.",
  },
  dns_fallback: {
    title: "System-DNS als Ersatz",
    text: "Antwortet keiner der eigenen Server, fragt ntp-gui den ursprünglichen DNS des Containers und "
      + "schreibt ein Ereignis. **Vorsicht:** Diese Anfragen sind unverschlüsselt. Schreibt dieser DNS "
      + "Zeitserver-Namen um, fragt ntp-gui womöglich sich selbst. Sobald deine Server zurück sind, gelten "
      + "wieder sie. Ist dir Datenschutz wichtiger als Ausfallsicherheit, schalte den Ersatz ab.",
  },
  dns_pin: {
    title: "Feste Adressen",
    text: "Ordnet verschlüsselten DNS-Servern eine IP-Adresse zu, zum Beispiel `dns.quad9.net=9.9.9.9`. Sonst "
      + "fragt ntp-gui dafür zuerst den System-DNS. Pflicht ist der Eintrag, wenn in der Compose-Datei `dns: "
      + "127.0.0.1` steht. Das Zertifikat wird weiterhin geprüft.",
  },
  dns_counts: {
    title: "Anfragen",
    text: "Anfragen seit dem Start oder dem letzten Speichern: insgesamt, aus dem Zwischenspeicher, über den "
      + "System-DNS und ohne Antwort. Der Zwischenspeicher hält Antworten höchstens 5 Minuten.",
  },
  dns_last_ok: {
    title: "Letzte erfolgreiche Auflösung",
    text: "Wann zuletzt einer deiner eigenen Server geantwortet hat. ntp-gui prüft jeden 20 Sekunden nach dem "
      + "Start und dann alle 15 Minuten. Dabei fragt es nur nach dem Namen deiner ersten Zeitquelle. Im Modus "
      + "„System-DNS“ gibt es keine zusätzlichen Anfragen.",
  },
  dns_reachable: {
    title: "Erreichbar",
    text: "So viele deiner eigenen DNS-Server haben zuletzt geantwortet. Trage mindestens zwei ein: Fällt einer "
      + "aus, übernimmt der andere. Ausfall und Rückkehr stehen im Ereignisprotokoll.",
  },
  dns_nts: {
    title: "NTS und DNS",
    text: "NTS prüft das Zertifikat gegen den **Namen** des Zeitservers. Ohne funktionierendes DNS gibt es "
      + "deshalb keinen neuen Schlüsselaustausch. Trage zwei DNS-Server verschiedener Betreiber ein, zum "
      + "Beispiel `dns.quad9.net` und `one.one.one.one`.",
  },
};

export const HELP_GROUP_DNS = {
  id: "dns",
  title: "DNS für ntp-gui",
  keys: ["dns", "dns_modes", "dns_state", "dns_resolv", "dns_upstreams", "dns_fallback", "dns_pin", "dns_counts",
    "dns_last_ok", "dns_reachable", "dns_nts"],
};
