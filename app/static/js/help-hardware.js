// Erklärungen zum Hardware-Check, zu den GPS-Fakten und zu den PTP-Details.
// Wird in help.js in HELP übernommen; die Schlüssel stehen gesammelt in
// HELP_GROUP_HARDWARE, damit sie auf der Hilfe-Seite erscheinen.
export const HELP_HARDWARE = {
  // --- Hardware-Check allgemein ---------------------------------------------
  hw_check: {
    title: "Hardware-Check",
    text: "Zeigt, was ntp-gui auf **genau diesem Gerät** kann, was eine Änderung braucht und was nicht geht. Die "
      + "Prüfung liest nur und ändert nichts. Sie läuft auch, wenn GPS oder PTP ausgeschaltet sind.",
  },
  hw_platform: {
    title: "Plattform",
    text: "Gerät, Container und Netzwerkmodus, auf denen ntp-gui läuft. In **Docker Desktop** und **WSL2** "
      + "steckt der Container in einer kleinen VM. USB, PPS und PTP sind dort praktisch nicht nutzbar, und "
      + "„Uhr stellen“ betrifft nur diese VM.",
  },
  hw_board: {
    title: "Board / Modell",
    text: "Modell des Geräts. **Pi 5, CM4 und CM5** haben an der eingebauten Netzwerkbuchse Hardware-PTP, der "
      + "**Pi 4** nicht. Maßgeblich ist, was `ethtool -T` meldet.",
  },
  hw_arch: {
    title: "Architektur",
    text: "Bauart des Prozessors, etwa `x86_64` (PC) oder `aarch64` (Raspberry Pi mit 64 Bit). Das Image gibt es "
      + "für beide.",
  },
  hw_storage: {
    title: "Speicher",
    text: "Freier Platz dort, wo ntp-gui Verlauf und Einstellungen ablegt. ntp-gui warnt, bevor er voll ist. "
      + "„nur lesbar“ heißt oft: Die SD-Karte ist defekt. Lade dann sofort eine Sicherung herunter.",
  },
  hw_hypervisor: {
    title: "Virtualisierung",
    text: "Zeigt, ob das System in einer VM läuft. Netzwerkkarten sind dort meist nachgebildet und können kein "
      + "Hardware-PTP. Das geht nur mit **PCI-Passthrough**. Einen GPS-Stick musst du per USB an die VM "
      + "durchreichen.",
  },
  hw_container: {
    title: "Container",
    text: "Zeigt, ob ntp-gui in Docker oder Podman läuft. Ein Container sieht auch Hardware des Hosts, die er "
      + "nicht nutzen darf. Darum unterscheidet der Check „am Host vorhanden“ und „im Container nutzbar“.",
  },
  hw_matrix: {
    title: "Was diese Hardware kann",
    text: "Je Funktion eine Zeile: **geht**, **geht mit Änderung** (die Änderung steht darunter), "
      + "**eingeschränkt** oder **geht nicht**. „aktiv“ heißt: Die Funktion ist gerade eingeschaltet. "
      + "Probleme dort betreffen also den laufenden Betrieb.",
  },
  hw_fix: {
    title: "Nötige Änderung",
    text: "Fertige Zeilen für `docker-compose.yml`, `.env` oder die Boot-Konfiguration. Nach einer Änderung an "
      + "der Compose-Datei führ `docker compose up -d` aus. Ein einfacher Neustart übernimmt neue Geräte und "
      + "Rechte nicht.",
  },
  hw_accuracy: {
    title: "Erreichbare Genauigkeit",
    text: "Grobe Richtwerte. Entscheidend ist, wie der Sekundentakt in den Rechner kommt: nur Text "
      + "(Millisekunden), Impuls über USB (~1 ms), über eine serielle Schnittstelle (wenige µs) oder über "
      + "GPIO (~1 µs).",
  },
  hw_ntp_server: {
    title: "NTP-Server",
    text: "chronyd beantwortet Zeitanfragen auf UDP-Port 123, das geht fast immer. Im Docker-**Bridge-Netz** "
      + "erscheinen Clients nur mit der Docker-Adresse. Echte Adressen siehst du mit `network_mode: host`.",
  },
  hw_clock_control: {
    title: "Uhr stellen",
    text: "Damit chrony die Uhr stellen darf, braucht der Container `cap_add: [SYS_TIME]`. Sonst misst und "
      + "verteilt chrony nur. Es ist die Uhr des **Hosts**. Dort darf kein zweiter Zeitdienst laufen, sonst "
      + "stellen zwei Dienste dieselbe Uhr.",
  },
  hw_nts: {
    title: "NTS auf dieser Hardware",
    text: "NTS prüft Zertifikate, dafür muss die Uhr beim Start ungefähr stimmen. Geräte **ohne Echtzeituhr**, "
      + "etwa der Pi 4, starten nach einem Stromausfall mit alter Zeit. Lass dort „Zertifikatszeit beim "
      + "Start nicht prüfen“ eingeschaltet, sonst startet NTS nie.",
  },
  hw_gps_usb: {
    title: "USB-GPS (Millisekunden)",
    text: "Ein Empfänger, der nur Text (NMEA) liefert. Nach der Kalibrierung ist er auf **1–10 ms** genau, auch "
      + "ohne Internet. Das Gerät, etwa `/dev/ttyACM0`, muss im Container sein. Am Host darf kein anderes "
      + "Programm den Port belegen.",
  },
  hw_gps_pps: {
    title: "GPS + PPS (Mikrosekunden)",
    text: "Der Sekundenimpuls (PPS) markiert den Beginn der Sekunde auf Mikrosekunden genau. Er braucht eine "
      + "eigene Leitung: einen GPIO-Pin am Raspberry Pi, DCD an einer seriellen Schnittstelle oder eine "
      + "Timecard. Gewöhnliche USB-Sticks haben das nicht.",
  },
  hw_ptp_hw: {
    title: "PTP mit Hardware-Zeitstempeln",
    text: "Die Netzwerkkarte setzt die Zeitstempel selbst und hat eine eigene Uhr (`/dev/ptpN`). Nur so wird PTP "
      + "auf Nanosekunden bis wenige Mikrosekunden genau. Der Container braucht `network_mode: host`, "
      + "`NET_ADMIN` und das PTP-Gerät.",
  },
  hw_ptp_sw: {
    title: "PTP mit Software-Zeitstempeln",
    text: "Geht mit fast jeder Netzwerkkarte im Host-Netz. Es ist aber **nicht genauer als gutes NTP**. Sinnvoll "
      + "nur für Geräte, die ausschließlich PTP können.",
  },
  hw_ptp_to_ntp: {
    title: "PTP → NTP (Brücke)",
    text: "Übernimmt die Zeit eines vorhandenen PTP-Grandmasters und verteilt sie per NTP an alle anderen "
      + "Geräte. Nötig sind Hardware-PTP, die Rolle Slave und `PHC_REFCLOCK=/dev/ptp0`.",
  },
  hw_gps_to_ptp: {
    title: "GPS → PTP (Grandmaster)",
    text: "Verteilt die GPS-Zeit per PTP. chrony stellt die Systemuhr, phc2sys überträgt sie auf die "
      + "Netzwerkkarte (`PHC2SYS_ENABLE=true`), ptp4l verteilt sie. Sinnvoll nur mit **PPS**, denn USB-GPS "
      + "allein ist nur auf Millisekunden genau.",
  },
  hw_warnings: {
    title: "Auffälligkeiten",
    text: "Funde, die zu keiner einzelnen Funktion gehören, etwa widersprüchliche Einstellungen. Der Betrieb "
      + "läuft meist weiter, prüf sie trotzdem.",
  },
  hw_refresh: {
    title: "Neu prüfen",
    text: "Liest alles sofort neu, etwa nach dem Einstecken eines Empfängers. Sonst gilt das Ergebnis etwa 30 "
      + "Sekunden. Die Prüfung dauert gut eine Sekunde, weil sie PPS-Impulse zählt.",
  },

  // --- GPS-Empfänger ----------------------------------------------------------
  hw_receiver: {
    title: "GPS-Empfänger",
    text: "Alle seriellen Geräte, die ein GPS sein können. Für die Genauigkeit zählt vor allem der Anschluss: "
      + "Unter eine Millisekunde geht es nur mit eigener PPS-Leitung.",
  },
  hw_verdict: {
    title: "Urteil",
    text: "Was dein Empfänger kann, wie genau er wird und was du für mehr Genauigkeit brauchst.",
  },
  hw_interface: {
    title: "Schnittstelle",
    text: "Anschluss des Empfängers. **USB (CDC-ACM)**: Sticks wie der VK-162, kein PPS möglich. "
      + "**USB-Seriell**: PPS nur, wenn das Board ihn auf DCD legt. **UART**: echte serielle Schnittstelle, "
      + "etwa ein GPS-HAT am Pi.",
  },
  hw_tty_driver: {
    title: "Kernel-Treiber",
    text: "Treiber der seriellen Schnittstelle, etwa `cdc_acm`, `ftdi_sio` oder `uart-pl011` (Pi). Daran erkennt "
      + "der Check, ob PPS möglich ist.",
  },
  hw_device_path: {
    title: "Gerät",
    text: "Name des Empfängers im System. `/dev/ttyACM0` kann sich beim Umstecken ändern, nimm besser den "
      + "stabilen Pfad.",
  },
  hw_stable_path: {
    title: "Stabiler Pfad",
    text: "`/dev/serial/by-id/…` bleibt gleich, egal an welchem USB-Port der Empfänger steckt. Trag ihn bei "
      + "`GPS_DEVICE` ein. Sichtbar ist er nur, wenn `/dev` des Hosts im Container eingehängt ist.",
  },
  hw_usb_id: {
    title: "USB-Kennung",
    text: "Hersteller- und Produktnummer, etwa `1546:01a7` für einen Stick mit u-blox 7. Dahinter steht die "
      + "USB-Geschwindigkeit. Sie begrenzt, wie genau PPS über USB ist.",
  },
  hw_gpsd_driver: {
    title: "gpsd-Erkennung",
    text: "Was gpsd über den Empfänger weiß: Treiber, Chip und bei u-blox ab Generation 8 das genaue Modul. Ein "
      + "**T** am Ende (LEA-M8T, ZED-F9T) steht für ein **Timing-Modul**, ideal für PPS.",
  },
  hw_gpsd_activated: {
    title: "Von gpsd geöffnet",
    text: "„ja“: gpsd liest Daten vom Empfänger. „nein“: Meist belegt am Host ein anderes Programm den Port, "
      + "oder dem Container fehlt die Freigabe für das Gerät.",
  },
  hw_presence: {
    title: "Am Host / im Container",
    text: "**Am Host**: Der Kernel kennt das Gerät. **Im Container**: Es ist dort sichtbar. **Nutzbar**: Es "
      + "lässt sich öffnen. Fehlt es im Container, ergänze in der Compose-Datei `devices: - /dev/X:/dev/X`. "
      + "Ist es sichtbar, aber nicht nutzbar, fehlt eine Zeile unter `device_cgroup_rules`.",
  },
  hw_pps_path: {
    title: "PPS-Weg",
    text: "Weg des Sekundenimpulses in den Rechner. **Kein PPS**: nur Text. **DCD über USB**: ~1 ms. **DCD am "
      + "UART**: wenige µs. **GPIO**: ~1 µs. **GPIO möglich**: Es fehlt noch `dtoverlay=pps-gpio,gpiopin=18` "
      + "in `/boot/firmware/config.txt`.",
  },
  hw_ladder: {
    title: "Genauigkeitsstufen",
    text: "Nach rechts wird es genauer: **NMEA** (~10 ms), **USB-DCD** (~1 ms), **UART-DCD** (~5 µs), **GPIO** "
      + "(~1 µs) und **PTP-Hardware** (unter 1 µs). ▲ zeigt deinen Empfänger jetzt, ◇ was mit dieser "
      + "Hardware möglich ist.",
  },
  hw_gpsd_pps: {
    title: "PPS über gpsd",
    text: "Zeigt, ob gpsd selbst Sekundenimpulse sieht. Bei PPS über GPIO liest chrony `/dev/pps0` direkt. Dann "
      + "meldet gpsd keine Impulse, das ist richtig so.",
  },
  hw_toff: {
    title: "NMEA-Verspätung",
    text: "So viel später als der Sekundenbeginn trifft die Zeitangabe des Empfängers ein. Bei USB sind 20–150 "
      + "ms normal. Die GPS-Kalibrierung gleicht das als Offset aus.",
  },

  // --- PPS --------------------------------------------------------------------
  hw_pps_sources: {
    title: "PPS-Quellen",
    text: "Alle Geräte, die Sekundenimpulse liefern können. Die Prüfung zählt gut eine Sekunde lang, ob wirklich "
      + "Impulse kommen.",
  },
  hw_pps_kind: {
    title: "Art der PPS-Quelle",
    text: "**GPIO**: Impuls an einem Pin des Pi. **seriell**: Impuls auf der DCD-Leitung. **Netzwerkkarte**: "
      + "Sekundentakt aus einer PTP-Uhr.",
  },
  hw_pps_state: {
    title: "Impulse",
    text: "**live**: Es kommt etwa ein Impuls pro Sekunde, alles gut. **keine Impulse**: Meist fehlt noch der "
      + "GPS-Fix, oder Pin oder Kabel stimmen nicht. **noch nie**: Seit dem Start kam keiner. Prüf dann "
      + "`gpiopin=` und die Verkabelung.",
  },
  hw_pps_rate: {
    title: "Impulsrate",
    text: "Gemessene Impulse pro Sekunde, richtig ist **1 Hz**. Mehr deutet auf Störungen der Leitung hin, "
      + "weniger auf Aussetzer.",
  },
  hw_pps_phase: {
    title: "Lage zur Sekundengrenze",
    text: "Abstand des letzten Impulses zur vollen Sekunde der Systemuhr. Wenige Mikrosekunden sind normal. Ein "
      + "größerer, gleichbleibender Wert ist ein fester Versatz, etwa durch das Kabel.",
  },
  hw_pps_configured: {
    title: "Eingetragen",
    text: "Zeigt, ob diese Quelle als PPS-Gerät (`GPS_PPS_DEVICE`) eingestellt ist. Liefert sie Impulse und ist "
      + "nicht eingetragen, verschenkst du Genauigkeit.",
  },

  // --- PTP-Uhren und Netzwerkkarten ---------------------------------------------
  hw_ptp_clocks: {
    title: "PTP-Uhren",
    text: "Alle PTP-Uhren (`/dev/ptpN`) im System, meist je Netzwerkkarte eine. Eine Uhr **ohne** Karte ist oft "
      + "die virtuelle Uhr einer VM. Für chrony in der VM ist sie sehr gut, für PTP im Netz unbrauchbar.",
  },
  hw_clock_name: {
    title: "Name der Uhr",
    text: "So nennt der Treiber die Uhr, etwa `gem-ptp-timer` beim Raspberry Pi 5.",
  },
  hw_ptp_kind: {
    title: "Art der Uhr",
    text: "**Netzwerkkarte**: echte Hardware-Uhr für PTP. **VM-Uhr**: nur innerhalb der VM sinnvoll. "
      + "**unbekannt**: Die Karte dazu wurde nicht gefunden, etwa weil der Container nicht im Host-Netz "
      + "läuft.",
  },
  hw_ptp_pins: {
    title: "Pins und externe Zeitstempel",
    text: "Zeigt, ob ein GPS-Impuls direkt an die Netzwerkkarte passt. Das wäre die genaueste Lösung für einen "
      + "Grandmaster. ntp-gui unterstützt es nicht.",
  },
  hw_pps_available: {
    title: "PPS an den Kernel",
    text: "Zeigt, ob die Uhr der Karte einen Sekundentakt an den Kernel geben kann. Nur zur Information.",
  },
  hw_max_adj: {
    title: "Max. Korrektur",
    text: "So stark lässt sich die Uhr der Karte höchstens beschleunigen oder bremsen, in ppb. Übliche Werte ab "
      + "62 500 000 reichen für PTP.",
  },
  hw_nic_class: {
    title: "Eignung für PTP",
    text: "**gut**: Hardware-Zeitstempel und PTP-Uhr, etwa Intel i210, i225, Pi 5 oder CM4. **eingeschränkt**: "
      + "geht mit Schwächen, etwa Intel I219. **keine**: nur Software-Zeitstempel, etwa Realtek, WLAN oder "
      + "Pi 4. **virtuell**: Karte einer VM oder von Docker.",
  },
  hw_passthrough: {
    title: "PCI-Passthrough",
    text: "Eine echte Netzwerkkarte, die direkt an die VM gegeben wurde. Damit geht Hardware-PTP auch in der VM.",
  },

  // --- Rechte und Geräte ---------------------------------------------------------
  hw_caps: {
    title: "Rechte (Capabilities)",
    text: "Linux teilt root-Rechte in einzelne Rechte auf, Docker gibt nur einen Teil davon weiter. `CapEff` "
      + "zeigt die wirksamen Rechte als Zahl. Die wichtigen stehen einzeln darunter.",
  },
  hw_privileged: {
    title: "Privilegiert",
    text: "Mit `privileged: true` hat der Container alle Rechte und sieht alle Geräte des Hosts. Das ist im "
      + "Dauerbetrieb unnötig riskant. Trag besser nur die nötigen Zeilen bei `cap_add` und `devices` ein.",
  },
  hw_sys_time: {
    title: "SYS_TIME",
    text: "Erlaubt, die Systemuhr zu stellen. Ohne dieses Recht misst und verteilt chrony nur. Eintragen mit "
      + "`cap_add: [SYS_TIME]`.",
  },
  hw_net_admin: {
    title: "NET_ADMIN",
    text: "Erlaubt, Hardware-Zeitstempel an der Netzwerkkarte einzuschalten. Fehlt es, steht im PTP-Log „ioctl "
      + "SIOCSHWTSTAMP failed“. Eintragen mit `cap_add: [NET_ADMIN]`.",
  },
  hw_net_raw: {
    title: "NET_RAW",
    text: "Erlaubt, Pakete direkt am Netzwerk zu lesen und zu senden. Nötig für die Messung der Client-Uhren und "
      + "für PTP mit `PTP_TRANSPORT=L2`. In Docker ist es meist da, in Podman oft nicht.",
  },
  hw_sys_nice: {
    title: "SYS_NICE",
    text: "Würde den PTP-Diensten Vorrang beim Rechnen geben. ntp-gui nutzt das nicht, nur zur Information.",
  },
  hw_network: {
    title: "Netzwerkmodus",
    text: "**Host-Netz** (`network_mode: host`): Der Container nutzt die echten Netzwerkkarten. Nötig für PTP "
      + "und echte Client-Adressen. **Bridge**: eigenes Netz von Docker. NTP geht dort, PTP nicht.",
  },
  hw_dev_mounted: {
    title: "/dev vom Host eingehängt",
    text: "Mit `volumes: - /dev:/dev` sieht der Container alle Geräte, auch später eingesteckte. Öffnen darf er "
      + "sie nur mit passender Zeile unter `device_cgroup_rules`. Ohne eingehängtes `/dev` braucht jedes "
      + "Gerät eine Zeile unter `devices:`.",
  },
  hw_modules: {
    title: "Kernel-Module",
    text: "Geladene Treiber des Hosts, etwa `pps_gpio` (PPS am Pin) oder `cdc_acm` (USB-GPS). Fehlt einer, kann "
      + "er trotzdem fest eingebaut sein.",
  },
  hw_majors: {
    title: "Major-Nummern",
    text: "Nummern der Gerätetypen, die der Container für die Freigabe braucht. Bei PPS und PTP sind sie je "
      + "System anders. Trag sie als `PPS_MAJOR=` und `PTP_MAJOR=` in die `.env` ein.",
  },

  // --- Pi-Zustand (1.6) ----------------------------------------------------------
  pi_state: {
    title: "Pi-Zustand",
    text: "Was der Raspberry Pi über Strom, Takt und Lüfter meldet. ntp-gui liest das nur aus. Unterspannung und "
      + "Drosselung ändern die Temperatur des Quarzes und machen die Zeit unruhiger. Änderungen stehen im "
      + "Ereignisprotokoll. Die Karte gibt es nur auf einem Pi.",
  },
  pi_undervoltage: {
    title: "Unterspannung",
    text: "„jetzt“: Die Spannung liegt unter etwa 4,63 V. „seit Start“: Das ist seit dem Einschalten mindestens "
      + "einmal passiert. Meist liegt es am Netzteil oder Kabel. Nimm das **offizielle Netzteil** (Pi 5: 27 "
      + "W, Pi 4: 15 W) und ein kurzes Kabel.",
  },
  pi_throttled: {
    title: "Gedrosselt",
    text: "Der Pi senkt den Takt wegen Unterspannung oder Hitze (ab etwa 80 °C). „jetzt“ heißt gerade, „seit "
      + "Start“ mindestens einmal seit dem Einschalten. Die Uhr läuft dadurch unruhiger.",
  },
  pi_capped: {
    title: "Takt gedeckelt",
    text: "Der Pi erreicht seinen Höchsttakt nicht, meist wegen Unterspannung. Die Zeile erscheint nur, wenn das "
      + "jetzt oder seit dem Start vorkam.",
  },
  pi_soft_temp: {
    title: "Temperaturgrenze",
    text: "Der Pi senkt den Takt schon ab etwa 60 °C leicht (ab Pi 3B+). Kühlkörper oder Lüfter helfen. Die "
      + "Zeile erscheint nur, wenn das jetzt oder seit dem Start vorkam.",
  },
  pi_freq: {
    title: "Takt",
    text: "Aktueller und höchster Takt der CPU. Im Leerlauf ist ein niedriger Takt normal. Bleibt er auch unter "
      + "Last niedrig, wird der Pi wohl gedrosselt.",
  },
  pi_fan: {
    title: "Lüfter",
    text: "Drehzahl des Lüfters. „steht“ ist normal, solange der Chip kühl genug ist. Beim Pi 5 läuft er ab etwa "
      + "50 °C an.",
  },
  hw_pi_power: {
    title: "Stromversorgung (Pi)",
    text: "„eingeschränkt“ heißt: Der Pi meldet Unterspannung oder Drosselung, jetzt oder seit dem Start. Die "
      + "Zeit läuft weiter, wird aber unruhiger. Im schlimmsten Fall startet der Pi neu. Nimm das "
      + "**offizielle Netzteil** (Pi 5: 27 W, Pi 4: 15 W) und ein kurzes Kabel.",
  },

  // --- RTC ---------------------------------------------------------------------
  hw_rtc: {
    title: "Echtzeituhr (RTC)",
    text: "Eine Uhr mit Batterie, die ohne Strom weiterläuft. Ohne sie startet das Gerät mit alter Zeit, etwa "
      + "der Pi 4 oder der Pi 5 ohne Akku an **J5**. chrony korrigiert das schnell. Für **NTS** lass "
      + "„Zertifikatszeit beim Start nicht prüfen“ eingeschaltet.",
  },
  hw_rtc_drift: {
    title: "Abweichung der RTC",
    text: "Unterschied zwischen Echtzeituhr und Systemuhr in ganzen Sekunden. Wenige Sekunden sind normal. Bei "
      + "mehr als zwei Minuten ist oft die Batterie leer oder fehlt.",
  },
  hw_hctosys: {
    title: "Beim Start übernommen",
    text: "„ja“ heißt: Beim Einschalten kam die Systemzeit aus dieser Echtzeituhr. Das Gerät startet also mit "
      + "ungefähr richtiger Zeit.",
  },

  // --- GPS-Seite ----------------------------------------------------------------
  gps_receiver_card: {
    title: "Dein Empfänger",
    text: "Anschluss, PPS und erreichbare Genauigkeit deines Empfängers. Alle Details stehen auf der Seite "
      + "„Hardware“.",
  },
  gps_device: {
    title: "Gerät",
    text: "Die serielle Schnittstelle des Empfängers, dahinter der erkannte Treiber, etwa `u-blox`.",
  },
  gps_baud: {
    title: "Baudrate",
    text: "Geschwindigkeit der seriellen Schnittstelle. gpsd erkennt sie selbst, bei USB-Empfängern ist sie "
      + "meist egal. Bei UART-Empfängern muss sie zum Modul passen, meist 9600 oder 38400.",
  },
  gpsd_version: {
    title: "gpsd",
    text: "Version des GPS-Dienstes. gpsd liest den Empfänger und gibt die Zeit an chrony weiter.",
  },
  gps_time: {
    title: "GPS-Zeit",
    text: "Uhrzeit aus der letzten Meldung des Empfängers (UTC). Nur zur Kontrolle, chrony nutzt eine genauere "
      + "Messung.",
  },
  gps_leapseconds: {
    title: "Schaltsekunden (GPS−UTC)",
    text: "Die GPS-Zeit kennt keine Schaltsekunden und geht UTC derzeit **18 s** voraus. Nach einem Kaltstart "
      + "kann der Wert bis zu 12,5 Minuten fehlen.",
  },
  gps_position: {
    title: "Position",
    text: "Breite, Länge und Höhe laut Empfänger. Für die Zeit ist sie unwichtig. Springt sie stark, ist der "
      + "Empfang schlecht.",
  },
  gps_samples: {
    title: "Datenbasis",
    text: "Zahl und Zeitraum der Vergleiche zwischen GPS und Netzquellen, auf denen der Vorschlag beruht. "
      + "Mehrere Stunden ergeben einen verlässlicheren Wert.",
  },
  gps_source_state: {
    title: "Zustand in chrony",
    text: "Zeigt, ob chrony das GPS nutzt, nur beobachtet, für falsch hält oder keine Daten bekommt. Die "
      + "Zustände erklärt die Seite „Quellen“.",
  },
  gps_select_reason: {
    title: "Grund",
    text: "Warum chrony das GPS nutzt oder nicht. Bei USB-GPS steht oft „Unsicherheit zu groß“: Die Netzquellen "
      + "sind dann genauer. Eine Kalibrierung kann helfen.",
  },

  // --- PTP-Seite ------------------------------------------------------------------
  ptp_interface: {
    title: "Netzwerkkarte",
    text: "Über diese Netzwerkkarte läuft PTP. Für Hardware-PTP braucht sie Hardware-Zeitstempel und eine eigene "
      + "PTP-Uhr.",
  },
  ptp_clock_identity: {
    title: "Eigene Kennung",
    text: "Eindeutige Kennung dieser PTP-Uhr, meist aus der MAC-Adresse gebildet. Ist sie gleich der "
      + "Grandmaster-Kennung, gibt dieser Server die Zeit vor.",
  },
  ptp_foreign_gm: {
    title: "Fremder Grandmaster",
    text: "Hier steht das Kürzel eines Geräts, das in derselben Domain ebenfalls PTP-Zeit verteilt. Dieser Server "
      + "folgt ihm nicht, andere Geräte vielleicht schon. Schalt dort die Grandmaster-Rolle ab oder wähl eine andere "
      + "Domain. Ist es weg, ändert sich die Anzeige nach etwa 5 Minuten.",
  },
  ptp_time_traceable: {
    title: "Zeit rückverfolgbar",
    text: "„ja“ heißt: Die Zeit des Grandmasters stammt laut seiner Meldung von einer echten Referenz wie GPS. "
      + "Bei einem Grandmaster mit GPS sollte „ja“ stehen, sobald das GPS synchron ist.",
  },
  ptp_grandmaster_flow: {
    title: "So arbeitet der Grandmaster",
    text: "**chrony** stellt die Systemuhr nach GPS und PPS. **phc2sys** überträgt sie auf die Netzwerkkarte, "
      + "dafür muss `PHC2SYS_ENABLE=true` gesetzt sein. **ptp4l** verteilt die Zeit im Netz. Als Slave läuft "
      + "es umgekehrt.",
  },
  nic_driver: {
    title: "Treiber",
    text: "Kernel-Treiber der Netzwerkkarte. `igb`, `igc`, `ixgbe`, `ice` und `macb` (Pi 5) eignen sich gut für "
      + "PTP. `r8169`, `r8152`, `lan78xx` und `virtio_net` können kein Hardware-PTP.",
  },
  nic_state: {
    title: "Zustand",
    text: "`up`: Die Verbindung steht. `down`: keine Verbindung. `unknown`: Der Treiber meldet nichts, das ist "
      + "bei virtuellen Karten normal.",
  },
  nic_hw_timestamps: {
    title: "Hardware-Zeitstempel (senden / empfangen)",
    text: "Zeigt, ob die Karte beim Senden und Empfangen selbst Zeitstempel setzt. Für Hardware-PTP ist beides "
      + "nötig.",
  },
  nic_suitability: {
    title: "Eignung",
    text: "**PTP-tauglich** heißt: Hardware-Zeitstempel in beide Richtungen und eine PTP-Uhr. Sonst ist PTP "
      + "nicht genauer als NTP.",
  },
  ptp_chk_network: {
    title: "Netzwerk zwischen den Teilnehmern",
    text: "Prüf das selbst, ntp-gui kann es nicht. Gewöhnliche Switches verzögern Pakete ungleich lang. Für "
      + "Nanosekunden brauchst du Switches mit Transparent oder Boundary Clock oder eine direkte Verbindung.",
  },
  ptp_chk_clients: {
    title: "PTP-fähige Clients",
    text: "Prüf das selbst, ntp-gui kann es nicht. PTP können Linux mit linuxptp, viele Audio-Geräte (AES67, "
      + "Ravenna) und Messgeräte. Dante geht nur im AES67-Modus. Alle anderen nutzen NTP.",
  },
};

export const HELP_GROUP_HARDWARE = {
  id: "hardware",
  title: "Hardware-Check",
  keys: [
    "hw_check", "hw_refresh", "hw_platform", "hw_board", "hw_arch", "hw_hypervisor", "hw_storage", "hw_container",
    "hw_matrix", "hw_fix", "hw_accuracy", "hw_ladder", "hw_ntp_server", "hw_clock_control", "hw_nts",
    "hw_gps_usb", "hw_gps_pps", "hw_ptp_hw", "hw_ptp_sw", "hw_ptp_to_ntp", "hw_gps_to_ptp", "hw_warnings",
    "hw_receiver", "hw_verdict", "hw_interface", "hw_tty_driver", "hw_device_path", "hw_stable_path",
    "hw_usb_id", "hw_gpsd_driver", "hw_gpsd_activated", "hw_presence", "hw_pps_path", "hw_gpsd_pps", "hw_toff",
    "hw_pps_sources", "hw_pps_kind", "hw_pps_state", "hw_pps_rate", "hw_pps_phase", "hw_pps_configured",
    "hw_ptp_clocks", "hw_clock_name", "hw_ptp_kind", "hw_ptp_pins", "hw_pps_available", "hw_max_adj",
    "hw_nic_class", "hw_passthrough", "hw_caps", "hw_privileged", "hw_sys_time", "hw_net_admin", "hw_net_raw",
    "hw_sys_nice", "hw_network", "hw_dev_mounted", "hw_modules", "hw_majors", "hw_rtc", "hw_rtc_drift",
    "hw_hctosys", "pi_state", "pi_undervoltage", "pi_throttled", "pi_capped", "pi_soft_temp", "pi_freq",
    "pi_fan", "hw_pi_power",
    "gps_receiver_card", "gps_device", "gps_baud", "gpsd_version", "gps_time", "gps_leapseconds",
    "gps_position", "gps_samples", "gps_source_state", "gps_select_reason",
    "ptp_interface", "ptp_clock_identity", "ptp_foreign_gm", "ptp_time_traceable", "ptp_grandmaster_flow", "nic_driver",
    "nic_state", "nic_hw_timestamps", "nic_suitability", "ptp_chk_network", "ptp_chk_clients",
  ],
};
