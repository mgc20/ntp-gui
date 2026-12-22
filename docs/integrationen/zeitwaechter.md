# Lebenszeichen an einen Wächter

Fällt der Rechner oder der Strom aus, kann ntp-gui nichts mehr melden. Dafür gibt es das **Lebenszeichen**:
ntp-gui ruft regelmäßig eine Adresse deines eigenen Wächters auf. Bleibt der Aufruf aus, schlägt der Wächter Alarm.

Geeignet sind **Uptime Kuma** (Monitor-Typ „Push“), **Healthchecks** und alles, was dieselbe Form versteht.
Standard ist **aus**. Ohne Adresse verbindet sich ntp-gui nirgendwohin und fragt auch kein DNS.

Auch ein zweites ntp-gui kann der Wächter sein, siehe [Lebenszeichen empfangen](lebenszeichen-empfangen.md).

## Einrichten

**System → Einstellungen → Dashboard & Zugang**:

| Einstellung | Bedeutung |
|---|---|
| **Lebenszeichen: Adresse** | Adresse des Wächters, leer = aus |
| **Lebenszeichen: Intervall** (Erweitert) | 30 bis 3600 s, Standard 60 s |
| **Lebenszeichen: Art** (Erweitert) | Automatisch (Standard), Healthchecks, Uptime Kuma Push oder nur Lebenszeichen |

„Automatisch“ erkennt Uptime Kuma an `/api/push/<token>` in der Adresse. Alles andere behandelt ntp-gui wie
Healthchecks. Merkt dein Wächter nur, dass ein Aufruf ausbleibt, nimm **nur Lebenszeichen**.

Zustand und den Knopf **Jetzt senden** (höchstens alle 10 s) findest du unter **System → Benachrichtigungen**.

### Uptime Kuma

1. Lege einen Monitor vom Typ **Push** an. Uptime Kuma zeigt eine Adresse wie
   `http://kuma.lan:3001/api/push/AbCdEf1234?status=up&msg=OK&ping=`.
2. Stell **Heartbeat Interval** etwas länger ein als das Intervall in ntp-gui, z. B. 90 s bei 60 s. **Retries**: 1
   oder 2.
3. Trag die Adresse in ntp-gui ein, mit oder ohne den Teil ab `?`.
4. Klick auf **Jetzt senden**. Der Monitor wird grün.

Läuft Uptime Kuma auf demselben Rechner mit `network_mode: host`, heißt die Adresse `http://127.0.0.1:3001/…`. Dann
brauchst du `OUTBOUND_TARGETS=loopback` in der Compose-Datei. Im selben Docker-Netz geht
`http://uptime-kuma:3001/…` ohne diese Einstellung.

### Healthchecks

1. **Add Check**: „Period“ 1 Minute, „Grace Time“ 2 Minuten (bei Intervall 60 s).
2. Trag die Ping-URL ein, z. B. `https://hc-ping.com/<uuid>` oder `http://healthchecks.lan:8000/ping/<uuid>`.
3. Klick auf **Jetzt senden**. Der Check wird „up“.

## Was gesendet wird

| Zustand | Healthchecks | Uptime Kuma Push | nur Lebenszeichen |
|---|---|---|---|
| in Ordnung | `GET <adresse>` | `GET <adresse>?status=up&msg=OK` | `GET <adresse>` |
| Störung | `GET <adresse>/fail` | `GET <adresse>?status=down&msg=kritisch` | nichts |

- **Störung** heißt: Die Übersicht zeigt einen roten Hinweis, z. B. „chronyd antwortet nicht“, oder der Zustand
  lässt sich nicht ermitteln.
- Eine Störung wird erst gemeldet, wenn sie **2 Minuten** anhält. Kurze Neustarts lösen so keinen Alarm aus.
- Gesendet wird nur eine leere Anfrage: keine Messwerte, keine Namen, keine Version.
- Nach drei Fehlschlägen in Folge steht ein Ereignis der Art „Lebenszeichen“ im Protokoll. Es geht auch an deine
  Benachrichtigungskanäle. Klappt es wieder, folgt eine Entwarnung.

Die Adresse enthält den Schlüssel deines Wächters. Darum geht `http://` nur im eigenen Netz, ins Internet nur
`https://`. Welche Ziele erlaubt sind, regelt `OUTBOUND_TARGETS`
(siehe [Einstellungen](../handbuch/einstellungen.md)). Weiterleitungen folgt ntp-gui nicht.

## Datenschutz

Läuft der Wächter im Internet, sieht er deine **öffentliche IP-Adresse** und damit grob deinen Ort. Am besten läuft
er deshalb im eigenen Netz. Willst du auch einen Ausfall von Strom oder Internet bemerken, brauchst du einen
Wächter außerhalb. Nimm dann `https://`.

ntp-gui behandelt die Adresse als Geheimnis:

- Sie fehlt in jeder **Sicherung**. Beim Wiederherstellen bleibt die vorhandene Adresse stehen.
- Der **Export der Einstellungen** enthält sie nur mit Verwaltungsrecht vollständig, sonst gekürzt.
- Status und Benachrichtigungsseite zeigen nur Schema, Host und Port. Im **Diagnosepaket** steht nur „gesetzt“.

Für Prometheus gibt es Werte ohne Adresse (`ntpgui_heartbeat_…`), siehe
[Grafana und Prometheus](grafana-prometheus.md).
