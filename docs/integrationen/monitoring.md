# Statusabfrage fürs Monitoring: Nagios, Icinga, Checkmk, Zabbix, Uptime Kuma

`GET /api/v1/check` sagt deinem Monitoring, ob mit dem Zeitserver alles in Ordnung ist. Die Antwort sieht aus wie
die eines Nagios-Plugins. Auf dem Zeitserver musst du nichts installieren.

```text
OK – synchron, Stratum 1, Referenz PPS | offset=-0.00000023s;-0.1:0.1;-1:1 error_bound=0.0000045s;0.1;1 stratum=1;;;0;16 hints=0;;;0
```

## Was gemeldet wird

| Status | Wert | Wann |
|---|---|---|
| `OK` | 0 | Die Ampel der Übersicht ist grün. |
| `WARNING` | 1 | Gelb: Hinweise, noch nicht synchron oder Inselbetrieb. |
| `CRITICAL` | 2 | Rot: Störung oder chronyd antwortet nicht. |
| `UNKNOWN` | 3 | Hinweise oder Zustand lassen sich nicht ermitteln. |

Der Text nennt Zustand, Stratum, Art der Quelle und Zahl der Hinweise. Namen, Adressen, Position und Titel stehen
nie darin.

Hinter `|` stehen Werte für Diagramme:

- `offset`: Abweichung der Systemuhr in Sekunden
- `error_bound`: größter möglicher Fehler in Sekunden
- `stratum` und `hints`: Stratum und Zahl der Hinweise. Fehlt ein Wert, steht dort `U`.

Die Schwellen darin folgen **/readyz: größter erlaubter Fehler** (Standard 100 ms): Warnung ab der Grenze, kritisch
ab dem Zehnfachen. Sie sind nur für Diagramme gedacht. Den Status bestimmt allein die Ampel.

Mit `?format=json` kommt dasselbe als JSON:

```json
{"status": 0, "label": "OK", "text": "synchron, Stratum 1, Referenz PPS", "verdict": "good", "state": "good",
 "hints": 0, "stratum": 1, "offset_s": -2.3e-07, "error_bound_s": 4.5e-06, "reference": "PPS",
 "thresholds": {"warn_s": 0.1, "crit_s": 1.0}, "generated": 1790000000}
```

Der HTTP-Status ist immer `200`. Ausnahmen: `400` bei falschem `format`, `401` oder `403` bei fehlendem oder
falschem Schlüssel. Reicht dir „bereit oder nicht“, nimm [`/readyz`](bereitschaft.md). Das geht ohne Schlüssel.

## Schlüssel anlegen

Lege unter **Einstellungen → Dashboard & Zugang → API-Schlüssel** einen Schlüssel mit dem Recht
**nur Statusabfrage (Monitoring)** (`check`) an. Er liest nur `/api/v1/check` und ändert nichts. Auch Schlüssel mit
`read` oder `admin` dürfen die Statusabfrage lesen, Schlüssel mit `summary` nicht. Ohne Dashboard-Passwort geht es
ohne Schlüssel.

Über `http://` ist der Schlüssel im Netz mitlesbar. Nimm darum je Monitoring einen eigenen Schlüssel und möglichst
[HTTPS](https.md).

In den Beispielen steht `ntpg_DEIN_SCHLUESSEL` für den Schlüssel und `zeitserver.lan:8080` für das Dashboard.

## Zabbix: HTTP-Agent-Item

Lege am Host des Zeitservers ein Item vom Typ **HTTP agent** an:

| Feld | Wert |
|---|---|
| Typ | HTTP agent |
| Schlüssel | `ntpgui.check` |
| URL | `http://zeitserver.lan:8080/api/v1/check` |
| Abfrage-Felder | `format` = `json` |
| Header | `Authorization` = `Bearer {$NTPGUI_KEY}` |
| Typ der Information | Text |
| Intervall | `1m` |

Hinterleg den Schlüssel am Host als **geheimes Makro** `{$NTPGUI_KEY}` (Typ „Secret text“). Dazu kommen abhängige
Items (Typ **Dependent item**, Master-Item `ntpgui.check`) mit Vorverarbeitung **JSONPath**:

| Abhängiges Item | JSONPath | Typ |
|---|---|---|
| `ntpgui.status` | `$.status` | Numerisch (ganzzahlig) |
| `ntpgui.offset` | `$.offset_s` | Numerisch (Gleitkomma), Einheit `s` |
| `ntpgui.error_bound` | `$.error_bound_s` | Numerisch (Gleitkomma), Einheit `s` |
| `ntpgui.text` | `$.text` | Text |

Stell für `offset` und `error_bound` „Bei Fehler: Wert verwerfen“ ein. Ohne Synchronisierung sind sie `null`.
Beispiele für Auslöser:

```text
last(/Zeitserver/ntpgui.status)=1    Warnung: ntp-gui meldet WARNING
last(/Zeitserver/ntpgui.status)>=2   Hoch:    ntp-gui meldet CRITICAL oder UNKNOWN
nodata(/Zeitserver/ntpgui.check,5m)=1  Durchschnitt: ntp-gui antwortet nicht
```

## Checkmk: aktiver Check

**Einfach: „Check HTTP web service“** (Setup → Services → HTTP, TCP, Email, … → Check HTTP web service):

| Feld | Wert |
|---|---|
| URL | `http://zeitserver.lan:8080/api/v1/check` |
| Zusätzliche Header | `Authorization: Bearer ntpg_DEIN_SCHLUESSEL` |
| Erwarteter Inhalt (String) | `OK –` |

Das ergibt nur OK oder CRIT. Für alle Zustände und Diagramme nimm **„Integrate Nagios plugins“** (Setup →
Services → Other services) mit dem Prüfskript aus dem nächsten Abschnitt:

```text
$USER2$/check_ntp_gui http://zeitserver.lan:8080 /etc/check_mk/ntp-gui.key
```

## Icinga 2 und Nagios

**Mit `check_curl` oder `check_http`:** nur OK oder CRITICAL. Der Schlüssel steht dabei in der Befehlszeile und ist
für andere Benutzer dieses Rechners sichtbar.

```text
check_curl -H zeitserver.lan -p 8080 -u /api/v1/check -k "Authorization: Bearer ntpg_DEIN_SCHLUESSEL" -r "^OK "
```

**Mit Prüfskript:** alle vier Zustände und Werte für Diagramme. Das Skript liegt auf dem Monitoring-Server.

```sh
#!/bin/sh
# /usr/lib/nagios/plugins/check_ntp_gui  <Dashboard-Adresse> <Datei mit dem Schlüssel>
url="$1"; keyfile="$2"
key=$(cat "$keyfile") || { echo "UNKNOWN – Schlüsseldatei nicht lesbar"; exit 3; }
# Den Schlüssel über stdin an curl geben (-K -), nicht als Argument – sonst stünde er in der Prozessliste.
resp=$(printf 'header = "Authorization: Bearer %s"\n' "$key" \
  | curl -sS -m 10 -K - -w '\n%{http_code}' "$url/api/v1/check") \
  || { echo "UNKNOWN – ntp-gui nicht erreichbar"; exit 3; }
code=$(printf '%s\n' "$resp" | tail -n 1)
case "$code" in
  200) ;;
  401|403) echo "UNKNOWN – Schlüssel abgelehnt (HTTP $code)"; exit 3 ;;
  *) echo "UNKNOWN – unerwartete Antwort (HTTP $code)"; exit 3 ;;
esac
out=$(printf '%s\n' "$resp" | head -n 1)
echo "$out"
case "$out" in
  "OK "*) exit 0 ;;
  "WARNING "*) exit 1 ;;
  "CRITICAL "*) exit 2 ;;
  *) exit 3 ;;
esac
```

Die Schlüsseldatei enthält nur `ntpg_…`. Nur der Benutzer des Monitorings darf sie lesen (`chmod 600`). Das Skript
übergibt den Schlüssel so, dass er nicht in der Prozessliste steht.

Icinga 2:

```text
object CheckCommand "ntp_gui" {
  command = [ PluginDir + "/check_ntp_gui", "$ntp_gui_url$", "$ntp_gui_keyfile$" ]
}

object Service "ntp-gui" {
  host_name = "zeitserver"
  check_command = "ntp_gui"
  vars.ntp_gui_url = "http://zeitserver.lan:8080"
  vars.ntp_gui_keyfile = "/etc/icinga2/ntp-gui.key"
  check_interval = 1m
}
```

Nagios:

```text
define command {
  command_name  check_ntp_gui
  command_line  $USER1$/check_ntp_gui $ARG1$ $ARG2$
}

define service {
  host_name            zeitserver
  service_description  ntp-gui
  check_command        check_ntp_gui!http://zeitserver.lan:8080!/etc/nagios/ntp-gui.key
  check_interval       1
}
```

## Uptime Kuma

**HTTP(s) – Keyword:**

| Feld | Wert |
|---|---|
| URL | `http://zeitserver.lan:8080/api/v1/check` |
| Keyword | `OK –` |
| Header | `{"Authorization": "Bearer ntpg_DEIN_SCHLUESSEL"}` |
| Intervall | 60 s, Wiederholungen 3 |

**HTTP(s) – Json Query:**

| Feld | Wert |
|---|---|
| URL | `http://zeitserver.lan:8080/api/v1/check?format=json` |
| Json Query | `status` |
| Erwarteter Wert | `0` |
| Header | `{"Authorization": "Bearer ntpg_DEIN_SCHLUESSEL"}` |

Monitore ohne Schlüssel und das Lebenszeichen beschreibt [uptime-kuma.md](uptime-kuma.md).

## Und die Rechner im Haus?

Die Statusabfrage beurteilt nur den Zeitserver. Ob andere Rechner ihm folgen, zeigen
[Prometheus und Grafana](uhren-im-haus.md) oder ntp-gui selbst: unter **Geräte** beim Gerät
**Verwalten → [Regelmäßig prüfen](eigene-geraete.md)**.
