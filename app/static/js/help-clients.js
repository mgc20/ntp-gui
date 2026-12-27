// Erklärungen zu „Zeitserver erzwingen“ und zur passiven Messung der Client-Uhren.
// Wird in help.js in HELP übernommen; die Schlüssel stehen gesammelt in
// HELP_GROUP_CLIENTS, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_CLIENTS = {
  // --- Passive Messung -------------------------------------------------------
  clientmon: {
    title: "Uhren der Clients beobachten",
    text: "Jede NTP-Anfrage enthält die Uhrzeit des Geräts. ntp-gui liest sie mit und zeigt, **wer deinen Server "
      + "nutzt** und ob die Uhren stimmen. Dafür sendet ntp-gui nichts, und die Werte bleiben auf diesem "
      + "Server. Nötig sind das Recht `NET_RAW` (bei Docker Standard) und am besten `network_mode: host`.",
  },
  client_offset: {
    title: "Uhr geht falsch um",
    text: "So weit weicht die Uhr des Geräts von diesem Server ab. **Positiv**: Sie geht vor. **Negativ**: Sie "
      + "geht nach. Die Laufzeit im Netz zählt mit, daher sind Werte unter etwa **5 ms** gut. Bleibt der "
      + "Wert dauerhaft groß, stellt das Gerät seine Uhr nicht oder nur selten.",
  },
  client_state: {
    title: "Zustand eines Geräts",
    text: "**Geht falsch:** ab 0,5 s daneben. **Weicht etwas ab:** mehr als 5 ms, bei Prüfung mehr als die "
      + "Toleranz. **Meldet sich nicht mehr:** viel länger still als üblich. **Fragt sehr oft:** öfter als alle 8 s. "
      + "**Antwortet nicht:** auf die Prüfung. **Ohne gültige Zeit:** weiß selbst nicht, wie spät es ist. **Uhrzeit "
      + "unbekannt:** verrät sie nicht oder noch nicht gemessen.",
  },
  client_measurable: {
    title: "Messbar?",
    text: "**messbar**: Das Gerät sendet seine echte Uhrzeit mit. **verschleiert**: Es sendet absichtlich eine "
      + "Zufallszahl, etwa chrony oder NTS-Clients. Das schützt das Gerät und ist kein Fehler. **ohne "
      + "Zeitstempel**: Es sendet nur Nullen. **Uhr > 1 Tag daneben**: Die Uhr geht wirklich falsch, oft "
      + "nach einem Stromausfall.",
  },
  clientmon_status: {
    title: "Messung der Client-Uhren",
    text: "Zeigt, ob ntp-gui die Anfragen mitliest. **Nicht verfügbar**: Dem Container fehlt meist das Recht "
      + "`NET_RAW`, oder die Funktion ist ausgeschaltet. Scheinen alle Anfragen vom Docker-Gateway zu "
      + "kommen, hilft `network_mode: host`.",
  },

  // --- Clients 2.0: Detailseite und Netzüberblick ----------------------------------
  client_detail: {
    title: "Ein Gerät im Detail",
    text: "Zeigt alles zu einem Gerät: Verlauf seiner Uhr, Abstand der Anfragen, vermutete Software, Name und "
      + "Hersteller. Die Daten stammen aus den Anfragen des Geräts und bleiben auf diesem Server. ntp-gui "
      + "fragt das Gerät nur, wenn du **Aktiv nachmessen** drückst oder es regelmäßig prüfen lässt.",
  },
  client_offset_chart: {
    title: "Abweichung über die Zeit",
    text: "Jeder Punkt ist eine Anfrage: Uhrzeit des Geräts minus Uhrzeit dieses Servers. Gespeichert wird "
      + "höchstens alle **2 Minuten** ein Punkt, **7 Tage** lang. Ein Sägezahn heißt: Die Uhr läuft weg und "
      + "wird bei jeder Abfrage zurückgestellt. Verschleiert das Gerät seine Zeit, bleibt das Diagramm leer.",
  },
  client_interval_chart: {
    title: "Abstand der Anfragen",
    text: "**Abstand der Anfragen**: So lange hat das Gerät zwischen zwei Anfragen gewartet. **Poll-Feld**: So "
      + "lange will es laut eigener Angabe warten. chrony und ntpd fragen anfangs oft und später seltener. "
      + "Windows fragt teils nur einmal pro Woche. Die Achse ist logarithmisch.",
  },
  client_typical_interval: {
    title: "Typischer Abstand",
    text: "Mittlerer Abstand der letzten 16 Anfragen (Median). Kurze Serien unter **4 s**, etwa beim Start von "
      + "ntpd, zählen in der Regel nicht. Unter **8 s** fragt ein Gerät auffällig oft: Meist ist die "
      + "Firmware fehlerhaft, oder die Antworten kommen nicht an.",
  },
  client_version: {
    title: "NTP-Version",
    text: "Protokollversion in der Anfrage. Üblich ist **4**. Windows und ältere Geräte senden **3**. Beides ist "
      + "in Ordnung, der Server antwortet in derselben Version.",
  },
  client_seen: {
    title: "Zuerst und zuletzt gesehen",
    text: "Erste und letzte Anfrage dieses Geräts, 30 Tage gespeichert. **Verstummt** heißt: Es fragt seit dem "
      + "Dreifachen seines üblichen Abstands oder seit über 24 h nicht mehr. Dann ist es aus, nutzt einen "
      + "anderen Zeitserver oder erreicht diesen nicht.",
  },
  client_rdns: {
    title: "Name aus dem DNS",
    text: "Name, den dein DNS zur Adresse kennt, etwa „nas.fritz.box“. Standard **aus**. Eingeschaltet fragt "
      + "ntp-gui nur nach privaten Adressen und nur DNS-Server mit privater Adresse. So erfährt niemand "
      + "außerhalb deines Netzes davon. Wurde nicht gefragt, steht der Grund unter der Gerätetabelle.",
  },
  client_mac: {
    title: "MAC-Adresse und Hersteller",
    text: "Hardware-Adresse des Geräts. Sie ist nur sichtbar, wenn es im **selben Netz** steht. Den Hersteller "
      + "liest ntp-gui aus einer OUI-Liste im Image oder unter `/config/oui.txt`. **Zufällige MAC**: Handys und "
      + "Windows wechseln sie im WLAN, dann fehlt der Hersteller. Im Diagnosepaket steht die MAC-Adresse nie, "
      + "in der Sicherung kann sie stehen.",
  },
  client_vlan: {
    title: "VLAN",
    text: "VLAN-Nummer der Anfrage. Meist leer, weil der Kernel sie vorher entfernt oder dein Netz keine VLANs "
      + "nutzt.",
  },
  client_software: {
    title: "Vermutete Client-Software",
    text: "Eine **Vermutung**, kein Beweis. ntp-gui schließt sie aus NTP-Version, Abstand und Aufbau der "
      + "Anfragen, Hersteller und Name. Viele Geräte nutzen dieselbe Bibliothek. Stehen zwei Kandidaten mit "
      + "„möglich“ da, lassen sie sich nicht unterscheiden.",
  },
  client_meta: {
    title: "Eigener Name und Notiz",
    text: "Gib dem Gerät einen Namen, den du wiedererkennst, etwa „Drucker Büro“. **Benachrichtigungen** nennen "
      + "diesen Namen. Die LAN-Adresse steht dort nur mit dem Schalter „LAN-Adressen in Nachrichten“. Im "
      + "**Diagnosepaket** werden Name und Adresse ersetzt, Notizen fehlen ganz. Ändern unter **Verwalten**.",
  },
  client_probe: {
    title: "Aktiv nachmessen",
    text: "Schickt **eine** NTP-Anfrage an das Gerät. Router und NAS antworten oft, dann siehst du ihre Uhr samt "
      + "Laufzeit. Die meisten anderen Geräte antworten **nicht**, das ist normal. Möglich ist das nur bei "
      + "privaten Adressen, je Gerät höchstens alle 30 s. Bei IPv6-Adressen mit **fe80::** geht es nicht.",
  },
  clients_overview: {
    title: "Netzüberblick",
    text: "Alle Geräte auf einen Blick: wie weit ihre Uhren abweichen, welche verstummt sind und welche "
      + "auffällig oft fragen. Ein Klick öffnet die Details.",
  },
  clients_histogram: {
    title: "Wie falsch gehen die Uhren?",
    text: "Zählt die messbaren Geräte nach ihrer Abweichung. Unter **10 ms** ist sehr gut. Ab **0,1 s** fällt es "
      + "bei Logs und Videos auf, ab **1 s** stimmt etwas nicht. **Falsche Uhr** heißt: mehr als ein Tag "
      + "daneben. Geräte ohne Anfrage seit 24 h zählen nicht mit.",
  },
  clients_worst: {
    title: "Größte Abweichung",
    text: "Die fünf messbaren Geräte, deren Uhren gerade am weitesten abweichen.",
  },
  clients_silent: {
    title: "Verstummt",
    text: "Diese Geräte fragen nicht mehr: seit dem **Dreifachen ihres üblichen Abstands** (mindestens 2 min) "
      + "oder seit über **24 h**. Sie sind aus, nutzen einen anderen Zeitserver oder kommen nicht durch, "
      + "etwa wegen der Firewall.",
  },
  clients_chatty: {
    title: "Fragt auffällig oft",
    text: "Diese Geräte fragen öfter als alle **8 s**. Normal sind 64 s bis mehrere Stunden. Oft kommen die "
      + "Antworten nicht an, oder die Firmware ist fehlerhaft. Auch mehrere Geräte hinter einer Adresse "
      + "(NAT) sehen so aus.",
  },
  clients_alarm: {
    title: "Alarm bei falscher Client-Uhr",
    text: "Meldet ein messbares Gerät, dessen Uhr zweimal hintereinander über der Schwelle liegt. „Wieder im "
      + "Rahmen“ folgt erst unter der halben Schwelle. So meldet sich ein Gerät an der Grenze nicht ständig.",
  },

  // --- Clients 3 (1.5): Uhrgüte, Regeln, Gruppen, NTS, Steckbrief ------------------
  client_quality: {
    title: "Uhrgüte",
    text: "Note von 0 bis 100: So gut hält das Gerät seine Uhr. Ab 85 „sehr gut“, ab 70 „gut“, ab 50 „mäßig“, "
      + "darunter „schlecht“. Grundlage sind die letzten 32 Messungen, mindestens 4. Geräte, die ihre Zeit "
      + "verschleiern, bekommen keine Note. Das ist kein Mangel.",
  },
  client_quality_parts: {
    title: "So entsteht die Uhrgüte",
    text: "**Abweichung** bringt bis zu 35 Punkte, voll unter 1 ms. **Stabilität** (Streuung) bringt bis zu 25, "
      + "voll unter 0,5 ms. **Regelmäßigkeit** der Anfragen bringt bis zu 20, voll unter 10 % Schwankung. "
      + "**Messbarkeit** bringt bis zu 20, je nach Anteil der Anfragen mit echter Uhrzeit. WLAN erhöht die "
      + "Streuung.",
  },
  client_drift: {
    title: "Gangabweichung (ppm)",
    text: "So schnell läuft die Uhr des Geräts weg: 1 ppm sind etwa 86 ms pro Tag. Positiv heißt: Sie läuft zu "
      + "schnell. „**höchstens** … ppm“: Ein fester Versatz lässt sich nicht abtrennen, der echte Wert kann "
      + "kleiner sein. „fester Versatz“ steht statt Werten über 200 ppm. Das ± ist die Unsicherheit.",
  },
  client_rules: {
    title: "Eigene Grenzen für ein Gerät",
    text: "Unter **Verwalten → Eigene Grenzen** legst du fest, wann ntp-gui meldet: wenn das Gerät nicht mehr "
      + "fragt oder seine Uhr zu weit abweicht. Dort schaltest du es auch stumm. Die Meldungen gehen an deine "
      + "Benachrichtigungskanäle.",
  },
  client_rule_silent: {
    title: "Melden, wenn es verstummt",
    text: "Meldet **einmal**, wenn das Gerät länger als die eingestellten Stunden nicht fragt. Fragt es wieder, "
      + "folgt eine zweite Meldung. Gut für Kamera, NAS oder Zeiterfassung. Wähle die Stunden großzügig, "
      + "viele Geräte fragen nur einmal am Tag. Nach einem Neustart des Containers beginnt die Zeit neu.",
  },
  client_rule_offset: {
    title: "Eigene Alarm-Schwelle",
    text: "Ersetzt für dieses Gerät die allgemeine Schwelle aus **Einstellungen → LAN-Server**. "
      + "Gemeldet wird, wenn die Uhr zweimal hintereinander und mindestens so viele Minuten darüber liegt. "
      + "„Wieder im Rahmen“ folgt unter der halben Schwelle. Beispiel: 50 ms für eine Zeiterfassung, 2000 ms "
      + "für eine Kamera.",
  },
  client_rule_mute: {
    title: "Stumm",
    text: "Meldungen zu diesem Gerät stehen nur noch im Ereignisprotokoll. Eine Benachrichtigung kommt nicht. "
      + "Gut für Geräte, deren falsche Uhr du kennst und nicht ändern kannst.",
  },
  client_rule_expect: {
    title: "Erwartete Client-Software",
    text: "Trag ein, was auf dem Gerät läuft, wenn du es weißt. Das ersetzt die Vermutung. Passt das Verhalten "
      + "deutlich nicht dazu, erscheint ein Hinweis. Dann wurde das Gerät vielleicht getauscht oder hat eine "
      + "andere Adresse.",
  },
  client_group: {
    title: "Gruppe",
    text: "Die Gruppe, deren Netz diese Adresse enthält. Passen mehrere, gilt das kleinste Netz. Gruppen legst "
      + "du auf der Clients-Seite unter „Gruppen und Netze“ an.",
  },
  client_nts: {
    title: "NTS für Clients",
    text: "NTS schützt die Zeit vor Fälschung. Dafür muss unter **Einstellungen → Quellen** „NTS-Server "
      + "für das LAN anbieten“ an sein. chrony ab 4.0 und NTPsec können NTS. Windows, systemd-timesyncd, "
      + "Apple und die meisten IoT-Geräte können es nicht. NTS-Clients sind meist „nicht messbar“, das ist "
      + "in Ordnung.",
  },
  client_pass: {
    title: "Steckbrief",
    text: "Alles Wichtige zu einem Gerät auf einer Seite zum Drucken: Name, Software, Abweichung, Uhrgüte und "
      + "eine **Empfehlung** mit passendem Befehl. „Als PDF speichern“ geht im Druckdialog. Zum Weitergeben "
      + "nimm die **gefilterte Kopie**.",
  },
  client_pass_share: {
    title: "Gefilterte Kopie des Steckbriefs",
    text: "Der Steckbrief als Text ohne private Angaben. Adressen und eigene Namen werden durch Platzhalter wie "
      + "client-01 ersetzt. Notiz und MAC-Adresse fehlen. ntp-gui verschickt nichts, du kopierst den Text "
      + "selbst. Bleibt etwas Privates übrig, gibt es keine Kopie.",
  },
  client_pass_values: {
    title: "Werte im Steckbrief",
    text: "**Median**: der mittlere Wert der letzten 7 Tage. **P95**: 95 % der Messungen weichen höchstens so "
      + "weit ab. Der **30-Tage-Median** stammt aus gespeicherten Stundenwerten.",
  },
  clients_groups: {
    title: "Gruppen und Netze",
    text: "Fasst Geräte nach Netz zusammen, etwa „Kameras = 192.168.1.0/24“. Je Gruppe siehst du Zahl der "
      + "Geräte, Median-Abweichung und Anteil unter 10 ms. Fragt 24 h lang kein Gerät einer Gruppe, "
      + "erscheint ein Hinweis. Oft fehlt dort DHCP-Option 42. Beim Export werden die Gruppennamen ersetzt.",
  },
  clients_group_by: {
    title: "Nach Gruppe, VLAN oder Software",
    text: "**Gruppe**: nach deinen Netzen. **VLAN**: nach der VLAN-Nummer im Paket, die oft fehlt. **Software**: "
      + "nach der erwarteten Software, sonst nach der Vermutung.",
  },
  clients_group_stats: {
    title: "Werte je Gruppe",
    text: "**Geräte**: alle bekannten, dahinter die in den letzten 24 h aktiven. **Messbar**: Geräte mit echter "
      + "Uhrzeit in der Anfrage. **Median**: mittlere Abweichung ohne Vorzeichen. **Anteil gut**: messbare "
      + "Geräte unter 10 ms. **Uhrgüte**: Median aller bewerteten Geräte.",
  },
  clients_group_suggest: {
    title: "Vorschläge für Gruppen",
    text: "Netze mit Geräten, die noch zu keiner Gruppe gehören. Ein Klick übernimmt das Netz ins Formular, den "
      + "Namen wählst du selbst.",
  },
  clients_worst_clocks: {
    title: "Schlechteste Uhren im Haus",
    text: "Geräte mit der niedrigsten Uhrgüte (0–100), dazu ihre Gangabweichung in ppm. Hier lohnt sich ein "
      + "Blick zuerst. Geräte ohne Note fehlen.",
  },
  clients_new_device: {
    title: "Neues Gerät melden",
    text: "Meldet Geräte, die zum ersten Mal nach der Zeit fragen. So fallen unbekannte Geräte im Netz auf. Die "
      + "ersten **24 Stunden** lernt ntp-gui nur. Danach kommen höchstens 5 Meldungen pro Stunde, der Rest "
      + "zusammengefasst. IPv6-Geräte ohne erkennbare MAC-Adresse zählen nicht.",
  },
  // --- Eigene Geräte (1.16) ----------------------------------------------------
  own_devices: {
    title: "Eigene Geräte prüfen",
    text: "ntp-gui fragt bis zu 64 Geräte in deinem Netz von selbst nach ihrer Uhrzeit, **ohne Software auf dem "
      + "Gerät**. Standard **aus**. Viele Handys und Kameras antworten nicht. Meldungen nennen nur ein Kürzel wie "
      + "`d1`, die Suche findet das Gerät dazu. Ausschalten löscht Kürzel und Verlauf. Prüfungen fehlen in der "
      + "Sicherung.",
  },
  own_devices_kind: {
    title: "Prüfen über",
    text: "**NTP-Server** (Router, NAS): eine NTP-Anfrage, höchstens alle **64 s**. **Linux mit chrony**: liest "
      + "den Zustand von chronyd, höchstens alle **5 min**. Dafür muss das Gerät Abfragen erlauben, ntp-gui "
      + "zeigt die nötigen Zeilen. Achtung: Auf 127.0.0.1 antwortet chronyd danach nicht mehr. Andere Rechner "
      + "können chronyd nur abfragen, nicht verstellen.",
  },
  own_devices_net: {
    title: "Nur Geräte im eigenen Netz",
    text: "Erlaubt sind private Adressen und VPN-Adressen wie die von Tailscale. **Öffentliche Adressen** und "
      + "169.254.x.x lehnt ntp-gui ab. Den eigenen Rechner prüft es nur mit `OUTBOUND_TARGETS=loopback`. "
      + "Zeigt ein Name nach draußen, wird nichts gesendet.",
  },
  own_devices_offset: {
    title: "Abweichung eines eigenen Geräts",
    text: "**NTP-Server**: Abstand seiner Uhr zu ntp-gui, positiv heißt, sie geht vor. **chrony**: Abstand zur "
      + "eigenen Quelle, wie das Gerät ihn meldet. Über der **Toleranz** (Standard 10 ms) gilt das "
      + "Gerät als auffällig. Nach zwei Prüfungen in Folge kommt eine Meldung.",
  },
  own_devices_follow: {
    title: "Folgt das Gerät ntp-gui?",
    text: "Zeigt, ob das Gerät seine Zeit von diesem oder einem deiner anderen Server holt. Ist „Soll diesem "
      + "Server folgen“ an, meldet ntp-gui eine andere Quelle. Im Docker-Bridge-Netz trag dafür die **Adresse dieses "
      + "Servers** ein. Ohne sie erkennt ntp-gui „folgt nicht“ dort nie.",
  },
  notify_lan_addresses: {
    title: "LAN-Adressen in Nachrichten",
    text: "Nennt in Benachrichtigungen neben dem Gerätenamen auch die private Adresse, etwa „NAS "
      + "(192.168.1.20)“. Standard **aus**, denn Nachrichten laufen oft über fremde Dienste und verraten "
      + "dort den Aufbau deines Netzes. MAC-Adressen und öffentliche Adressen werden nie gesendet.",
  },
  client_score: {
    title: "Güte (Spalte)",
    text: "Uhrgüte des Geräts von 0 bis 100. „–“ heißt: Das Gerät sendet keine echte Uhrzeit, oder es gibt noch "
      + "zu wenige Messungen.",
  },

  // --- Zeitserver erzwingen ----------------------------------------------------
  enforce: {
    title: "Zeitserver erzwingen",
    text: "Viele Geräte ignorieren den Zeitserver aus DHCP und fragen feste Namen wie `time.windows.com`. Mit "
      + "einer **DNS-Umschreibung** oder **Firewall-Umleitung** landen diese Anfragen bei ntp-gui. Dann "
      + "haben alle dieselbe Zeit, auch wenn das Internet ausfällt.",
  },
  enforce_dns: {
    title: "DNS-Umschreibung",
    text: "Dein DNS-Server, etwa Pi-hole oder AdGuard Home, nennt für bekannte Zeitserver die Adresse von "
      + "ntp-gui. Das wirkt nur bei Geräten, die **Namen** fragen und **deinen** DNS nutzen. Nimm ntp-gui "
      + "selbst davon aus, sonst fragt es sich selbst. IPv6-Anfragen (AAAA) beantworte leer, sonst weichen "
      + "Geräte darüber aus.",
  },
  enforce_nat: {
    title: "Firewall-Umleitung (DNAT)",
    text: "Der Router schickt alle NTP-Pakete (UDP-Port 123) ins Internet stattdessen an ntp-gui. Das wirkt auch "
      + "bei Geräten mit fester IP-Adresse. Trag unbedingt eine **Ausnahme für ntp-gui** ein, sonst fragt es "
      + "sich selbst. Stehen Geräte und ntp-gui im selben Netz, lies „Hairpin-Problem“.",
  },
  enforce_hairpin: {
    title: "Hairpin-Problem",
    text: "Stehen Gerät und ntp-gui im **selben Netz**, antwortet ntp-gui direkt am Router vorbei. Das Gerät "
      + "erwartet aber eine andere Adresse und verwirft die Antwort. Abhilfe: Der Router setzt seine eigene "
      + "Adresse als Absender ein (**Masquerade**). ntp-gui sieht dann nur den Router. Sauberer ist ein "
      + "eigenes VLAN für ntp-gui.",
  },
  enforce_nts: {
    title: "NTS-Server nie umschreiben",
    text: "NTS prüft per Zertifikat, dass wirklich der gewählte Server antwortet, etwa `time.cloudflare.com`. "
      + "Leitest du ihn um, bekommt das Gerät **gar keine** Zeit mehr. Als Quellen für ntp-gui eignen sich "
      + "diese Namen gut, weil sie nie umgeleitet werden.",
  },
  enforce_not_ntp: {
    title: "Geräte ohne NTP",
    text: "Manche Geräte holen die Zeit per HTTPS vom Hersteller, etwa Fernseher von Samsung und LG. Eine "
      + "Umleitung würde ihre Uhr nur stören. Darum fehlen diese Namen in der Liste.",
  },
  enforce_hostnames: {
    title: "Umgeleitete Namen",
    text: "Zeitserver-Namen, die die Anleitungen umleiten: von Windows, Apple, Google, Linux, Routern und "
      + "anderen. Eigene Namen ergänzt du in den Einstellungen unter „Weitere Namen für ‚Zeitserver "
      + "erzwingen‘“.",
  },
  enforce_check: {
    title: "Prüfen",
    text: "Testet von diesem Server aus, wohin bekannte Zeitserver-Namen zeigen und wer antwortet. Dabei gehen "
      + "nur normale NTP- und DNS-Anfragen hinaus, höchstens alle 30 s. Ob deine Firewall Geräte umleitet, "
      + "zeigt nur der Selbsttest auf einem Gerät.",
  },
  // --- Fehlersuche „Mein Gerät bekommt keine Zeit“ (1.11) ----------------------
  troubleshoot: {
    title: "Mein Gerät bekommt keine Zeit",
    text: "Gib die **IP-Adresse** des Geräts ein. ntp-gui prüft erlaubte Netze, NTP-Port, eigene Zeit, "
      + "eingegangene Anfragen, die Begrenzung und die Uhr des Geräts. Du bekommst einen Befund mit dem "
      + "nächsten Schritt. Ins Netz geht dabei nichts.",
  },
  troubleshoot_verdict: {
    title: "Befund",
    text: "Nennt das erste gefundene **Problem**, sonst den ersten **Hinweis**. Darunter steht die ganze "
      + "Prüfliste. Im Docker-Bridge-Netz sehen oft alle Geräte gleich aus, dann hilft `network_mode: host`.",
  },
  // --- Ausgabe vom Gerät prüfen (1.16) -------------------------------------------
  output_check: {
    title: "Ausgabe vom Gerät prüfen",
    text: "Führ auf dem Gerät einen Befehl aus und füg die Ausgabe hier ein. Windows: `w32tm /query /status`. "
      + "systemd: `timedatectl timesync-status`. chrony: `chronyc -n sources`. ntpd: `ntpq -pn`. ntp-gui "
      + "zeigt, wen das Gerät fragt. Der Text (höchstens 32 KB) wird weder gespeichert noch weitergegeben.",
  },
  output_check_verdict: {
    title: "Befund zur Ausgabe",
    text: "Sagt, ob das Gerät ntp-gui folgt, und nennt den nächsten Schritt. Erkennt die Prüfung diesen Server "
      + "nicht, trag seine IP unter **Geräte → ⚙** als **Adresse dieses Servers** ein. `timedatectl status` "
      + "nennt keinen Server, nimm dafür `timedatectl timesync-status`. Die passenden Einstellungen baut "
      + "**Gerät einrichten**.",
  },
  enforce_verdict: {
    title: "Ergebnis der Prüfung",
    text: "**DNS-Umschreibung wirkt** oder **Antwortet wie dieser Server**: Der Name führt zu ntp-gui. **Nicht "
      + "umgeschrieben**: Der echte Server antwortet. **Keine Antwort**: NTP nach außen ist gesperrt. "
      + "**Schleife**: ntp-gui fragt sich selbst. Trag dann sofort die Ausnahme für ntp-gui ein.",
  },
  enforce_upstream: {
    title: "Eigene Quellen im Test",
    text: "Zeigt für jede Zeitquelle von ntp-gui, welcher **DNS-Server** den Namen aufgelöst hat und wer "
      + "antwortet. Ein fremder Server ist richtig. Antwortet ntp-gui selbst, fehlt die Ausnahme in der "
      + "DNS-Umschreibung oder Firewall. ntp-gui überwacht das auch laufend und meldet eine Schleife als "
      + "kritisch.",
  },
  // --- Client-Konfigurator (1.16) ---------------------------------------------
  client_config: {
    title: "Gerät einrichten",
    text: "Baut fertige Einstellungen für **chrony**, **systemd-timesyncd**, **Windows**, **cloud-init**, "
      + "**Ansible** und **DHCP**. Zu jedem Format gibt es einen Befehl zum Prüfen. ntp-gui erzeugt nur Text "
      + "und verbindet sich mit keinem Gerät.",
  },
  client_config_servers: {
    title: "Server",
    text: "Diese Zeitserver soll das Gerät fragen: **dieser Server**, deine anderen aus **Meine "
      + "Server** oder frei eingetragene. Möglich sind höchstens 8 IP-Adressen oder Hostnamen. DHCP kann nur "
      + "Adressen verteilen, Namen fehlen dort.",
  },
  client_config_shared: {
    title: "Gemeinsame Adresse",
    text: "Ein Name oder eine virtuelle IP, hinter der mehrere Server stehen, etwa mit keepalived. chrony fragt "
      + "einen Namen als **pool** und nutzt mehrere Adressen dahinter. Die anderen Formate setzen sie an die "
      + "erste Stelle.",
  },
  client_config_nts: {
    title: "NTS im Konfigurator",
    text: "Schaltet geschützte Zeit ein, nur für chrony. Dafür muss dieser Server NTS anbieten. Trag den Namen "
      + "aus dem Zertifikat ein, nicht die IP. Nutzt der Server eine eigene Zertifizierungsstelle, "
      + "braucht das Gerät deren Datei (`ntstrustedcerts`). Windows und systemd-timesyncd können kein NTS.",
  },
  client_config_poll: {
    title: "Abfrageintervall",
    text: "So oft fragt das Gerät, als Zweierpotenz: 6 heißt alle 64 s, 10 alle 1024 s (gut 17 min). **Standard "
      + "des Geräts** passt fast immer. Kürzere Abstände sind im LAN unbedenklich, bei hunderten Geräten "
      + "aber unnötig.",
  },
  client_config_fallback: {
    title: "Ersatzquelle",
    text: "Ein Server für den Notfall, etwa pool.ntp.org. chrony und Windows nutzen ihn erst, wenn deine Server "
      + "ausfallen. Bei timesyncd steht er als letzter in der Liste. cloud-init und DHCP kennen keinen "
      + "Vorrang, dort fehlt er.",
  },
  client_config_seen: {
    title: "Hat es geklappt?",
    text: "Das Gerät erscheint hier, sobald es diesen Server fragt. ntp-gui sendet dafür nichts. „Neu seit dem "
      + "Öffnen“ zeigt Adressen, die seit dem Öffnen dieser Seite dazugekommen sind. Hinter NAT steht dort "
      + "die Adresse des Routers.",
  },
  enforce_selftest: {
    title: "Selbsttest auf einem Gerät",
    text: "Frag auf einem Gerät im LAN einen **öffentlichen** Zeitserver ab. Stimmen Stratum und Referenz-ID mit "
      + "diesem Server überein, wirkt die Umleitung. Die DNS-Umschreibung testest du mit dem **Namen**, die "
      + "Firewall nur mit der **IP-Adresse**. Keine Antwort, aber das Gerät steht in der Client-Liste? Dann "
      + "ist es das Hairpin-Problem.",
  },
};

export const HELP_GROUP_CLIENTS = {
  id: "client-uhren",
  title: "Zeitserver erzwingen und Client-Uhren",
  keys: [
    "clientmon", "clientmon_status", "client_offset", "client_state", "client_measurable",
    "clients_overview", "clients_histogram", "clients_worst", "clients_silent", "clients_chatty", "clients_alarm",
    "client_detail", "client_offset_chart", "client_interval_chart", "client_typical_interval", "client_version",
    "client_seen", "client_rdns", "client_mac", "client_vlan", "client_software", "client_meta", "client_probe",
    "client_quality", "client_quality_parts", "client_drift", "client_score", "clients_worst_clocks",
    "client_rules", "client_rule_silent", "client_rule_offset", "client_rule_mute", "client_rule_expect",
    "client_group", "clients_groups", "clients_group_by", "clients_group_stats", "clients_group_suggest",
    "client_nts", "client_pass", "client_pass_share", "client_pass_values", "clients_new_device", "notify_lan_addresses",
    "own_devices", "own_devices_kind", "own_devices_net", "own_devices_offset", "own_devices_follow",
    "troubleshoot", "troubleshoot_verdict", "output_check", "output_check_verdict",
    "client_config", "client_config_servers", "client_config_shared", "client_config_nts", "client_config_poll",
    "client_config_fallback", "client_config_seen",
    "enforce", "enforce_dns", "enforce_nat", "enforce_hairpin", "enforce_nts", "enforce_not_ntp",
    "enforce_hostnames", "enforce_check", "enforce_verdict", "enforce_upstream", "enforce_selftest",
  ],
};
