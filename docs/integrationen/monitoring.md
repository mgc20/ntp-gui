# Prüf-Endpunkt fürs Monitoring: Nagios, Icinga, Checkmk, Zabbix, Uptime Kuma

`GET /api/v1/check` beantwortet die eine Frage, die ein Monitoring stellt: **Ist mit dem Zeitserver alles in
Ordnung?** Die Antwort sieht aus wie die eines Nagios-Plugins, darum versteht sie jedes übliche Werkzeug
direkt – ohne Agent, ohne Plugin und ohne zusätzliche Software auf dem Zeitserver.

```text
OK – synchron, Stratum 1, Referenz PPS | offset=-0.00000023s;-0.1:0.1;-1:1 error_bound=0.0000045s;0.1;1 stratum=1;;;0;16 hints=0;;;0
```

## Was der Endpunkt meldet

| Status | Wert | Wann |
|---|---|---|
| `OK` | 0 | Die Ampel der Übersicht ist grün. |
| `WARNING` | 1 | Gelb: Hinweise in der Übersicht, noch nicht synchron oder Inselbetrieb. |
| `CRITICAL` | 2 | Rot: Störung in der Übersicht oder chronyd antwortet nicht. |
| `UNKNOWN` | 3 | Die Hinweise ließen sich nicht ermitteln (dann wäre eine Störung unbemerkt) oder der Zustand ist gar nicht ermittelbar. |

Das Urteil ist **dasselbe** wie die Ampel der Übersicht und wie `verdict` in `GET /api/v1/summary` – nur
„Hinweise nicht ermittelbar“ (`state` `unknown`) wird hier zu `UNKNOWN`. Der Kurztext nennt nur Zustand,
Stratum, die **Art** der Referenz (GPS, PPS, PTP, NTP, DCF77, REFCLOCK, LOCAL) und die Zahl der Hinweise – nie
Namen oder Adressen von Quellen oder Clients, keine Position und nicht den Titel des Dashboards.

Hinter `|` stehen Leistungsdaten für Diagramme: `offset` (Abweichung der Systemuhr), `error_bound`
(Fehlerschranke `|Offset| + Root-Dispersion + Root-Delay/2`), beide in Sekunden, `stratum` und `hints`. Ein
fehlender Wert steht als `U`. Die Schwellen darin folgen der vorhandenen Einstellung **Bereitschaft (/readyz):
Fehlergrenze** (Standard 100 ms, siehe [bereitschaft.md](bereitschaft.md)): Warnung ab der Grenze, kritisch ab
dem Zehnfachen. Sie dienen Diagrammen und eigenen Regeln; den Status selbst bestimmt allein das Gesamturteil.

Mit `?format=json` kommt dasselbe als JSON:

```json
{"status": 0, "label": "OK", "text": "synchron, Stratum 1, Referenz PPS", "verdict": "good", "state": "good",
 "hints": 0, "stratum": 1, "offset_s": -2.3e-07, "error_bound_s": 4.5e-06, "reference": "PPS",
 "thresholds": {"warn_s": 0.1, "crit_s": 1.0}, "generated": 1790000000}
```

Der HTTP-Status ist immer `200` – das Ergebnis steht im Inhalt. Nur eine falsche Anfrage (`format` weder `text`
noch `json`) bekommt `400`, ein fehlender oder falscher Schlüssel `401` bzw. `403`. Wer ohne Schlüssel nur
„bereit oder nicht“ braucht, nimmt `/readyz` (siehe [bereitschaft.md](bereitschaft.md)).

## Schlüssel mit Recht „check“

Unter **System → Einstellungen → Dashboard & Zugang → API-Schlüssel** einen Schlüssel mit Recht
**nur Prüf-Endpunkt (Monitoring)** (`check`) anlegen. Er darf ausschließlich `GET /api/v1/check` lesen; jede
andere Seite – auch `/metrics` und `/api/v1/summary` – antwortet mit `403`, und ändern kann er nichts.
Umgekehrt darf ein Kurzzustand-Schlüssel (`summary`) den Prüf-Endpunkt nicht. Lese- und Verwaltungsschlüssel
und die Anmeldung mit Benutzer und Passwort dürfen ihn auch. Ist kein Passwort gesetzt, ist der Endpunkt wie
das ganze Dashboard im LAN offen.

Der Schlüssel geht bei jeder Prüfung mit – über `http://` im Klartext, für jeden im selben Netz lesbar. Darum:
einen eigenen Schlüssel je Monitoring (einzeln widerrufbar) und am besten über `https://` (Reverse-Proxy, siehe
[https.md](https.md)) oder nur im vertrauenswürdigen Netz abfragen. Ein entwendeter `check`-Schlüssel verrät
nicht mehr als die Ampel und vier Zahlen.

In den Beispielen steht `ntpg_DEIN_SCHLUESSEL` für den Schlüssel und `zeitserver.lan:8080` für die Adresse des
Dashboards.

## Zabbix: HTTP-Agent-Item

Ein Item vom Typ **HTTP agent** am Host des Zeitservers – kein Zabbix-Agent auf dem Zeitserver nötig:

| Feld | Wert |
|---|---|
| Typ | HTTP agent |
| Schlüssel | `ntpgui.check` |
| URL | `http://zeitserver.lan:8080/api/v1/check` |
| Abfrage-Felder | `format` = `json` |
| Header | `Authorization` = `Bearer {$NTPGUI_KEY}` |
| Typ der Information | Text |
| Intervall | `1m` |

Den Schlüssel als **geheimes Makro** `{$NTPGUI_KEY}` (Typ „Secret text“) am Host hinterlegen. Davon abhängige
Items (Typ **Dependent item**, Master-Item `ntpgui.check`) mit Vorverarbeitung **JSONPath**:

| Abhängiges Item | JSONPath | Typ |
|---|---|---|
| `ntpgui.status` | `$.status` | Numerisch (ganzzahlig) |
| `ntpgui.offset` | `$.offset_s` | Numerisch (Gleitkomma), Einheit `s` |
| `ntpgui.error_bound` | `$.error_bound_s` | Numerisch (Gleitkomma), Einheit `s` |
| `ntpgui.text` | `$.text` | Text |

Für `offset` und `error_bound` zusätzlich „Bei Fehler: Wert verwerfen“ einstellen – ohne Synchronisierung sind
sie `null`. Auslöser, z. B.:

```text
last(/Zeitserver/ntpgui.status)=1    Warnung: ntp-gui meldet WARNING
last(/Zeitserver/ntpgui.status)>=2   Hoch:    ntp-gui meldet CRITICAL oder UNKNOWN
nodata(/Zeitserver/ntpgui.check,5m)=1  Durchschnitt: ntp-gui antwortet nicht
```

## Checkmk: aktiver Check

Checkmk braucht dafür weder einen Agenten auf dem Zeitserver noch einen Spezial-Agenten (einen eigenen
Spezial-Agenten für ntp-gui gibt es nicht – der Prüf-Endpunkt macht ihn überflüssig).

**Einfach – „Check HTTP web service“** (Setup → Services → HTTP, TCP, Email, … → Check HTTP web service):

| Feld | Wert |
|---|---|
| URL | `http://zeitserver.lan:8080/api/v1/check` |
| Zusätzliche Header | `Authorization: Bearer ntpg_DEIN_SCHLUESSEL` |
| Erwarteter Inhalt (String) | `OK –` |

Das ergibt nur OK oder CRIT. Wer WARNING und UNKNOWN getrennt und die Leistungsdaten als Diagramm möchte,
nimmt **„Integrate Nagios plugins“** (Setup → Services → Other services → Integrate Nagios plugins) mit dem
kleinen Prüfskript aus dem nächsten Abschnitt als Kommandozeile:

```text
$USER2$/check_ntp_gui http://zeitserver.lan:8080 /etc/check_mk/ntp-gui.key
```

Checkmk übernimmt Status, Text und Leistungsdaten so, wie das Skript sie liefert.

## Icinga 2 und Nagios

**Mit `check_curl`/`check_http`** (Monitoring-Plugins) – nur OK oder CRITICAL, je nachdem, ob die Antwort mit
„OK –“ beginnt:

```text
check_curl -H zeitserver.lan -p 8080 -u /api/v1/check -k "Authorization: Bearer ntpg_DEIN_SCHLUESSEL" -r "^OK "
```

**Mit allen vier Zuständen und Leistungsdaten** – ein Prüfskript auf dem Monitoring-Server (nicht auf dem
Zeitserver), das die erste Zeile weiterreicht und den Status als Rückgabewert setzt:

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

Die Schlüsseldatei enthält nur `ntpg_…` und ist nur für den Benutzer des Monitorings lesbar (`chmod 600`).
Das Skript reicht den Schlüssel über die Standardeingabe an curl weiter (`-K -`); so steht er nicht in der
Kommandozeile, die andere lokale Benutzer mit `ps` sehen könnten. Beim `check_curl`-Beispiel oben steht der
Schlüssel dagegen in der Befehlszeile – setze es nur auf einem Monitoring-Server ein, auf dem keine anderen
Benutzer arbeiten.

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

**HTTP(s) – Json Query** (unterscheidet nicht zwischen Warnung und Störung, zeigt aber den Text):

| Feld | Wert |
|---|---|
| URL | `http://zeitserver.lan:8080/api/v1/check?format=json` |
| Json Query | `status` |
| Erwarteter Wert | `0` |
| Header | `{"Authorization": "Bearer ntpg_DEIN_SCHLUESSEL"}` |

Weitere Monitore für Uptime Kuma (ohne Schlüssel über `/healthz` und `/readyz`, NTP-Monitor, Push vom
Zeitwächter) stehen in [uptime-kuma.md](uptime-kuma.md).

## Und die Rechner im Haus?

Der Prüf-Endpunkt beurteilt den Zeitserver. Ob deine anderen Rechner ihm folgen, zeigen node_exporter und
windows_exporter in Prometheus und Grafana – Vorlagen in [uhren-im-haus.md](uhren-im-haus.md) – oder ntp-gui
selbst unter **Clients → Eigene Geräte** (siehe [eigene-geraete.md](eigene-geraete.md)).
