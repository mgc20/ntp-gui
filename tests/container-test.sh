#!/usr/bin/env bash
# Integrationstest gegen ein gebautes Image.
#
#   docker build -t ntp-gui:test .
#   tests/container-test.sh ntp-gui:test
#
# Prüft das Laufzeitverhalten, das sich mit Unittests nicht abbilden lässt:
# Capability-Erkennung, Healthcheck, Basic-Auth, gemountete Konfiguration,
# Verhalten ohne GPS-/PTP-Hardware, Einstellungen über die API samt Neustart
# der Dienste, Neustart optionaler Dienste (gpsd/ptp4l/phc2sys) samt
# services.json, Geräte-Hotplug, PTP-Grandmaster-Richtung, NTS-Server mit
# eigenem Namen samt automatischem Neuladen nach Zertifikatswechsel und
# sauberes Stoppen. Ab 1.3: Log-Seite, Diagnosepaket ohne Standort-/Kennungsdaten,
# Ereignisprotokoll, API-Schlüssel (read/admin), /api/v1, Übernahme des alten
# Verlaufs (history.json.gz → SQLite) und passive Client-Messung im Bridge-Netz.
# Ab 1.4: DNS für ntp-gui (Weiterleiter auf 127.0.0.1, resolv.conf, Absturz, Zurückschalten).
# Ab 1.5: Schleifen-Erkennung bei DNS-Umschreibung ohne Ausnahme (Ereignis, Kette, Abhilfe);
# GPS-Sperre und Holdover-Test per chronyc selectopts (setzen, Neustart von chronyd, zurückstellen).
# HTTPS per Caddy-Beispiel aus docs/integrationen/https.md (eigener Stack): gültiges Compose,
# Dashboard nur noch über HTTPS, X-Forwarded-For vom Proxy. Ab 1.5.1: /clock über jeden Namen.
# Ab 1.13: Sicherung vor einem Update (zwei Versionen nacheinander auf demselben Volume).
# Ab 1.22: Umzug auf ein neues Gerät samt eigener Zertifizierungsstelle, auch mit schreibgeschütztem Root.
set -uo pipefail

IMAGE="${1:-ntp-gui:test}"
PREFIX="ntpgui-it-$$"
CFG_DIR="$(mktemp -d)"
NTS_DIR="$(mktemp -d)"
DIAG_DIR="$(mktemp -d)"
PASS=0
FAIL=0

cleanup() {
  docker rm -f "${PREFIX}-a" "${PREFIX}-b" "${PREFIX}-c" "${PREFIX}-d" "${PREFIX}-e" "${PREFIX}-f" \
    "${PREFIX}-g" "${PREFIX}-h" "${PREFIX}-i" "${PREFIX}-j" >/dev/null 2>&1
  docker rm -f "${PREFIX}-k" "${PREFIX}-l" "${PREFIX}-m" "${PREFIX}-n" "${PREFIX}-o" >/dev/null 2>&1
  docker rm -f "${PREFIX}-p" "${PREFIX}-q" "${PREFIX}-r" "${PREFIX}-s" "${PREFIX}-t" >/dev/null 2>&1
  docker rm -f "${PREFIX}-u" "${PREFIX}-w" "${PREFIX}-x" "${PREFIX}-pw" "${PREFIX}-cm" "${PREFIX}-ntp" >/dev/null 2>&1
  docker rm -f "${PREFIX}-st" "${PREFIX}-v" >/dev/null 2>&1
  docker rm -f "${PREFIX}-ownca" "${PREFIX}-owntime" "${PREFIX}-ownclient" "${PREFIX}-ownneu" >/dev/null 2>&1
  docker network rm "${PREFIX}-net" "${PREFIX}-net2" "${PREFIX}-ownnet" >/dev/null 2>&1
  docker volume rm "${PREFIX}-data" "${PREFIX}-hist" "${PREFIX}-upd" "${PREFIX}-ownvol" "${PREFIX}-ownneuvol" >/dev/null 2>&1
  if [[ -n "${VPS_DIR:-}" ]]; then
    docker compose -p "${PREFIX}-vps" -f "${VPS_DIR}/vps.yml" -f "${VPS_DIR}/override.yml" down -v >/dev/null 2>&1
    rm -rf "$VPS_DIR"
  fi
  rm -rf "$CFG_DIR" "$NTS_DIR" "$DIAG_DIR"
}
trap cleanup EXIT

ok()   { PASS=$((PASS + 1)); printf '  \033[32m✓\033[0m %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf '  \033[31m✗\033[0m %s\n' "$1"; }
check() { # check <Beschreibung> <erwartet> <tatsächlich>
  if [[ "$2" == "$3" ]]; then ok "$1"; else bad "$1 (erwartet: $2, war: $3)"; fi
}
contains() { # contains <Beschreibung> <Text> <Suchbegriff>
  if grep -qF -e "$3" <<<"$2"; then ok "$1"; else bad "$1 (»$3« fehlt)"; fi
}
http() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }

# svc <container> <dienst> <feld> -> Wert aus /run/ntp-gui/services.json
svc() {
  docker exec "$1" python3 -c "import json,sys; print(json.load(open('/run/ntp-gui/services.json'))['services'][sys.argv[1]][sys.argv[2]])" "$2" "$3" 2>/dev/null
}
wait_svc() { # wait_svc <container> <dienst> <feld> <wert> <sekunden>
  local i
  for ((i = 0; i < $5; i++)); do
    [[ "$(svc "$1" "$2" "$3")" == "$4" ]] && return 0
    sleep 1
  done
  return 1
}

wait_for_health() { # wait_for_health <url> <sekunden>
  local url="$1" limit="${2:-60}" i
  for ((i = 0; i < limit; i++)); do
    [[ "$(http "$url")" == "200" ]] && return 0
    sleep 1
  done
  return 1
}

echo "Image: $IMAGE"
echo
echo "1) Start ohne CAP_SYS_TIME"
docker run -d --name "${PREFIX}-a" -p 18080:8080 \
  -e NTP_PORT=10123 -e NTP_POOLS="" -e NTP_SERVERS="" -e ALLOW_NETWORKS="0.0.0.0/0" \
  -e OUTBOUND_TARGETS=loopback \
  "$IMAGE" >/dev/null
if wait_for_health http://127.0.0.1:18080/healthz 90; then ok "healthz wird gesund"; else bad "healthz bleibt ungesund"; fi
LOGS=$(docker logs "${PREFIX}-a" 2>&1)
contains "Fehlende Capability wird erkannt" "$LOGS" "CAP_SYS_TIME fehlt"
CMDLINE=$(docker exec "${PREFIX}-a" sh -c 'ps -o args= -C chronyd | head -1')
contains "chronyd läuft mit -x" "$CMDLINE" "-x"
# 1.3.1 (Debian trixie): Schaltsekunden aus leap-seconds.list, nicht aus right/UTC.
CONF_A=$(docker exec "${PREFIX}-a" cat /etc/chrony/chrony.conf)
contains "chrony.conf nutzt leapseclist" "$CONF_A" "leapseclist /usr/share/zoneinfo/leap-seconds.list"
# 1.9: Öffentliche Adressen unter ALLOW_NETWORKS – strenges Ratelimit, kein Inselbetrieb, Hinweis im Log.
contains "Öffentlich: strenges Ratelimit" "$CONF_A" "ratelimit interval 1 burst 16 leak 2"
if grep -q "^local stratum" <<<"$CONF_A"; then bad "Öffentlich: Inselbetrieb ist noch an"
else ok "Öffentlich: kein Inselbetrieb"; fi
contains "Öffentlich: Hinweis im Log" "$LOGS" "antwortet auch öffentlichen Adressen"
check "Schaltsekunden-Liste im Image" 0 "$(docker exec "${PREFIX}-a" sh -c 'grep -q "^[0-9]" /usr/share/zoneinfo/leap-seconds.list; echo $?')"
check "chronyd akzeptiert die Konfiguration" 0 "$(docker exec "${PREFIX}-a" sh -c 'chronyd -p -f /etc/chrony/chrony.conf >/dev/null 2>&1; echo $?')"
# 1.16: Ausgabe des Client-Konfigurators (chrony-Drop-in, mit pool, prefer, NTS, ntsport) nimmt chronyd an.
check "chronyd akzeptiert die Ausgabe des Client-Konfigurators" 0 "$(docker exec "${PREFIX}-a" sh -c 'python3 -c "
import sys; sys.path.insert(0, \"/app\"); import clientconf
p = clientconf.parse_params({\"servers\": \"192.168.1.10,zeit2.heim.lan,fd00::10\", \"shared\": \"zeit.heim.lan\",
    \"fallback\": \"pool.ntp.org\", \"poll\": \"6\", \"nts\": \"1\"}, True)
print(clientconf.chrony_conf(p, 1123, 4461)[\"blocks\"][0][\"code\"])" > /tmp/clientconf.conf && chronyd -p -f /tmp/clientconf.conf >/dev/null 2>&1; echo $?; rm -f /tmp/clientconf.conf')"
CHK=$(docker exec "${PREFIX}-a" python3 -c '
import sys; sys.path.insert(0, "/app"); import confgen
good = open("/etc/chrony/chrony.conf").read()
print(confgen.check_chrony(good), "|", confgen.check_chrony(good + "allow fe80::1%eth0/128\n"))' 2>&1)
contains "Prüfung mit chronyd: gültige Konfiguration angenommen" "$CHK" "None |"
if [[ "$CHK" == "None | None" || "$CHK" != "None |"* ]]; then bad "Prüfung mit chronyd: ungültige Zeile wird erkannt ($CHK)"
else ok "Prüfung mit chronyd: ungültige Zeile wird erkannt"; fi
check "Dashboard antwortet"        200 "$(http http://127.0.0.1:18080/)"
check "Stylesheet wird geliefert"  200 "$(http http://127.0.0.1:18080/static/app.css)"
check "API antwortet"              200 "$(http http://127.0.0.1:18080/api/status)"
check "Verlauf antwortet"          200 "$(http http://127.0.0.1:18080/api/history)"
check "Konfiguration abrufbar"     200 "$(http http://127.0.0.1:18080/api/config)"
check "Metriken antworten"         200 "$(http http://127.0.0.1:18080/metrics)"
check "Unbekannte Route -> 404"    404 "$(http http://127.0.0.1:18080/gibtsnicht)"
check "Kein Ausbruch aus /static"  404 "$(curl -s -o /dev/null -w '%{http_code}' --path-as-is http://127.0.0.1:18080/static/../server.py)"

STATUS=$(curl -s --max-time 10 http://127.0.0.1:18080/api/status)
if python3 -c "
import json, sys
d = json.loads(sys.argv[1])
assert d['chrony_running'], 'chronyd antwortet nicht'
assert d['tracking'].get('stratum') is not None, 'kein Stratum'
assert 'system' in d and 'sources' in d and 'gps' in d and 'ptp' in d, 'Felder fehlen'
" "$STATUS" 2>/dev/null; then ok "API liefert vollständigen Status"; else bad "API-Status unvollständig"; fi
contains "Metrik ntpgui_up vorhanden" "$(curl -s http://127.0.0.1:18080/metrics)" "ntpgui_up 1"
# 1.4 Uhrqualität: Schaltsekunden-Liste aus dem Image, Vollbild-Uhr, Temperatur (im CI meist ohne Sensor).
LEAPJ=$(curl -s --max-time 10 http://127.0.0.1:18080/api/v1/leap)
check "Schaltsekunden: TAI−UTC aus der Liste" 37 "$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get('tai_utc'))" "$LEAPJ" 2>/dev/null)"
check "Schaltsekunden: Prüfsumme der Liste stimmt" True "$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get('hash_ok'))" "$LEAPJ" 2>/dev/null)"
check "Vollbild-Uhr /clock" 200 "$(http http://127.0.0.1:18080/clock)"
TIMEJ=$(curl -s --max-time 10 http://127.0.0.1:18080/api/v1/time)
check "/api/v1/time: t1 ≤ t2" True "$(python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(0 < d['t1'] <= d['t2'])" "$TIMEJ" 2>/dev/null)"
check "Temperatur-API antwortet (auch ohne Sensor)" 200 "$(http http://127.0.0.1:18080/api/v1/temperature)"
contains "Metrik TAI−UTC vorhanden" "$(curl -s http://127.0.0.1:18080/metrics)" "ntpgui_tai_utc_offset_seconds 37"
# 1.4: Update-Hinweis ist ab Werk aus – und dann fragt der Container niemanden.
UPDJ=$(curl -s --max-time 10 http://127.0.0.1:18080/api/v1/update)
check "Update-Hinweis ab Werk aus" "False None" "$(python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(d['enabled'], d['next_check'])" "$UPDJ" 2>/dev/null)"
check "Update-Hinweis aus: nie geprüft" "None" "$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['last_attempt'])" "$UPDJ" 2>/dev/null)"
# 1.4: Übersicht bekommt Kurzfassungen für Schaltsekunden-Liste und Benachrichtigungen.
STATJ=$(curl -s --max-time 10 http://127.0.0.1:18080/api/v1/status)
check "Status: Schaltsekunden-Kurzfassung (TAI−UTC)" 37 "$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['leap']['tai_utc'])" "$STATJ" 2>/dev/null)"
check "Status: ohne Kanal keine Benachrichtigung" "0 0" "$(python3 -c "import json,sys; n=json.loads(sys.argv[1])['notify']; print(n['channels'], n['enabled'])" "$STATJ" 2>/dev/null)"
METRICS_A=$(curl -s http://127.0.0.1:18080/metrics)
contains "Metrik ntpgui_info mit Version" "$METRICS_A" 'ntpgui_info{version="'
contains "Metrik ntpgui_sources_usable vorhanden" "$METRICS_A" "ntpgui_sources_usable"
check "Ohne Update-Hinweis keine Update-Metrik" 0 "$(grep -c '^ntpgui_update_available' <<<"$METRICS_A")"
# Absichtlich gestoppte Dienste (GPS/PTP aus, DNS-Modus system) zählen nicht als Ausfall.
contains "gpsd aus: ntpgui_service_enabled 0" "$METRICS_A" 'ntpgui_service_enabled{service="gpsd"} 0'
contains "chronyd: ntpgui_service_enabled 1" "$METRICS_A" 'ntpgui_service_enabled{service="chronyd"} 1'
check "Ab Werk kein Dienst eingeschaltet und gestoppt" 0 "$(python3 -c "
import re, sys
t = sys.stdin.read()
up = dict(re.findall(r'^ntpgui_service_up\{service=\"([^\"]+)\"\} (\d)$', t, re.M))
on = dict(re.findall(r'^ntpgui_service_enabled\{service=\"([^\"]+)\"\} (\d)$', t, re.M))
print(sum(1 for n in up if up[n] == '0' and on.get(n) == '1'))" <<<"$METRICS_A")"

echo
echo "1a) Rechte im Container (1.9): Dashboard ohne root, keine SUID-Programme"
WEBPID=$(docker exec "${PREFIX}-a" pgrep -f -o '^python3 /app/server.py')
check "Dashboard läuft nicht als root (Benutzer ntpgui)" ntpgui "$(docker exec "${PREFIX}-a" ps -o user= -p "$WEBPID" | tr -d ' ')"
WEBST=$(docker exec "${PREFIX}-a" cat "/proc/${WEBPID}/status")
check "Dashboard: no-new-privs" 1 "$(awk '/^NoNewPrivs:/ {print $2}' <<<"$WEBST")"
check "Dashboard: nur CAP_NET_RAW (Client-Messung)" 0000000000002000 "$(awk '/^CapEff:/ {print $2}' <<<"$WEBST")"
check "Dashboard: kein SYS_TIME in der Begrenzungsmenge" 0000000000002000 "$(awk '/^CapBnd:/ {print $2}' <<<"$WEBST")"
check "chronyd läuft als _chrony" _chrony "$(docker exec "${PREFIX}-a" ps -o user= -C chronyd | tr -d ' ')"
check "Keine SUID-/SGID-Programme im Image" "" "$(docker exec "${PREFIX}-a" find / -xdev -type f -perm /6000 2>/dev/null)"
check "Datenverzeichnis gehört ntpgui" "ntpgui 700" "$(docker exec "${PREFIX}-a" stat -c '%U %a' /var/lib/chrony/ntp-gui)"
check "Kommando-Socket nur für _chrony (Gruppe)" "_chrony:_chrony 770" "$(docker exec "${PREFIX}-a" stat -c '%U:%G %a' /run/chrony)"
check "Dashboard kann RUN_DIR des Supervisors nicht beschreiben" 1 \
  "$(docker exec -u ntpgui "${PREFIX}-a" sh -c 'touch /run/ntp-gui/probe 2>/dev/null; echo $?')"
check "Dashboard kann /etc/chrony nicht beschreiben" 1 \
  "$(docker exec -u ntpgui "${PREFIX}-a" sh -c 'touch /etc/chrony/probe 2>/dev/null; echo $?')"

echo
echo "1b) Log, Ereignisse, Diagnosepaket, Client-Messung (1.3)"
LOGJSON=$(curl -s --max-time 10 'http://127.0.0.1:18080/api/logs?lines=500')
if python3 -c "
import json, sys
d = json.loads(sys.argv[1])
assert d['available'], 'Logdatei fehlt'
texts = [l['text'] for l in d['lines']]
assert any(t.startswith('[') and '] starte: ' in t for t in texts), 'keine Supervisor-Zeilen'
assert any('chronyd' in t for t in texts), 'chronyd fehlt im Log'
" "$LOGJSON" 2>/dev/null; then ok "/api/logs liefert Zeilen des Supervisors"; else bad "/api/logs ohne Supervisor-Zeilen"; fi
contains "Log-Filter nach Text" "$(curl -s 'http://127.0.0.1:18080/api/logs?q=Dashboard&lines=5')" '"source": "web"'
STARTUP=""
for _ in $(seq 1 20); do
  STARTUP=$(curl -s --max-time 5 'http://127.0.0.1:18080/api/events?kinds=startup' \
    | python3 -c "import json,sys; print(sum(1 for e in json.load(sys.stdin)['events'] if e['source']=='supervisor'))" 2>/dev/null)
  [[ "$STARTUP" =~ ^[1-9] ]] && break
  sleep 1
done
if [[ "$STARTUP" =~ ^[1-9] ]]; then ok "Ereignisprotokoll enthält den Start (vom Supervisor)"; else bad "Start-Ereignis fehlt (${STARTUP:-keins})"; fi
HDRS=$(curl -s --max-time 30 -D - -o "$DIAG_DIR/paket.tar.gz" 'http://127.0.0.1:18080/api/diagnostics/bundle?clients=1')
contains "Diagnosepaket als Download" "$HDRS" 'attachment; filename="ntp-gui-diagnose-'
if tar -tzf "$DIAG_DIR/paket.tar.gz" >"$DIAG_DIR/liste.txt" 2>/dev/null; then ok "Diagnosepaket ist ein gültiges tar.gz"; else bad "Diagnosepaket ist kein gültiges tar.gz"; fi
contains "Diagnosepaket enthält MANIFEST.txt" "$(cat "$DIAG_DIR/liste.txt")" "/MANIFEST.txt"
mkdir -p "$DIAG_DIR/x" && tar -xzf "$DIAG_DIR/paket.tar.gz" -C "$DIAG_DIR/x" 2>/dev/null
CIP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "${PREFIX}-a")
CMAC=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.MacAddress}}{{end}}' "${PREFIX}-a")
CHOST=$(docker exec "${PREFIX}-a" hostname)
LEAKS=$(python3 - "$DIAG_DIR/x" "$CIP" "$CMAC" "$CHOST" <<'PY'
import ipaddress, os, re, sys
root, ip, mac, host = sys.argv[1:5]
found = []
for dp, _, files in os.walk(root):
    for name in files:
        text = open(os.path.join(dp, name), encoding="utf-8", errors="replace").read()
        for needle in (ip, mac, host):
            if needle and needle.lower() in text.lower():
                found.append(f"{name}: {needle}")
        if re.search(r'"(lat|lon|alt|azimuth|elevation|az|el)"\s*:\s*-?\d', text):
            found.append(f"{name}: Koordinaten/Satellitenwinkel")
        for m in re.finditer(r"(?<![\w.:])(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}(?![\w:])", text):
            if int(m.group(0)[:2], 16) & 1 == 0 and m.group(0) not in ("00:00:00:00:00:00",):
                found.append(f"{name}: MAC {m.group(0)}")
        for m in re.finditer(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?![\w.])", text):
            try:
                addr = ipaddress.ip_address(m.group(1))
            except ValueError:
                continue
            if addr.is_global:
                found.append(f"{name}: öffentliche IP {addr}")
print("; ".join(found[:10]))
PY
)
check "Diagnosepaket ohne Koordinaten, MAC, öffentliche/eigene IP, Hostname" "" "$LEAKS"
PREVIEW=$(curl -s --max-time 30 'http://127.0.0.1:18080/api/diagnostics/preview')
contains "Vorschau zeigt, was entfernt wurde" "$PREVIEW" '"removed"'
# Hintergrund-Auftrag (die Seite): Antwort nach höchstens ~10 s, fertig oder 202 mit job; dann abfragen.
JOBV=$(curl -s --max-time 20 'http://127.0.0.1:18080/api/diagnostics/preview?clients=1&async=1')
for _ in $(seq 1 30); do
  JOBID=$(python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(d.get('job','') if d.get('pending') else '')" "$JOBV" 2>/dev/null)
  [ -z "$JOBID" ] && break
  sleep 2
  JOBV=$(curl -s --max-time 20 "http://127.0.0.1:18080/api/diagnostics/preview?job=$JOBID")
done
contains "Vorschau als Hintergrund-Auftrag wird fertig" "$JOBV" '"reuse"'
REUSE=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['reuse'])" "$JOBV" 2>/dev/null)
check "Download nimmt das Paket der Vorschau" 200 "$(http --max-time 10 "http://127.0.0.1:18080/api/diagnostics/bundle?clients=1&reuse=$REUSE")"
# Pi-Zustand (T4): im Container ohne Pi-sysfs keine Karte, keine Fehlermeldung, nur gelesen.
HWJ=$(curl -s --max-time 30 http://127.0.0.1:18080/api/hardware)
check "Pi-Zustand: ohne Pi keine Karte" "False" "$(python3 -c "import json,sys; print(bool((json.loads(sys.argv[1]).get('pistate') or {}).get('available')))" "$HWJ" 2>/dev/null)"
check "Pi-Zustand: keine Fehler im Log" "0" "$(docker logs "${PREFIX}-a" 2>&1 | grep -ci 'pistate\|get_throttled' || true)"
check "Ungültiger Merker -> 409 statt langem Bau" 409 "$(http 'http://127.0.0.1:18080/api/diagnostics/bundle?clients=1&reuse=falsch')"
check "Unbekannter Auftrag -> 404" 404 "$(http 'http://127.0.0.1:18080/api/diagnostics/preview?job=gibtsnicht')"
CM=$(curl -s --max-time 10 http://127.0.0.1:18080/api/clients/offsets)
if python3 -c "
import json, sys
d = json.loads(sys.argv[1])
assert isinstance(d['available'], bool)
assert d['available'] or (d.get('reason') or '').strip(), 'nicht verfügbar, aber ohne Begründung'
if d['available']:
    assert d['running'] and d['port'] == 10123, d
" "$CM" 2>/dev/null; then ok "Client-Messung meldet Zustand im Bridge-Netz verständlich (available=$(python3 -c "import json,sys;print(json.loads(sys.argv[1])['available'])" "$CM" 2>/dev/null))"
else bad "Client-Messung: unklare Antwort ($CM)"; fi

# Clients 2.0: Detailseite, Netzüberblick, eigene Namen, Nachmessen nur im LAN.
check "Clients: Netzüberblick antwortet" 200 "$(http http://127.0.0.1:18080/api/v1/clients/overview)"
CJ=(-H 'Content-Type: application/json' -H 'X-NTP-GUI: 1')
check "Clients: Name für ungültige Adresse abgelehnt" 422 "$(http "${CJ[@]}" -d '{"ip":"kein;ip","name":"x"}' http://127.0.0.1:18080/api/clients/meta)"
check "Clients: Name gespeichert" 200 "$(http "${CJ[@]}" -d '{"ip":"127.0.0.1","name":"Container Selbsttest"}' http://127.0.0.1:18080/api/clients/meta)"
contains "Clients: Name erscheint in der Liste" "$(curl -s --max-time 10 http://127.0.0.1:18080/api/clients/offsets)" 'Container Selbsttest'
check "Clients: Nachmessen öffentlicher Adressen abgelehnt" 422 "$(http "${CJ[@]}" -d '{"ip":"8.8.8.8"}' http://127.0.0.1:18080/api/clients/probe)"
check "Clients: Nachmessen über 6to4 (öffentliche IPv4 darin) abgelehnt" 422 "$(http "${CJ[@]}" -d '{"ip":"2002:808:808::1"}' http://127.0.0.1:18080/api/clients/probe)"
check "Clients: Nachmessen link-lokaler IPv6 abgelehnt" 422 "$(http "${CJ[@]}" -d '{"ip":"fe80::1"}' http://127.0.0.1:18080/api/clients/probe)"
check "Clients: Detail einer unbekannten Adresse -> 404" 404 "$(http 'http://127.0.0.1:18080/api/clients/detail?ip=192.0.2.77')"
# Fehlersuche „Mein Gerät bekommt keine Zeit“ (1.11): echter chronyd lauscht, Namen werden abgelehnt.
TS=$(curl -s --max-time 10 'http://127.0.0.1:18080/api/clients/troubleshoot?ip=192.168.1.77')
check "Fehlersuche: chronyd lauscht laut Socket-Liste" "ok" "$(python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(next(c['status'] for c in d['checks'] if c['key']=='listen'))" "$TS" 2>/dev/null)"
check "Fehlersuche: genau ein Befund" "True" "$(python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(isinstance(d['verdict'], dict) and bool(d['verdict']['title']))" "$TS" 2>/dev/null)"
check "Fehlersuche: Name statt Adresse -> 400" 400 "$(http 'http://127.0.0.1:18080/api/clients/troubleshoot?ip=pool.ntp.org')"
docker exec "${PREFIX}-a" python3 -c '
import socket, struct, time
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(0.5)
for _ in range(3):
    t = time.time() + 2208988800
    s.sendto(bytes([0x23]) + bytes(39) + struct.pack("!II", int(t), int((t % 1) * 2**32)), ("127.0.0.1", 10123))
    try: s.recv(100)
    except OSError: pass
    time.sleep(0.3)' 2>/dev/null
DETAIL=""
for _ in 1 2 3 4 5 6; do
  DETAIL=$(curl -s --max-time 10 'http://127.0.0.1:18080/api/clients/detail?ip=127.0.0.1')
  grep -q '"measurable_reason"' <<<"$DETAIL" && break
  sleep 1
done
if grep -q '"available": true' <<<"$CM" || grep -q '"available":true' <<<"$CM"; then
  contains "Clients: Detailseite eines gemessenen Geräts mit Vermutung zur Software" "$DETAIL" '"software"'
  contains "Clients: Reverse-DNS ab Werk aus" "$DETAIL" 'In den Einstellungen ausgeschaltet'
else
  ok "Clients: Detailseite übersprungen (Messung im Container nicht verfügbar)"
fi

# Clients 3 (1.5): Gruppen, Regeln, Uhrgüte, Gerätepass – alles lokal, Eingaben per Allowlist.
check "Clients 3: Gruppe mit ungültigem Netz abgelehnt" 422 "$(http "${CJ[@]}" -d '{"name":"x","network":"10.0.0.0/24; rm -rf /"}' http://127.0.0.1:18080/api/clients/groups)"
check "Clients 3: Gruppe angelegt" 200 "$(http "${CJ[@]}" -d '{"name":"Loopback","network":"127.0.0.0/8"}' http://127.0.0.1:18080/api/clients/groups)"
contains "Clients 3: Gruppenansicht nennt die Gruppe" "$(curl -s --max-time 10 'http://127.0.0.1:18080/api/v1/clients/groups?by=group')" '"Loopback"'
check "Clients 3: Regel mit ungültiger Software abgelehnt" 422 "$(http "${CJ[@]}" -d '{"ip":"127.0.0.1","expect":"evil"}' http://127.0.0.1:18080/api/clients/rules)"
check "Clients 3: Regel gespeichert" 200 "$(http "${CJ[@]}" -d '{"ip":"127.0.0.1","silent_h":6,"mute":true}' http://127.0.0.1:18080/api/clients/rules)"
check "Clients 3: Uhrgüte antwortet" 200 "$(http http://127.0.0.1:18080/api/v1/clients/quality)"
if grep -q '"measurable_reason"' <<<"$DETAIL"; then
  check "Clients 3: Gerätepass antwortet" 200 "$(http 'http://127.0.0.1:18080/api/v1/clients/pass?ip=127.0.0.1')"
  SHARE=$(curl -s --max-time 20 'http://127.0.0.1:18080/api/clients/pass?ip=127.0.0.1&share=1')
  contains "Clients 3: gefilterte Kopie des Steckbriefs" "$SHARE" 'Steckbrief (ntp-gui)'
  if grep -q 'Container Selbsttest' <<<"$SHARE"; then bad "Clients 3: eigener Name in der gefilterten Kopie"
  else ok "Clients 3: eigener Name nicht in der gefilterten Kopie"; fi
else
  ok "Clients 3: Gerätepass übersprungen (Messung im Container nicht verfügbar)"
fi

# Benachrichtigungen: Webhook an ein Ziel im Container, Token nie in der Antwort, keine Weiterleitung.
docker exec -d "${PREFIX}-a" python3 -c '
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/umleitung":
            self.send_response(302); self.send_header("Location", "http://127.0.0.1:18999/hook"); self.end_headers(); return
        open("/tmp/notify-sink.log", "ab").write(self.path.encode() + b" " + body + b"\n")
        self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", 18999), H).serve_forever()'
sleep 1
J=(-H 'Content-Type: application/json' -H 'X-NTP-GUI: 1')
NCH=$(curl -s --max-time 10 "${J[@]}" -d '{"name":"CT","type":"webhook","url":"http://127.0.0.1:18999/hook","secret":"CtGeheim42"}' \
  http://127.0.0.1:18080/api/notify/channels)
NID=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['channel']['id'])" "$NCH" 2>/dev/null)
check "Benachrichtigung: Kanal angelegt" 1 "$([[ -n "$NID" ]] && echo 1 || echo 0)"
check "Benachrichtigung: ftp:// abgelehnt" 422 "$(http "${J[@]}" -d '{"name":"x","type":"webhook","url":"ftp://x.lan/"}' http://127.0.0.1:18080/api/notify/channels)"
NTEST=$(curl -s --max-time 15 "${J[@]}" -d "{\"id\":\"$NID\"}" http://127.0.0.1:18080/api/notify/test)
contains "Benachrichtigung: Testnachricht zugestellt" "$NTEST" '"ok": true'
contains "Benachrichtigung: Ziel hat die Nachricht" "$(docker exec "${PREFIX}-a" cat /tmp/notify-sink.log 2>/dev/null)" '"test":true'
check "Benachrichtigung: Token nie in der API" 0 "$(curl -s http://127.0.0.1:18080/api/notify | grep -c CtGeheim42)"
check "Benachrichtigung: Status per /api/v1" 200 "$(http http://127.0.0.1:18080/api/v1/notify/status)"
check "Benachrichtigung: Metadaten-Adresse als Ziel abgelehnt" 422 "$(http "${J[@]}" -d '{"name":"x","type":"webhook","url":"http://169.254.169.254/latest"}' http://127.0.0.1:18080/api/notify/channels)"
check "Benachrichtigung: Test-Knopf gebremst" 429 "$(http "${J[@]}" -d "{\"id\":\"$NID\"}" http://127.0.0.1:18080/api/notify/test)"
sleep 6   # Bremse je Kanal: 5 s
curl -s --max-time 10 "${J[@]}" -d "{\"id\":\"$NID\",\"url\":\"http://127.0.0.1:18999/umleitung\"}" http://127.0.0.1:18080/api/notify/channels >/dev/null
contains "Benachrichtigung: Weiterleitung wird nicht befolgt" \
  "$(curl -s --max-time 15 "${J[@]}" -d "{\"id\":\"$NID\"}" http://127.0.0.1:18080/api/notify/test)" 'Weiterleitung abgelehnt'
check "Benachrichtigung: nach 302 keine zweite Anfrage" 1 "$(docker exec "${PREFIX}-a" grep -c '"test":true' /tmp/notify-sink.log)"
http "${J[@]}" -d "{\"id\":\"$NID\"}" http://127.0.0.1:18080/api/notify/channels/delete >/dev/null

echo
echo "1c) Schutz vor DNS-Rebinding (ohne Passwort)"
A=http://127.0.0.1:18080
check "Fremder Host-Name: Dashboard 403"   403 "$(http -H 'Host: attacker.example' "$A/")"
check "Fremder Host-Name: API 403"         403 "$(http -H 'Host: attacker.example:18080' "$A/api/status")"
check ".fritz.box ist nicht automatisch lokal" 403 "$(http -H 'Host: pi.fritz.box' "$A/api/status")"
check "healthz mit fremdem Host bleibt offen" 200 "$(http -H 'Host: attacker.example' "$A/healthz")"
RZ=$(http -H 'Host: attacker.example' "$A/readyz")
if [[ "$RZ" == 200 || "$RZ" == 503 ]]; then ok "readyz mit fremdem Host bleibt offen ($RZ)"; else bad "readyz mit fremdem Host: $RZ"; fi
check "Container-IP als Host erlaubt"     200 "$(http -H "Host: $CIP:8080" "$A/api/status")"
check "localhost als Host erlaubt"        200 "$(http -H 'Host: localhost:18080' "$A/api/status")"
check "*.local als Host erlaubt"          200 "$(http -H 'Host: zeitserver.local' "$A/api/status")"
contains "403 erklärt WEB_ALLOWED_HOSTS"  "$(curl -s -H 'Host: attacker.example' "$A/api/status")" "WEB_ALLOWED_HOSTS"
# Ein überlanger Host-Name landet (bereinigt) im Log – der Export darf daran nicht scheitern.
LONGHOST="$(printf 'a%.0s' $(seq 1 64)).attacker.de"
check "Überlanger Host-Name abgewiesen"   403 "$(http -H "Host: $LONGHOST" "$A/api/status")"
for _ in $(seq 1 10); do
  grep -qF "<ungültig>" <<<"$(docker exec "${PREFIX}-a" tail -n 50 /run/ntp-gui/ntp-gui.log 2>/dev/null)" && break
  sleep 1
done
contains "Log nennt den abgewiesenen Namen nur bereinigt" "$(docker exec "${PREFIX}-a" tail -n 50 /run/ntp-gui/ntp-gui.log 2>/dev/null)" "<ungültig>"
check "Diagnose-Vorschau trotz fremdem Log-Eintrag" 200 "$(http --max-time 30 "$A/api/diagnostics/preview")"
# 1.5.1: „Erlaubte Namen“ im Dashboard – wirkt sofort, streng geprüft, „*“ nur per Umgebung.
check "Erlaubte Namen: speichern" 200 \
  "$(http "${J[@]}" -d '{"changes":{"web_allowed_hosts":["wanduhr.example.org","*.mein-dorf.example"]}}' "$A/api/settings")"
check "Erlaubte Namen: Name sofort erlaubt"  200 "$(http -H 'Host: wanduhr.example.org' "$A/api/status")"
check "Erlaubte Namen: *.domain erlaubt"     200 "$(http -H 'Host: pi.mein-dorf.example:18080' "$A/api/status")"
check "Erlaubte Namen: anderer Name weiter 403" 403 "$(http -H 'Host: attacker.example' "$A/api/status")"
check "Erlaubte Namen: „*“ abgelehnt"        422 "$(http "${J[@]}" -d '{"changes":{"web_allowed_hosts":["*"]}}' "$A/api/settings")"
check "Erlaubte Namen: Speichern über fremden Namen 403" 403 \
  "$(http "${J[@]}" -H 'Host: attacker.example' -d '{"changes":{"web_allowed_hosts":["attacker.example"]}}' "$A/api/settings")"
contains "Erlaubte Namen: im Export" "$(curl -s --max-time 10 "$A/api/settings/export")" '"wanduhr.example.org"'
http "${J[@]}" -d '{"keys":["web_allowed_hosts"]}' "$A/api/settings/reset" >/dev/null
check "Erlaubte Namen: nach Zurücksetzen wieder 403" 403 "$(http -H 'Host: wanduhr.example.org' "$A/api/status")"
# 1.5.1: Mit clock_public antwortet die Uhr über jeden Namen – ohne Quellennamen; alles andere bleibt geprüft.
http "${J[@]}" -d '{"changes":{"clock_public":true}}' "$A/api/settings" >/dev/null
check "clock_public: /clock über fremden Namen"        200 "$(http -H 'Host: wanduhr.example.org' "$A/clock")"
check "clock_public: clock.js über fremden Namen"      200 "$(http -H 'Host: wanduhr.example.org' "$A/static/js/clock.js")"
check "clock_public: /api/v1/time über fremden Namen"  200 "$(http -H 'Host: wanduhr.example.org' "$A/api/v1/time")"
check "clock_public: fremder Name ohne Quellennamen" "None True" \
  "$(curl -s --max-time 10 -H 'Host: wanduhr.example.org' "$A/api/v1/time" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('source'), d.get('public'))" 2>/dev/null)"
check "clock_public: Dashboard über fremden Namen 403" 403 "$(http -H 'Host: wanduhr.example.org' "$A/")"
check "clock_public: app.js über fremden Namen 403"    403 "$(http -H 'Host: wanduhr.example.org' "$A/static/js/app.js")"
check "clock_public: Status über fremden Namen 403"    403 "$(http -H 'Host: wanduhr.example.org' "$A/api/v1/status")"
http "${J[@]}" -d '{"keys":["clock_public"]}' "$A/api/settings/reset" >/dev/null
check "clock_public aus: /clock über fremden Namen 403" 403 "$(http -H 'Host: wanduhr.example.org' "$A/clock")"

echo
echo "2) NTP-Dienst im Netz"
# Container a antwortet öffentlichen Adressen und liefert ohne Quelle deshalb keine Zeit aus
# (SERVE_UNSYNCED ist dann aus). Für die Abfrage dient ein Container mit den privaten Netzen
# ab Werk, der ohne Quelle im Inselbetrieb antwortet.
docker run -d --name "${PREFIX}-ntp" -p 18189:8080 -e NTP_PORT=10123 -e NTP_POOLS="" -e NTP_SERVERS="" \
  -e OUTBOUND_TARGETS=loopback "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18189/healthz 90 || true
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "${PREFIX}-ntp")
if command -v chronyd >/dev/null 2>&1; then
  QUERY=$(timeout 25 chronyd -Q -t 15 "server $IP port 10123 iburst maxsamples 1" 2>&1)
  contains "Container beantwortet NTP-Anfragen" "$QUERY" "System clock wrong by"
else
  # Ohne chronyd auf dem Host fragt chronyd aus dem Image in einem Wegwerf-Container ab.
  QUERY=$(timeout 40 docker run --rm --entrypoint chronyd "$IMAGE" -Q -t 15 \
    "server $IP port 10123 iburst maxsamples 1" 2>&1)
  contains "Container beantwortet NTP-Anfragen" "$QUERY" "System clock wrong by"
fi
docker rm -f "${PREFIX}-ntp" >/dev/null 2>&1

echo
echo "3) Gemountete Konfiguration und Basic-Auth"
cat > "$CFG_DIR/chrony.conf" <<CONF
local stratum 7
allow 0.0.0.0/0
port 10124
bindcmdaddress /var/run/chrony/chronyd.sock
cmdport 0
CONF
docker run -d --name "${PREFIX}-b" -p 18081:8080 -v "$CFG_DIR:/config:ro" \
  -e WEB_USER=admin -e WEB_PASSWORD='S3hr geheim' "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18081/healthz 90 || true
contains "Eigene Konfiguration wird übernommen" "$(docker logs "${PREFIX}-b" 2>&1)" "verwende gemountete /config/chrony.conf"
STRATUM=$(curl -s -u 'admin:S3hr geheim' http://127.0.0.1:18081/api/status | python3 -c "import json,sys; print(json.load(sys.stdin)['tracking'].get('stratum'))" 2>/dev/null)
check "Stratum aus eigener Konfiguration" 7 "$STRATUM"
check "Ohne Login abgewiesen"   401 "$(http http://127.0.0.1:18081/api/status)"
check "Falsches Passwort abgewiesen" 401 "$(http -u admin:falsch http://127.0.0.1:18081/api/status)"
check "Mit Login erlaubt"       200 "$(http -u 'admin:S3hr geheim' http://127.0.0.1:18081/api/status)"
check "healthz bleibt offen"    200 "$(http http://127.0.0.1:18081/healthz)"
check "Mit Login gilt jeder Host-Name" 200 "$(http -u 'admin:S3hr geheim' -H 'Host: attacker.example' http://127.0.0.1:18081/api/status)"
check "Fremder Host ohne Login: 401" 401 "$(http -H 'Host: attacker.example' http://127.0.0.1:18081/api/status)"
check "Vollbild-Uhr standardmäßig geschützt" 401 "$(http http://127.0.0.1:18081/api/v1/time)"
check "clock_public aus: clockextras.js ohne Login 401" 401 "$(http http://127.0.0.1:18081/static/js/clockextras.js)"
curl -s --max-time 10 -u 'admin:S3hr geheim' -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"changes":{"clock_public":true}}' http://127.0.0.1:18081/api/settings >/dev/null
check "clock_public: /clock ohne Login"        200 "$(http http://127.0.0.1:18081/clock)"
check "clock_public: /api/v1/time ohne Login"  200 "$(http http://127.0.0.1:18081/api/v1/time)"
# 1.10: clock.js importiert clockextras.js – ohne das Modul fiele die ganze Uhr aus. tai_utc (TAI−UTC aus der
# öffentlichen Schaltsekunden-Liste) steht auch ohne Login in /api/v1/time: eine ganze Zahl oder None.
check "clock_public: clockextras.js ohne Login" 200 "$(http http://127.0.0.1:18081/static/js/clockextras.js)"
check "clock_public: tai_utc ohne Login" ok \
  "$(curl -s --max-time 10 http://127.0.0.1:18081/api/v1/time | python3 -c "import json,sys; d=json.load(sys.stdin); v=d.get('tai_utc', 'fehlt'); print('ok' if v is None or (type(v) is int and 10 <= v <= 100) else v)" 2>/dev/null)"
check "clock_public: app.js bleibt geschützt" 401 "$(http http://127.0.0.1:18081/static/js/app.js)"
check "clock_public: Status bleibt geschützt"  401 "$(http http://127.0.0.1:18081/api/v1/status)"
check "clock_public: kein Quellenname ohne Login" None \
  "$(curl -s --max-time 10 http://127.0.0.1:18081/api/v1/time | python3 -c "import json,sys; print(json.load(sys.stdin).get('source'))" 2>/dev/null)"
check "clock_public: fremder Host ohne Login: 200 (öffentlich)" 200 "$(http -H 'Host: attacker.example' http://127.0.0.1:18081/api/v1/time)"
check "clock_public: fremder Host, Status weiter 401" 401 "$(http -H 'Host: attacker.example' http://127.0.0.1:18081/api/v1/status)"
check "clock_public: angemeldet nicht öffentlich" False \
  "$(curl -s --max-time 10 -u 'admin:S3hr geheim' http://127.0.0.1:18081/api/v1/time | python3 -c "import json,sys; print(json.load(sys.stdin).get('public'))" 2>/dev/null)"

echo
echo "3b) API-Schlüssel und /api/v1"
B=http://127.0.0.1:18081
LOGIN=(-u 'admin:S3hr geheim' -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1')
token_of() { python3 -c "import json,sys; print(json.load(sys.stdin).get('token',''))" 2>/dev/null; }
READ_KEY=$(curl -s --max-time 15 "${LOGIN[@]}" -d '{"name":"Monitoring","scope":"read"}' "$B/api/apikeys" | token_of)
ADMIN_KEY=$(curl -s --max-time 15 "${LOGIN[@]}" -d '{"name":"Automatisierung","scope":"admin"}' "$B/api/apikeys" | token_of)
if [[ "$READ_KEY" == ntpg_* && "$ADMIN_KEY" == ntpg_* ]]; then ok "Schlüssel werden angelegt"; else bad "Schlüssel nicht angelegt"; fi
JSON=(-H 'Content-Type: application/json')
check "read-Schlüssel: GET erlaubt"            200 "$(http -H "Authorization: Bearer $READ_KEY" "$B/api/v1/status")"
check "read-Schlüssel: /metrics erlaubt"       200 "$(http -H "Authorization: Bearer $READ_KEY" "$B/metrics")"
check "read-Schlüssel: POST abgewiesen"        403 "$(http -X POST -H "Authorization: Bearer $READ_KEY" "${JSON[@]}" -d '{"values":{"web_title":"x"}}' "$B/api/v1/settings")"
check "admin-Schlüssel: POST erlaubt (ohne X-NTP-GUI)" 200 "$(http -X POST -H "Authorization: Bearer $ADMIN_KEY" "${JSON[@]}" -d '{"values":{"web_refresh_seconds":7}}' "$B/api/v1/settings")"
check "admin-Schlüssel: keine Schlüssel ausstellen" 403 "$(http -X POST -H "Authorization: Bearer $ADMIN_KEY" "${JSON[@]}" -d '{"name":"x","scope":"admin"}' "$B/api/apikeys")"
check "admin-Schlüssel: Passwort nicht änderbar" 403 "$(http -X POST -H "Authorization: Bearer $ADMIN_KEY" "${JSON[@]}" -d '{"clear":true}' "$B/api/auth")"
check "Falscher Schlüssel abgewiesen"         401 "$(http -H 'Authorization: Bearer ntpg_AAAAAAAAbbbbbbbbbbbbbbbbbbbbbbbb' "$B/api/v1/status")"
KEY_ID=${READ_KEY:5:8}
check "Schlüssel widerrufen" 200 "$(http -X POST "${LOGIN[@]}" -d "{\"id\":\"$KEY_ID\"}" "$B/api/apikeys/revoke")"
check "Widerrufener Schlüssel abgewiesen"     401 "$(http -H "Authorization: Bearer $READ_KEY" "$B/api/v1/status")"
SAME=$(python3 -c "
import json, sys
a, b = json.loads(sys.argv[1]), json.loads(sys.argv[2])
print(sorted(a) == sorted(b))" "$(curl -s -u 'admin:S3hr geheim' "$B/api/status")" "$(curl -s -H "Authorization: Bearer $ADMIN_KEY" "$B/api/v1/status")" 2>/dev/null)
check "/api/v1/status hat dieselben Schlüssel wie /api/status" True "$SAME"
contains "GET /api/v1 beschreibt die Endpunkte" "$(curl -s -u 'admin:S3hr geheim' "$B/api/v1")" '"path": "/api/v1/status"'
contains "Instanz-Kennung abrufbar" "$(curl -s -H "Authorization: Bearer $ADMIN_KEY" "$B/api/v1/instance")" '"instance_id"'
# 1.15: CSV-Export und Bericht brauchen das Recht „read“; ein Schlüssel „nur Status für meine Server“ bekommt 403.
SUM_KEY=$(curl -s --max-time 15 "${LOGIN[@]}" -d '{"name":"Verbund","scope":"summary"}' "$B/api/apikeys" | token_of)
CSV_KEY=$(curl -s --max-time 15 "${LOGIN[@]}" -d '{"name":"Tabelle","scope":"read"}' "$B/api/apikeys" | token_of)
if [[ "$SUM_KEY" == ntpg_* && "$CSV_KEY" == ntpg_* ]]; then ok "Schlüssel summary und read für CSV angelegt"; else bad "Schlüssel für CSV nicht angelegt"; fi
check "summary-Schlüssel: Kurzzustand erlaubt"  200 "$(http -H "Authorization: Bearer $SUM_KEY" "$B/api/v1/summary")"
check "summary-Schlüssel: /api/report abgewiesen" 403 "$(http -H "Authorization: Bearer $SUM_KEY" "$B/api/report")"
check "summary-Schlüssel: CSV-Export abgewiesen" 403 "$(http -H "Authorization: Bearer $SUM_KEY" "$B/api/history?format=csv")"
# 1.16: Prüf-Endpunkt fürs Monitoring – Recht „check“ darf nur GET /api/v1/check, „summary“ diesen nicht.
CHK_KEY=$(curl -s --max-time 15 "${LOGIN[@]}" -d '{"name":"Monitoring","scope":"check"}' "$B/api/apikeys" | token_of)
if [[ "$CHK_KEY" == ntpg_* ]]; then ok "Schlüssel check angelegt"; else bad "Schlüssel check nicht angelegt"; fi
check "check-Schlüssel: Prüf-Endpunkt erlaubt"     200 "$(http -H "Authorization: Bearer $CHK_KEY" "$B/api/v1/check")"
check "check-Schlüssel: /api/v1/summary abgewiesen" 403 "$(http -H "Authorization: Bearer $CHK_KEY" "$B/api/v1/summary")"
check "check-Schlüssel: /api/v1/status abgewiesen"  403 "$(http -H "Authorization: Bearer $CHK_KEY" "$B/api/v1/status")"
check "check-Schlüssel: /metrics abgewiesen"        403 "$(http -H "Authorization: Bearer $CHK_KEY" "$B/metrics")"
check "summary-Schlüssel: Prüf-Endpunkt abgewiesen" 403 "$(http -H "Authorization: Bearer $SUM_KEY" "$B/api/v1/check")"
check "Prüf-Endpunkt ohne Schlüssel: 401"          401 "$(http "$B/api/v1/check")"
CHK_LINE=$(curl -s --max-time 15 -H "Authorization: Bearer $CHK_KEY" "$B/api/v1/check")
if grep -qE '^(OK|WARNING|CRITICAL|UNKNOWN) – [^|]+ \| offset=' <<<"$CHK_LINE"; then ok "Prüf-Endpunkt: Zeile im Nagios-Stil"; else bad "Prüf-Endpunkt: unerwartete Zeile »$CHK_LINE«"; fi
CHK_JSON=$(curl -s --max-time 15 -H "Authorization: Bearer $CHK_KEY" "$B/api/v1/check?format=json" | python3 -c "
import json, sys
d = json.load(sys.stdin)
print(d['status'] in (0, 1, 2, 3) and d['label'] in ('OK', 'WARNING', 'CRITICAL', 'UNKNOWN') and 'title' not in d)" 2>/dev/null)
check "Prüf-Endpunkt: JSON mit status 0–3" True "$CHK_JSON"
# 1.16: Sicherung abholen lassen – Recht „backup“ darf nur Download und Liste, je Schlüssel eine Abholung je Minute.
BAK_KEY=$(curl -s --max-time 15 "${LOGIN[@]}" -d '{"name":"NAS","scope":"backup"}' "$B/api/apikeys" | token_of)
if [[ "$BAK_KEY" == ntpg_* ]]; then ok "Schlüssel backup angelegt"; else bad "Schlüssel backup nicht angelegt"; fi
( umask 077; printf 'Authorization: Bearer %s\n' "$BAK_KEY" > "$DIAG_DIR/backup.header" )
check "backup-Schlüssel: Liste erlaubt"          200 "$(http -H @"$DIAG_DIR/backup.header" "$B/api/v1/backup/list")"
check "backup-Schlüssel: Download erlaubt"       200 "$(curl -s --max-time 60 -o "$DIAG_DIR/abgeholt.tar.gz" -w '%{http_code}' -H @"$DIAG_DIR/backup.header" "$B/api/v1/backup")"
check "backup-Schlüssel: zweite Abholung 429"    429 "$(http -H @"$DIAG_DIR/backup.header" "$B/api/v1/backup")"
check "backup-Schlüssel: Zurückspielen 403"      403 "$(http -X POST -H @"$DIAG_DIR/backup.header" -H 'Content-Type: application/gzip' --data-binary @"$DIAG_DIR/abgeholt.tar.gz" "$B/api/v1/restore/preview")"
check "backup-Schlüssel: Einstellungen 403"      403 "$(http -H @"$DIAG_DIR/backup.header" "$B/api/v1/settings")"
check "backup-Schlüssel: Status 403"             403 "$(http -H @"$DIAG_DIR/backup.header" "$B/api/v1/status")"
check "backup-Schlüssel: Einstellungen ändern 403" 403 "$(http -X POST -H @"$DIAG_DIR/backup.header" "${JSON[@]}" -d '{"values":{}}' "$B/api/v1/settings")"
check "read-Schlüssel: Sicherung weiter 403"     403 "$(http -H "Authorization: Bearer $CSV_KEY" "$B/api/v1/backup/list")"
awk '/^```python$/{f=1;next} /^```$/{if(f)exit} f' "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/docs/integrationen/sicherung-abholen.md" > "$DIAG_DIR/pruefen.py"
check "abgeholte Sicherung besteht die Prüfung" ok "$(python3 -I "$DIAG_DIR/pruefen.py" "$DIAG_DIR/abgeholt.tar.gz" 2>&1)"
contains "abgeholte Sicherung ohne den Schlüssel" "$(if tar -xzOf "$DIAG_DIR/abgeholt.tar.gz" 2>/dev/null | grep -aqF "$BAK_KEY"; then echo enthalten; else echo frei; fi)" "frei"
BAK_EVENTS=$(curl -s --max-time 10 "${LOGIN[@]}" "$B/api/v1/events?kinds=backup" | python3 -c "
import json, sys
print(sum(1 for e in json.load(sys.stdin)['events'] if (e.get('data') or {}).get('subject') == 'pickup' and e['level'] == 'info'))" 2>/dev/null)
check "Ereignis je Abholung (genau eins)" 1 "$BAK_EVENTS"
CSV_HEAD=$(curl -s --max-time 15 -D - -o "$DIAG_DIR/verlauf.csv" -H "Authorization: Bearer $CSV_KEY" "$B/api/v1/history?format=csv")
contains "CSV-Export: Status 200"            "$CSV_HEAD" " 200"
contains "CSV-Export: text/csv"              "$(grep -i '^content-type:' <<<"$CSV_HEAD")" "text/csv"
contains "CSV-Export: als Datei"             "$(grep -i '^content-disposition:' <<<"$CSV_HEAD")" "attachment"
check "CSV-Export: feste Kopfzeile" "t,offset_s,freq_ppm,error_bound_s,source_kind,gps_fix_pct,ptp_offset_ns" \
  "$(head -n 1 "$DIAG_DIR/verlauf.csv" 2>/dev/null | tr -d '\r')"
check "CSV-Export: ungültiges sep abgewiesen"  400 "$(http -H "Authorization: Bearer $CSV_KEY" "$B/api/v1/history?format=csv&sep=foo")"
check "CSV-Export: ungültiges step abgewiesen" 400 "$(http -H "Authorization: Bearer $CSV_KEY" "$B/api/v1/history?format=csv&step=abc")"
check "read-Schlüssel: Bericht erlaubt"        200 "$(http -H "Authorization: Bearer $CSV_KEY" "$B/api/v1/report")"
# MQTT ist standardmäßig aus: Metriken 0, keine Verbindung zu den MQTT-Ports 1883/8883 (hex 075B/22B3).
METRICS=$(curl -s --max-time 10 -H "Authorization: Bearer $CSV_KEY" "$B/metrics")
contains "MQTT aus: ntpgui_mqtt_enabled 0"     "$METRICS" "ntpgui_mqtt_enabled 0"
contains "MQTT aus: ntpgui_mqtt_connected 0"   "$METRICS" "ntpgui_mqtt_connected 0"
check "MQTT aus: keine Verbindung zu einem Broker" 0 \
  "$(docker exec "${PREFIX}-b" sh -c "cat /proc/net/tcp /proc/net/tcp6 2>/dev/null | awk '{print \$3}' | grep -ciE ':(075B|22B3)\$'" 2>/dev/null)"
# 1.9: Bremse gegen Passwort-Raten – nach wiederholten Fehlversuchen 429, ein schon geprüfter Zugang bleibt gültig.
for i in 1 2 3 4 5; do LAST=$(http -u "admin:falsch-$i" "$B/api/status"); done
check "Wiederholte Fehlversuche: 429" 429 "$LAST"
contains "Fehlversuch steht im Log" "$(docker logs "${PREFIX}-b" 2>&1)" "Anmeldung fehlgeschlagen von"
check "Geprüfter Zugang bleibt gültig" 200 "$(http -u 'admin:S3hr geheim' "$B/api/status")"

echo
echo "3c) WEB_REQUIRE_AUTH ohne Zugang: gesperrt bis auf /healthz und /readyz"
docker run -d --name "${PREFIX}-u" -p 18097:8080 -e WEB_REQUIRE_AUTH=true -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18097/healthz 90 || true
check "healthz offen"                        200 "$(http http://127.0.0.1:18097/healthz)"
# Ohne Zeitquelle (NTP_POOLS leer) ist der Server nicht bereit: 503, Antwort nur aus Wahrheitswerten.
check "readyz offen, ohne Quelle nicht bereit" 503 "$(http http://127.0.0.1:18097/readyz)"
check "readyz enthält nur Wahrheitswerte" "not_ready chrony synchronised source_selected within_limit" \
  "$(curl -s --max-time 10 http://127.0.0.1:18097/readyz | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.pop('status'), *[k for k, v in d.items() if isinstance(v, bool)])" 2>/dev/null)"
check "Status gesperrt (Einrichtung nötig)"  503 "$(http http://127.0.0.1:18097/api/status)"
check "Passwort setzen gesperrt"             503 "$(http -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' -d '{"user":"x","password":"lang-genug-12345"}' http://127.0.0.1:18097/api/auth)"
contains "Start-Log warnt" "$(docker logs "${PREFIX}-u" 2>&1)" "WEB_REQUIRE_AUTH=true, aber kein Zugang"
docker rm -f "${PREFIX}-u" >/dev/null 2>&1

echo
echo "3d) WEB_REQUIRE_AUTH mit bekanntem Beispielpasswort: gesperrt wie ohne Zugang"
docker run -d --name "${PREFIX}-pw" -p 18088:8080 -e WEB_REQUIRE_AUTH=true -e WEB_PASSWORD=bitte-aendern \
  -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18088/healthz 90 || true
check "Beispielpasswort: Status gesperrt"      503 "$(http -u admin:bitte-aendern http://127.0.0.1:18088/api/status)"
contains "Start-Log nennt den Grund" "$(docker logs "${PREFIX}-pw" 2>&1)" "zu schwach"
docker rm -f "${PREFIX}-pw" >/dev/null 2>&1

echo
echo "3e) Client-Messung beim Start aus: Einschalten wirkt ohne Neustart"
docker run -d --name "${PREFIX}-cm" -p 18088:8080 --cap-add SYS_TIME -e CLIENTMON=false -e NTP_POOLS="" -e NTP_SERVERS="" \
  -e NTP_PORT=10149 "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18088/healthz 90 || true
MPID=$(docker exec "${PREFIX}-cm" pgrep -f -o '^python3 /app/server.py')
check "Dashboard hat NET_RAW auch bei ausgeschalteter Messung" 0000000000002000 \
  "$(docker exec "${PREFIX}-cm" awk '/^CapEff:/ {print $2}' "/proc/${MPID}/status")"
curl -s -o /dev/null --max-time 10 -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"changes":{"clientmon_enable":true}}' http://127.0.0.1:18088/api/settings
MRUN=""
for ((i = 0; i < 40; i++)); do
  MRUN=$(curl -s --max-time 10 http://127.0.0.1:18088/api/clients/offsets | python3 -c "import json,sys; print(json.load(sys.stdin).get('running'))" 2>/dev/null)
  [[ "$MRUN" == True ]] && break
  sleep 1
done
check "Messung läuft nach dem Einschalten ohne Neustart" True "$MRUN"
check "Hardware-Check sieht SYS_TIME des Containers" True \
  "$(curl -s --max-time 30 http://127.0.0.1:18088/api/hardware | python3 -c "import json,sys; print(json.load(sys.stdin)['permissions']['sys_time'])" 2>/dev/null)"
echo "3f) settings.json keine gewöhnliche Datei: Neuladen hängt nicht"
MDONE=$(docker logs "${PREFIX}-cm" 2>&1 | grep -c "Neustart abgeschlossen" || true)
docker exec -u ntpgui "${PREFIX}-cm" sh -c 'cd /var/lib/chrony/ntp-gui && rm -f settings.json && mkfifo settings.json && echo 1 > /run/ntp-gui/web/reload.request'
MNOW="$MDONE"
for ((i = 0; i < 40; i++)); do
  MNOW=$(docker logs "${PREFIX}-cm" 2>&1 | grep -c "Neustart abgeschlossen" || true)
  (( MNOW > MDONE )) && break
  sleep 1
done
check "Neuladen mit Pipe als settings.json endet" 1 "$(( MNOW > MDONE ? 1 : 0 ))"
contains "Schutzmodus im Log" "$(docker logs "${PREFIX}-cm" 2>&1)" "keine gewöhnliche Datei"
check "chronyd läuft danach" 0 "$(docker exec "${PREFIX}-cm" pgrep -x chronyd >/dev/null; echo $?)"
docker rm -f "${PREFIX}-cm" >/dev/null 2>&1

echo
echo "4) GPS und PTP aktiviert, aber keine Hardware vorhanden"
docker run -d --name "${PREFIX}-c" -p 18082:8080 \
  -e GPS_ENABLE=true -e GPS_DEVICE=/dev/ttyACM0 -e GPS_WAIT_SECONDS=2 \
  -e PTP_ENABLE=true -e NTP_PORT=10125 -e NTP_POOLS="" \
  -e WEB_ALLOWED_HOSTS="zeit.example.org, *.fritz.box" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18082/healthz 90 || true
check "WEB_ALLOWED_HOSTS: eingetragener Name erlaubt" 200 "$(http -H 'Host: zeit.example.org' http://127.0.0.1:18082/api/status)"
check "WEB_ALLOWED_HOSTS: *.fritz.box erlaubt" 200 "$(http -H 'Host: pi.fritz.box' http://127.0.0.1:18082/api/status)"
check "WEB_ALLOWED_HOSTS: anderer Name weiter 403" 403 "$(http -H 'Host: attacker.example' http://127.0.0.1:18082/api/status)"
LOGS=$(docker logs "${PREFIX}-c" 2>&1)
contains "Warnung wegen fehlendem GPS-Gerät" "$LOGS" "/dev/ttyACM0 nicht gefunden"
contains "Warnung wegen fehlendem PTP-Interface" "$LOGS" "keine Netzwerkkarte gewählt"
check "Container läuft trotzdem" running "$(docker inspect -f '{{.State.Status}}' "${PREFIX}-c")"
REFCLOCKS=$(docker exec "${PREFIX}-c" sh -c 'grep -c refclock /etc/chrony/chrony.conf || true')
check "Keine tote Refclock-Zeile" 0 "$REFCLOCKS"

echo
echo "5) Konfiguration, die chronyd ablehnt: kein Start mit kaputtem chronyd"
docker run -d --name "${PREFIX}-d" \
  -e EXTRA_CHRONY_CONF="diese zeile versteht chronyd nicht" \
  -e NTP_PORT=10126 -e NTP_POOLS="" "$IMAGE" >/dev/null
DEAD=0
for _ in $(seq 1 30); do
  if [[ "$(docker inspect -f '{{.State.Status}}' "${PREFIX}-d")" == "exited" ]]; then DEAD=1; break; fi
  sleep 1
done
if [[ "$DEAD" == 1 ]]; then ok "Container beendet sich, statt kaputt weiterzulaufen"; else bad "Container läuft trotz ungültiger Konfiguration weiter"; fi
check "Exit-Code signalisiert Fehler" 1 "$(docker inspect -f '{{.State.ExitCode}}' "${PREFIX}-d")"
LOGS_D=$(docker logs "${PREFIX}-d" 2>&1)
contains "chronyd prüft die Konfiguration vor dem Start" "$LOGS_D" "chronyd lehnt die neue Konfiguration ab"
contains "Log nennt den Grund ohne Pfad der Prüfdatei" "$LOGS_D" "Invalid directive"
contains "Log nennt EXTRA_CHRONY_CONF als Ursache" "$LOGS_D" "Ursache liegt in EXTRA_CHRONY_CONF"
check "Kein Start von chronyd mit abgelehnter Konfiguration" 0 "$(grep -c 'chronyd.*unerwartet beendet' <<<"$LOGS_D" || true)"
docker rm -f "${PREFIX}-d" >/dev/null 2>&1

echo
echo "5b) Dienst stirbt direkt nach dem Start (wait -n hätte das übersehen)"
# Die Zeile besteht die Prüfung (chronyd -p liest nur), chronyd endet aber beim Öffnen des Geräts.
docker run -d --name "${PREFIX}-w" \
  -e EXTRA_CHRONY_CONF="refclock PHC /dev/ptp-fehlt poll 0" \
  -e NTP_PORT=10196 -e NTP_POOLS="" "$IMAGE" >/dev/null
DEAD=0
for _ in $(seq 1 30); do
  if [[ "$(docker inspect -f '{{.State.Status}}' "${PREFIX}-w")" == "exited" ]]; then DEAD=1; break; fi
  sleep 1
done
if [[ "$DEAD" == 1 ]]; then ok "Container beendet sich, statt mit totem chronyd weiterzulaufen"; else bad "Container läuft trotz totem chronyd weiter"; fi
check "Exit-Code signalisiert Fehler (Watchdog)" 1 "$(docker inspect -f '{{.State.ExitCode}}' "${PREFIX}-w")"
LOGS_W=$(docker logs "${PREFIX}-w" 2>&1)
contains "Watchdog meldet den toten Dienst" "$LOGS_W" "Dienst 'chronyd'"
contains "… als unerwartet beendet" "$LOGS_W" "unerwartet beendet"
docker rm -f "${PREFIX}-w" >/dev/null 2>&1

echo
echo "6) Einstellungen über das Dashboard"
docker volume create "${PREFIX}-data" >/dev/null
docker run -d --name "${PREFIX}-e" -p 18083:8080 -v "${PREFIX}-data:/var/lib/chrony" \
  -e NTP_PORT=10127 -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18083/healthz 90 || true
API=http://127.0.0.1:18083/api/settings
post() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST "$@"; }
check "Einstellungen abrufbar" 200 "$(http "$API")"
check "POST ohne CSRF-Header abgewiesen" 403 "$(post -H 'Content-Type: application/json' -d '{"changes":{"web_title":"x"}}' "$API")"
check "POST von fremder Origin abgewiesen" 403 "$(post -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' -H 'Origin: http://evil.example' -d '{"changes":{"web_title":"x"}}' "$API")"
check "Ungültiger Wert abgewiesen" 422 "$(post -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' -d '{"changes":{"allow_networks":["10.0.0.0/8\ncmdallow"]}}' "$API")"
RESULT=$(curl -s --max-time 10 -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"changes":{"local_stratum":8,"web_title":"IT-Uhr"}}' "$API")
contains "Speichern löst Neustart aus" "$RESULT" '"reload_triggered": true'
STATE=""
for _ in $(seq 1 40); do
  STATE=$(curl -s --max-time 5 http://127.0.0.1:18083/api/reload | python3 -c "import json,sys; print(json.load(sys.stdin).get('state'))" 2>/dev/null)
  [[ "$STATE" == "done" || "$STATE" == "error" ]] && break
  sleep 1
done
check "Dienste neu gestartet" done "$STATE"
check "Erzeugte chrony.conf ist gültig" 0 "$(docker exec "${PREFIX}-e" sh -c 'chronyd -p -f /etc/chrony/chrony.conf >/dev/null 2>&1; echo $?')"
contains "chrony.conf enthält neuen Wert" "$(docker exec "${PREFIX}-e" cat /etc/chrony/chrony.conf)" "local stratum 8"
STRATUM=""
for _ in $(seq 1 20); do
  STRATUM=$(curl -s http://127.0.0.1:18083/api/status | python3 -c "import json,sys; print(json.load(sys.stdin)['tracking'].get('stratum'))" 2>/dev/null)
  [[ "$STRATUM" == "8" ]] && break
  sleep 1
done
check "chronyd nutzt neuen Wert" 8 "$STRATUM"
check "Container läuft nach Neustart" running "$(docker inspect -f '{{.State.Status}}' "${PREFIX}-e")"
PERMS=$(docker exec "${PREFIX}-e" stat -c '%U %a' /var/lib/chrony/ntp-gui/settings.json)
check "settings.json nur für den Dashboard-Benutzer lesbar" "ntpgui 600" "$PERMS"
docker rm -f "${PREFIX}-e" >/dev/null 2>&1
# Wie nach einem Update von 1.8: Das Datenverzeichnis gehört root und muss übernommen werden.
docker run --rm -v "${PREFIX}-data:/var/lib/chrony" --entrypoint chown "$IMAGE" -R root:root /var/lib/chrony/ntp-gui
docker run -d --name "${PREFIX}-f" -p 18084:8080 -v "${PREFIX}-data:/var/lib/chrony" \
  -e NTP_PORT=10128 -e NTP_POOLS="" -e WEB_READONLY=true "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18084/healthz 90 || true
contains "Einstellungen überleben Neuerstellung" "$(docker exec "${PREFIX}-f" cat /etc/chrony/chrony.conf)" "local stratum 8"
contains "Übernahme des Datenverzeichnisses im Log" "$(docker logs "${PREFIX}-f" 2>&1)" "wird dem Benutzer ntpgui übergeben"
check "Nach Übernahme gehört nichts mehr root" "" \
  "$(docker exec "${PREFIX}-f" find /var/lib/chrony/ntp-gui ! -user ntpgui)"
check "Übernommene Einstellungen bleiben lesbar" "IT-Uhr" \
  "$(curl -s --max-time 10 http://127.0.0.1:18084/api/settings | python3 -c "import json,sys; d=json.load(sys.stdin); print(next(f['value'] for f in d['fields'] if f.get('key') == 'web_title'))" 2>/dev/null)"
check "WEB_READONLY sperrt Änderungen" 403 "$(post -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' -d '{"changes":{"web_title":"x"}}' http://127.0.0.1:18084/api/settings)"
docker rm -f "${PREFIX}-f" >/dev/null 2>&1

echo
echo "6a) Sicherung vor einem Update (1.13): zwei Versionen nacheinander auf demselben Volume"
# Erst 1.12.1, dann 1.13.0 (NTPGUI_VERSION), dann 1.13.1 mit BACKUP_BEFORE_UPDATE=false. Geprüft: Ordner
# sicherungen/vor-update-1.12.1-… mit Besitzer ntpgui und Rechten 0700/0600, kein Download, ui.version_change.
docker volume create "${PREFIX}-upd" >/dev/null
upd_run() { # upd_run <Version> [weitere docker-Optionen …]
  local version="$1"; shift
  docker rm -f "${PREFIX}-v" >/dev/null 2>&1
  docker run -d --name "${PREFIX}-v" -p 18100:8080 -v "${PREFIX}-upd:/var/lib/chrony" -e NTPGUI_VERSION="$version" \
    -e NTP_PORT=10151 -e NTP_POOLS="" -e NTP_SERVERS="" "$@" "$IMAGE" >/dev/null
  wait_for_health http://127.0.0.1:18100/healthz 90 || true
}
upd_change() { # Felder aus ui.version_change, durch Leerzeichen getrennt
  curl -s --max-time 10 http://127.0.0.1:18100/api/status | python3 -c "
import json, sys
c = (json.load(sys.stdin).get('ui') or {}).get('version_change') or {}
print(c.get('from'), c.get('to'), c.get('direction'), bool(c.get('backup')), c.get('backup_disabled'))" 2>/dev/null
}
upd_dirs() { docker exec "${PREFIX}-v" sh -c 'ls -1d /var/lib/chrony/ntp-gui/sicherungen/vor-update-* 2>/dev/null'; }
upd_run 1.12.1
curl -s -o /dev/null --max-time 10 -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"changes":{"web_title":"Update-Uhr"}}' http://127.0.0.1:18100/api/settings
check "Erster Start: kein Ordner vor einem Update" "" "$(upd_dirs)"
upd_run 1.13.0
UPD_LOG="$(docker logs "${PREFIX}-v" 2>&1)"
contains "Log meldet die Sicherung vor dem Update" "$UPD_LOG" "Versionswechsel 1.12.1 → 1.13.0: Einstellungen und Datenbank gesichert in sicherungen/vor-update-1.12.1-"
UPD_DIR="$(upd_dirs)"
check "Genau ein Ordner vor-update-1.12.1-…" 1 "$(grep -c 'vor-update-1.12.1-' <<<"$UPD_DIR")"
UPD_NAME="$(basename "$(head -n 1 <<<"$UPD_DIR")")"
check "Ordner gehört ntpgui, nur für ihn (0700)" "ntpgui 700" "$(docker exec "${PREFIX}-v" stat -c '%U %a' "/var/lib/chrony/ntp-gui/sicherungen/$UPD_NAME" 2>/dev/null)"
check "Dateien darin gehören ntpgui, nur für ihn (0600)" "ntpgui 600|ntpgui 600|ntpgui 600" \
  "$(docker exec "${PREFIX}-v" sh -c "stat -c '%U %a' /var/lib/chrony/ntp-gui/sicherungen/$UPD_NAME/*" 2>/dev/null | paste -sd'|')"
contains "Kopie enthält settings.json und ntp-gui.db" \
  "$(docker exec "${PREFIX}-v" ls "/var/lib/chrony/ntp-gui/sicherungen/$UPD_NAME" 2>/dev/null | paste -sd' ')" "ntp-gui.db reihenfolge.txt settings.json"
check "Ordner vor einem Update nicht herunterladbar" 404 "$(http "http://127.0.0.1:18100/api/backup?name=$UPD_NAME")"
contains "Sicherungsliste führt ihn ohne Download" \
  "$(curl -s --max-time 10 http://127.0.0.1:18100/api/backup/list | python3 -c "
import json, sys
print([(b['kind'], b['download']) for b in json.load(sys.stdin)['backups'] if b['name'] == sys.argv[1]])" "$UPD_NAME" 2>/dev/null)" "[('update', False)]"
check "ui.version_change nach dem Update" "1.12.1 1.13.0 up True False" "$(upd_change)"
upd_run 1.13.1 -e BACKUP_BEFORE_UPDATE=false
check "BACKUP_BEFORE_UPDATE=false: Hinweis nennt das Abschalten" "1.13.0 1.13.1 up False True" "$(upd_change)"
check "BACKUP_BEFORE_UPDATE=false: kein weiterer Ordner" "$UPD_DIR" "$(upd_dirs)"
docker rm -f "${PREFIX}-v" >/dev/null 2>&1

echo
echo "6b) Ohne CAP_KILL: Warnung beim Start, Speichern hängt nicht, nichts wird halb gestoppt (1.9)"
# Mit PTP (Software-Zeitstempel): ptp4l läuft als root und nähme das Signal an – er darf trotzdem
# nicht gestoppt werden, wenn sich chronyd nicht beenden lässt.
docker run -d --name "${PREFIX}-x" -p 18098:8080 --cap-drop KILL --cap-add NET_ADMIN --cap-add NET_RAW \
  -e PTP_ENABLE=true -e PTP_INTERFACE=eth0 -e PTP_MODE=master -e PTP_TIME_STAMPING=software \
  -e NTP_PORT=10141 -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18098/healthz 90 || true
contains "Start-Log warnt vor fehlendem CAP_KILL" "$(docker logs "${PREFIX}-x" 2>&1)" "CAP_KILL fehlt"
if wait_svc "${PREFIX}-x" ptp4l state running 30; then ok "ptp4l läuft (Software-Zeitstempel)"; else bad "ptp4l läuft nicht (state: $(svc "${PREFIX}-x" ptp4l state))"; fi
XPTP=$(svc "${PREFIX}-x" ptp4l pid)
XT0=$(date +%s)
curl -s -o /dev/null --max-time 10 -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"changes":{"local_stratum":9}}' http://127.0.0.1:18098/api/settings
XSTATE=""
for _ in $(seq 1 60); do
  XSTATE=$(curl -s --max-time 5 http://127.0.0.1:18098/api/reload | python3 -c "import json,sys; print(json.load(sys.stdin).get('state'))" 2>/dev/null)
  [[ "$XSTATE" == "done" || "$XSTATE" == "error" ]] && break
  sleep 1
done
check "Gescheiterter Neustart wird gemeldet statt zu hängen" error "$XSTATE"
XDUR=$(( $(date +%s) - XT0 ))
check "Fehler kommt ohne Wartezeit (unter 10 s, gemessen: ${XDUR} s)" True "$( (( XDUR < 10 )) && echo True || echo False )"
check "chronyd läuft weiter" True \
  "$(curl -s --max-time 10 http://127.0.0.1:18098/api/status | python3 -c "import json,sys; print(json.load(sys.stdin)['chrony_running'])" 2>/dev/null)"
check "ptp4l läuft unverändert weiter (gleiche PID)" "running ${XPTP}" \
  "$(svc "${PREFIX}-x" ptp4l state) $(svc "${PREFIX}-x" ptp4l pid)"
check "ptp4l-Prozess besteht" 0 "$(docker exec "${PREFIX}-x" sh -c "kill -0 ${XPTP:-0} 2>/dev/null; echo \$?")"
docker rm -f "${PREFIX}-x" >/dev/null 2>&1

echo
echo "6b2) PTP-Profil SMPTE ST 2059-2: ptp4l nimmt die Profilwerte an"
docker run -d --name "${PREFIX}-st" -p 18095:8080 --cap-add NET_ADMIN --cap-add NET_RAW \
  -e PTP_ENABLE=true -e PTP_INTERFACE=eth0 -e PTP_MODE=master -e PTP_TIME_STAMPING=software \
  -e PTP_PROFILE=st2059 -e NTP_PORT=10144 -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18095/healthz 90 || true
if wait_svc "${PREFIX}-st" ptp4l state running 30; then ok "ptp4l läuft mit ST 2059-2"; else bad "ptp4l läuft nicht mit ST 2059-2 (state: $(svc "${PREFIX}-st" ptp4l state))"; fi
STCONF=$(docker exec "${PREFIX}-st" sh -c 'cat "${PTP4L_CONF:-/etc/linuxptp/ptp4l.conf}" 2>/dev/null || cat /run/ntp-gui-conf/ptp4l.conf' 2>/dev/null)
check "ptp4l.conf: Domain 127, Announce -2, Sync -3" "127 -2 -3" \
  "$(awk '$1=="domainNumber"{d=$2} $1=="logAnnounceInterval"{a=$2} $1=="logSyncInterval"{y=$2} END{print d, a, y}' <<<"$STCONF")"
contains "Start-Log nennt Domain 127" "$(docker logs "${PREFIX}-st" 2>&1)" "Domain 127"
docker rm -f "${PREFIX}-st" >/dev/null 2>&1

echo
echo "6c) Ohne DAC_OVERRIDE: klare Meldung statt unverständlichem Abbruch (1.9)"
docker run -d --name "${PREFIX}-y" --cap-drop ALL \
  --cap-add SYS_TIME --cap-add CHOWN --cap-add SETUID --cap-add SETGID --cap-add KILL \
  --cap-add NET_BIND_SERVICE --cap-add NET_RAW -e NTP_PORT=10142 -e NTP_POOLS="" "$IMAGE" >/dev/null
for _ in $(seq 1 20); do
  [[ "$(docker inspect -f '{{.State.Running}}' "${PREFIX}-y" 2>/dev/null)" == false ]] && break
  sleep 1
done
contains "Start-Log nennt DAC_OVERRIDE" "$(docker logs "${PREFIX}-y" 2>&1)" "DAC_OVERRIDE"
docker rm -f "${PREFIX}-y" >/dev/null 2>&1

echo
echo "6d) Neustart des Containers: Aufzeichnungen bleiben, alte Anforderungen nicht (1.9)"
docker run -d --name "${PREFIX}-z" -p 18099:8080 -e NTP_PORT=10143 -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18099/healthz 90 || true
docker exec -u ntpgui "${PREFIX}-z" sh -c 'echo "{}" > /run/ntp-gui/web/recording-20260101-000000.jsonl; echo 9999999999 > /run/ntp-gui/web/reload.hold'
docker restart -t 15 "${PREFIX}-z" >/dev/null 2>&1
wait_for_health http://127.0.0.1:18099/healthz 90 || true
check "Aufzeichnung überlebt den Neustart" 0 \
  "$(docker exec "${PREFIX}-z" sh -c 'test -f /run/ntp-gui/web/recording-20260101-000000.jsonl; echo $?')"
check "Alte Holdover-Sperre ist entfernt" 1 "$(docker exec "${PREFIX}-z" sh -c 'test -e /run/ntp-gui/web/reload.hold; echo $?')"
check "Anforderungsverzeichnis gehört ntpgui" "ntpgui 750" "$(docker exec "${PREFIX}-z" stat -c '%U %a' /run/ntp-gui/web)"
docker rm -f "${PREFIX}-z" >/dev/null 2>&1

echo
echo "8) Optionaler Dienst stirbt – Container läuft weiter"
# /dev/null besteht die Geräteprüfung und gpsd läuft darauf (liest nur nichts).
docker run -d --name "${PREFIX}-g" -p 18085:8080 \
  -e GPS_ENABLE=true -e GPS_DEVICE=/dev/null -e NTP_PORT=10129 -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18085/healthz 90 || true
# Ältere gpsd-Versionen (Debian: 3.22) beenden sich auf /dev/null von selbst; der
# Supervisor startet sie dann mit Backoff neu. Deshalb erst auf "running" warten
# (deckt den 60-s-Backoff ab) und den Zähler vor dem Abschießen merken.
if wait_svc "${PREFIX}-g" gpsd state running 75; then ok "gpsd läuft laut services.json"; else bad "gpsd läuft nicht (state: $(svc "${PREFIX}-g" gpsd state))"; fi
BEFORE=$(svc "${PREFIX}-g" gpsd restarts); BEFORE=${BEFORE:-0}
docker exec "${PREFIX}-g" pkill -x gpsd >/dev/null 2>&1
RESTARTED=0
for _ in $(seq 1 30); do
  NOW_R=$(svc "${PREFIX}-g" gpsd restarts)
  if [[ "$NOW_R" =~ ^[0-9]+$ ]] && (( NOW_R > BEFORE )); then RESTARTED=1; break; fi
  sleep 1
done
if (( RESTARTED )); then ok "gpsd wird neu gestartet"; else bad "gpsd wurde nicht neu gestartet"; fi
check "Container läuft nach gpsd-Ausfall weiter" running "$(docker inspect -f '{{.State.Status}}' "${PREFIX}-g")"
if wait_svc "${PREFIX}-g" gpsd state running 75; then ok "gpsd läuft wieder"; else bad "gpsd läuft nicht wieder (state: $(svc "${PREFIX}-g" gpsd state))"; fi
contains "Watchdog meldet Neustart statt Stopp" "$(docker logs "${PREFIX}-g" 2>&1)" "NTP läuft weiter"
RESTART_EVENT=""
for _ in $(seq 1 20); do
  RESTART_EVENT=$(curl -s --max-time 5 'http://127.0.0.1:18085/api/events?kinds=service' \
    | python3 -c "import json,sys; print(sum(1 for e in json.load(sys.stdin)['events'] if 'gpsd' in e['title'] and 'beendet' in e['title']))" 2>/dev/null)
  [[ "$RESTART_EVENT" =~ ^[1-9] ]] && break
  sleep 1
done
if [[ "$RESTART_EVENT" =~ ^[1-9] ]]; then ok "Ereignisprotokoll enthält den Neustart von gpsd"; else bad "Neustart-Ereignis fehlt (${RESTART_EVENT:-keins})"; fi
check "chronyd unberührt" 0 "$(svc "${PREFIX}-g" chronyd restarts)"
docker rm -f "${PREFIX}-g" >/dev/null 2>&1

echo
echo "9) GPS-Gerät wird nachträglich eingesteckt (Hotplug)"
# /dev/shm/... besteht die /dev/-Prüfung und lässt sich ohne mknod anlegen.
docker run -d --name "${PREFIX}-h" -p 18086:8080 -e GPS_ENABLE=true -e GPS_DEVICE=/dev/shm/gps \
  -e GPS_WAIT_SECONDS=1 -e NTP_PORT=10130 -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18086/healthz 90 || true
check "gpsd wartet auf das Gerät" stopped "$(svc "${PREFIX}-h" gpsd state)"
docker exec "${PREFIX}-h" touch /dev/shm/gps
if wait_svc "${PREFIX}-h" gpsd state running 60; then ok "gpsd startet nach dem Einstecken"; else bad "Hotplug nicht erkannt"; fi
check "GPS-Refclock nach Hotplug eingetragen" 1 "$(docker exec "${PREFIX}-h" sh -c 'grep -c "refclock SHM" /etc/chrony/chrony.conf')"
# 1.5 (E16): GPS ohne PPS ist Rückfallebene – ohne Messung mit vorsichtiger Schranke (delay 0.2).
contains "GPS ohne PPS: Standard-Fehlerschranke" "$(docker exec "${PREFIX}-h" grep '^refclock SHM' /etc/chrony/chrony.conf)" "delay 0.2 "
ROLE=$(curl -s --max-time 10 http://127.0.0.1:18086/api/v1/gps/quality \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['role']['label'])" 2>/dev/null)
check "Rolle des GPS ohne PPS" "Rückfallebene" "$ROLE"
# Gemessene Schranke (wie nach einigen Stunden Messung) eintragen und neu laden: chronyd 4.6 startet damit.
docker exec "${PREFIX}-h" python3 -c "
import sys; sys.path.insert(0, '/app')
import gpsquality
gpsquality.save_state({'applied': {'delay': 0.117, 'precision': 0.006, 'bound': 0.058, 't': 1}})
" >/dev/null 2>&1
BEFORE=$(svc "${PREFIX}-h" chronyd restarts); BEFORE=${BEFORE:-0}
docker exec "${PREFIX}-h" sh -c 'date +%s > /run/ntp-gui/web/reload.request'
MEASURED=0
for _ in $(seq 1 60); do
  if docker exec "${PREFIX}-h" grep -q '^refclock SHM .*delay 0.117 precision 0.006' /etc/chrony/chrony.conf 2>/dev/null; then MEASURED=1; break; fi
  sleep 1
done
if (( MEASURED )); then ok "Gemessene Fehlerschranke steht in chrony.conf"; else bad "Gemessene Fehlerschranke fehlt in chrony.conf"; fi
check "chronyd akzeptiert die Konfiguration mit gemessener Schranke" 0 "$(docker exec "${PREFIX}-h" sh -c 'chronyd -p -f /etc/chrony/chrony.conf >/dev/null 2>&1; echo $?')"
if wait_svc "${PREFIX}-h" chronyd state running 60; then ok "chronyd läuft mit gemessener Schranke"; else bad "chronyd läuft nicht (state: $(svc "${PREFIX}-h" chronyd state))"; fi
contains "chronyd 4.6" "$(docker exec "${PREFIX}-h" chronyd --version 2>&1)" "chronyd (chrony) version 4.6"
docker rm -f "${PREFIX}-h" >/dev/null 2>&1

echo
echo "10) PTP-Grandmaster: Richtung von phc2sys, ptp4l-Ausfall"
# Die veth-Karte im Container kann keine Hardware-Zeitstempel: ptp4l bricht ab
# und wird mit Backoff neu gestartet, NTP und Dashboard laufen weiter.
docker run -d --name "${PREFIX}-i" -p 18087:8080 -e PTP_ENABLE=true -e PTP_INTERFACE=eth0 \
  -e PTP_MODE=master -e PHC2SYS_ENABLE=true -e NTP_PORT=10131 -e NTP_POOLS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18087/healthz 90 || true
CMDLINE=$(docker exec "${PREFIX}-i" sh -c 'ps -o args= -C phc2sys | head -1')
contains "Grandmaster: phc2sys überträgt die Systemuhr (-a -rr)" "$CMDLINE" "-a -rr"
contains "Grandmaster: chronyd regelt weiter" "$(docker logs "${PREFIX}-i" 2>&1)" "chronyd regelt weiter"
if wait_svc "${PREFIX}-i" ptp4l last_exit 255 30 || [[ "$(svc "${PREFIX}-i" ptp4l state)" == restarting ]]; then
  ok "ptp4l-Ausfall wird in services.json gemeldet"
else
  bad "ptp4l-Ausfall fehlt in services.json (state: $(svc "${PREFIX}-i" ptp4l state))"
fi
check "Container läuft trotz ptp4l-Ausfall" running "$(docker inspect -f '{{.State.Status}}' "${PREFIX}-i")"
check "Dashboard antwortet trotz ptp4l-Ausfall" 200 "$(http http://127.0.0.1:18087/api/status)"
docker rm -f "${PREFIX}-i" >/dev/null 2>&1

echo
echo "11) All-in-one-Start mit Host-Netzwerk, ohne Hardware"
HOSTNET="${PREFIX}-host"
if docker run -d --name "$HOSTNET" --network host -e WEB_PORT=18188 -e NTP_PORT=10132 -e NTP_POOLS="" \
     -e GPS_ENABLE=true -e GPS_DEVICE=/dev/ttyACM-fehlt -e GPS_PPS_DEVICE=/dev/pps-fehlt \
     -e GPS_WAIT_SECONDS=1 -e PTP_ENABLE=false -e NTS_NOCERTTIMECHECK=true "$IMAGE" >/dev/null 2>&1 \
   && wait_for_health http://127.0.0.1:18188/healthz 60; then
  ok "Start mit network_mode host ohne GPS/PPS/PTP-Hardware"
  contains "Fehlende Geräte werden beobachtet" "$(docker logs "$HOSTNET" 2>&1)" "Warte auf Geräte"
  check "Container läuft" running "$(docker inspect -f '{{.State.Status}}' "$HOSTNET")"
else
  echo "  – Host-Netzwerk hier nicht erreichbar, Prüfung übersprungen"
fi
docker rm -f "$HOSTNET" >/dev/null 2>&1

echo
echo "12) NTS-Server mit eigenem Namen, Zertifikat wird erneuert"
# Selbst signiertes Zertifikat für den Namen, unter dem die Clients den Server
# erreichen (z. B. hinter einem Reverse Proxy).
NTS_NAME=zeit.example.test
make_cert() { # make_cert <Seriennummer>
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 30 \
    -subj "/CN=${NTS_NAME}" -addext "subjectAltName=DNS:${NTS_NAME}" -set_serial "$1" \
    -keyout "$NTS_DIR/new.key" -out "$NTS_DIR/new.crt" >/dev/null 2>&1
  # Wie Certbot: neue Dateien schreiben und dann ersetzen.
  mv -f "$NTS_DIR/new.key" "$NTS_DIR/nts.key" && mv -f "$NTS_DIR/new.crt" "$NTS_DIR/nts.crt"
}
# served_serial <container> -> Seriennummer des Zertifikats, das chronyd per NTS-KE ausliefert
# chronyd nimmt NTS-KE nur aus den erlaubten Netzen an (allow), 127.0.0.1 gehört
# nicht dazu – deshalb über die Container-Adresse im Docker-Netz verbinden.
served_serial() {
  local ip
  ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1")
  docker exec "$1" sh -c "openssl s_client -connect ${ip}:4460 -servername ${NTS_NAME} -alpn ntske/1 \
    </dev/null 2>/dev/null | openssl x509 -noout -serial 2>/dev/null" | sed 's/^serial=//'
}
if make_cert 0x1001; then
  docker run -d --name "${PREFIX}-j" -p 18089:8080 -v "$NTS_DIR:/certs:ro" \
    -e NTS_SERVER=true -e NTS_SERVER_CERT=/certs/nts.crt -e NTS_SERVER_KEY=/certs/nts.key \
    -e NTS_SERVER_NAME="$NTS_NAME" -e NTP_PORT=10133 -e NTP_POOLS="" -e NTP_SERVERS="" "$IMAGE" >/dev/null
  wait_for_health http://127.0.0.1:18089/healthz 90 || true
  CONF=$(docker exec "${PREFIX}-j" cat /etc/chrony/chrony.conf)
  contains "chrony.conf nennt den Servernamen" "$CONF" "ntsntpserver ${NTS_NAME}"
  contains "chrony.conf begrenzt den Schlüsselaustausch" "$CONF" "ntsratelimit interval 0 burst 16 leak 2"
  contains "chrony.conf: schonendes Ratelimit im LAN" "$CONF" "ratelimit interval -2 burst 32 leak 2"
  contains "chrony.conf nutzt die lesbare Kopie" "$CONF" "ntsservercert /var/lib/chrony/nts-certs/server.crt"
  check "chronyd akzeptiert die Konfiguration" 0 "$(docker exec "${PREFIX}-j" sh -c 'chronyd -p -f /etc/chrony/chrony.conf >/dev/null 2>&1; echo $?')"
  check "Schlüsselkopie nur für _chrony lesbar (_chrony:_chrony 400)" "_chrony:_chrony 400" "$(docker exec "${PREFIX}-j" stat -c '%U:%G %a' /var/lib/chrony/nts-certs/server.key)"
  check "Dashboard kann den NTS-Schlüssel nicht lesen" 1 "$(docker exec -u ntpgui "${PREFIX}-j" sh -c 'cat /var/lib/chrony/nts-certs/server.key >/dev/null 2>&1; echo $?')"
  if grep -qF "Having write access" <<<"$(docker logs "${PREFIX}-j" 2>&1)"; then bad "chronyd meldet Schreibzugriff auf Schlüssel"
  else ok "chronyd meldet keinen Schreibzugriff auf Schlüssel"; fi
  SERIAL=""
  for ((i = 0; i < 30; i++)); do SERIAL=$(served_serial "${PREFIX}-j"); [[ -n "$SERIAL" ]] && break; sleep 1; done
  check "NTS-KE liefert das Zertifikat aus" 1001 "$SERIAL"
  MATCH=$(curl -s --max-time 10 http://127.0.0.1:18089/api/status \
    | python3 -c 'import json,sys; n=json.load(sys.stdin)["nts_server"]; print(n.get("name"), n.get("name_matches_cert"), n.get("cert_self_signed"))' 2>/dev/null)
  check "/api/status: Name passt zum Zertifikat" "${NTS_NAME} True True" "$MATCH"
  # svc_pids <container> -> "dienst=pid" je laufendem Dienst laut services.json
  svc_pids() {
    docker exec "$1" cat /run/ntp-gui/services.json 2>/dev/null | python3 -c 'import json,sys
s=json.load(sys.stdin)["services"]
print(" ".join(f"{n}={v.get('"'"'pid'"'"')}" for n, v in sorted(s.items()) if v.get("state") == "running"))' 2>/dev/null
  }
  PIDS_BEFORE=$(svc_pids "${PREFIX}-j")
  make_cert 0x1002
  RELOADED=""
  for ((i = 0; i < 120; i++)); do
    if grep -qF "Zertifikat erneuert" <<<"$(docker logs "${PREFIX}-j" 2>&1)" \
       && [[ "$(served_serial "${PREFIX}-j")" == 1002 ]]; then RELOADED=1; break; fi
    sleep 1
  done
  if [[ -n "$RELOADED" ]]; then ok "Erneuertes Zertifikat wird ohne Neustart des Containers geladen ($i s)"
  else bad "Erneuertes Zertifikat nicht geladen (ausgeliefert: $(served_serial "${PREFIX}-j"))"; fi
  # Nur chronyd darf neu starten; alle anderen Dienste behalten ihre PID.
  PIDS_AFTER=$(svc_pids "${PREFIX}-j")
  OTHERS_BEFORE=$(tr ' ' '\n' <<<"$PIDS_BEFORE" | grep -v '^chronyd=' | sort | tr '\n' ' ')
  OTHERS_AFTER=$(tr ' ' '\n' <<<"$PIDS_AFTER" | grep -v '^chronyd=' | sort | tr '\n' ' ')
  if [[ "$PIDS_BEFORE" == *chronyd=* && "$PIDS_AFTER" == *chronyd=* \
        && "$(grep -o 'chronyd=[0-9]*' <<<"$PIDS_BEFORE")" != "$(grep -o 'chronyd=[0-9]*' <<<"$PIDS_AFTER")" \
        && "$OTHERS_BEFORE" == "$OTHERS_AFTER" ]]; then
    ok "Erneuerung startet nur chronyd neu (übrige Dienste: ${OTHERS_AFTER:-keine})"
  else bad "Erneuerung startet nicht nur chronyd neu (vorher: $PIDS_BEFORE, nachher: $PIDS_AFTER)"; fi
  check "Container läuft nach dem Neuladen" running "$(docker inspect -f '{{.State.Status}}' "${PREFIX}-j")"
else
  echo "  – openssl fehlt auf dem Host, Prüfung übersprungen"
fi
docker rm -f "${PREFIX}-j" >/dev/null 2>&1

echo
echo "12a) NTS-Zertifikat selbst ausstellen"
OWN="${PREFIX}-ownca" OWNTIME="${PREFIX}-owntime" OWNCLIENT="${PREFIX}-ownclient" OWNNET="${PREFIX}-ownnet"
OWN_URL=http://127.0.0.1:18199 OWN_IP=172.31.78.20
OWN_AUTH=(-u admin:geheim123 -H "X-NTP-GUI: 1")
docker network create --subnet 172.31.78.0/24 "$OWNNET" >/dev/null
# Zeitquelle: ntp-gui im Inselbetrieb. Ohne Quelle bliebe die eigene Stelle bei „waiting_clock“.
docker run -d --name "$OWNTIME" --network "$OWNNET" --ip 172.31.78.10 -e NTP_POOLS="" -e NTP_SERVERS="" "$IMAGE" >/dev/null
# Der Name kommt aus Dockers DNS: chronyd fragt ihn nach dem Schlüsselaustausch mit Schlusspunkt ab, /etc/hosts passt dann nicht.
start_own() {
  docker run -d --name "$OWN" --network "$OWNNET" --ip "$OWN_IP" --network-alias zeit.example.test -p 18199:8080 -v "${PREFIX}-ownvol:/var/lib/chrony" \
    -e WEB_USER=admin -e WEB_PASSWORD=geheim123 -e NTP_POOLS="" -e NTP_SERVERS=172.31.78.10 -e NTP_MINSOURCES=1 \
    -e NTP_SERVER_OPTIONS="iburst minpoll 4 maxpoll 4" "$IMAGE" >/dev/null
  wait_for_health "$OWN_URL/healthz" 90 || true
}
# own_wait <python-Ausdruck über d> <sekunden> -> 0, sobald GET /api/nts/certificate ihn erfüllt
own_wait() {
  local i
  for ((i = 0; i < $2; i++)); do
    curl -s --max-time 10 "${OWN_AUTH[@]}" "$OWN_URL/api/nts/certificate" 2>/dev/null \
      | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if ($1) else 1)" 2>/dev/null && return 0
    sleep 1
  done
  return 1
}
own_post() { curl -s --max-time 30 "${OWN_AUTH[@]}" -H 'Content-Type: application/json' -d "$2" -o /dev/null -w '%{http_code}' "$OWN_URL$1"; }
own_sum() { docker exec "$OWN" sha256sum "/var/lib/chrony/$1" 2>/dev/null | cut -d' ' -f1; }
own_starts() { docker logs "$OWN" 2>&1 | grep -c "chronyd neu gestartet"; }
# own_client <Datei der Stelle> -> echter chronyd fragt mit NTS; gibt NTS aus, wenn Schlüssel und Cookies da sind
own_client() {
  docker rm -f "$OWNCLIENT" >/dev/null 2>&1
  docker create --name "$OWNCLIENT" --network "$OWNNET" --entrypoint sh "$IMAGE" -c \
    'chmod 644 /tmp/ca.crt; mkdir -p /run/chrony; chown _chrony:_chrony /run/chrony; chmod 750 /run/chrony; printf "server zeit.example.test nts iburst minpoll 4 maxpoll 4\nntstrustedcerts /tmp/ca.crt\nport 0\n" > /tmp/c.conf; exec chronyd -x -d -f /tmp/c.conf' >/dev/null
  docker cp "$1" "$OWNCLIENT:/tmp/ca.crt" >/dev/null 2>&1
  docker start "$OWNCLIENT" >/dev/null
  own_client_state 20
}
own_client_state() {
  local i row=""
  for ((i = 0; i < $1; i++)); do
    # Über den Unix-Socket: authdata beantwortet chronyd über 127.0.0.1 nicht („501 Not authorised“).
    row=$(docker exec "$OWNCLIENT" chronyc -h /run/chrony/chronyd.sock -c -N authdata 2>/dev/null)
    if awk -F, '$2 == "NTS" && $5 > 0 && $9 > 0 {f=1} END {exit !f}' <<<"$row"; then echo NTS; return 0; fi
    sleep 1
  done
  echo "kein NTS"
}
start_own
check "Selbst ausstellen: einschalten" 200 "$(own_post /api/nts/certificate '{"action":"create","name":"zeit.example.test"}')"
if own_wait 'd["source"] == "own" and d["state"] == "ok"' 180; then ok "Zertifikat ist da"; else bad "Zertifikat entsteht nicht"; docker logs "$OWN" 2>&1 | tail -20; fi
check "Stelle nur für root (Ordner)" "root:root 700" "$(docker exec "$OWN" stat -c '%U:%G %a' /var/lib/chrony/nts-ca)"
check "Stelle nur für root (Schlüssel)" "root:root 600" "$(docker exec "$OWN" stat -c '%U:%G %a' /var/lib/chrony/nts-ca/ca.pem)"
for user in ntpgui _chrony; do
  check "$user kann den Schlüssel der Stelle nicht lesen" 1 "$(docker exec -u "$user" "$OWN" sh -c 'cat /var/lib/chrony/nts-ca/ca.pem >/dev/null 2>&1; echo $?')"
done
curl -s --max-time 10 "${OWN_AUTH[@]}" "$OWN_URL/api/nts/ca.crt" > "$NTS_DIR/own-ca.crt"
contains "Datei der Stelle ist abrufbar" "$(cat "$NTS_DIR/own-ca.crt")" "BEGIN CERTIFICATE"
for ((i = 0; i < 90; i++)); do   # bis chronyd das neue Zertifikat geladen hat
  docker exec "$OWN" grep -q "^ntsservercert" /etc/chrony/chrony.conf 2>/dev/null && [[ "$(svc "$OWN" chronyd state)" == running ]] && break
  sleep 1
done
check "Zweiter chronyd bekommt Zeit mit NTS" NTS "$(own_client "$NTS_DIR/own-ca.crt")"

# Gealtertes Zertifikat: genau ein Neustart von chronyd, das Dashboard läuft weiter, die Stelle bleibt.
CA_SUM=$(own_sum nts-ca/ca.pem) WEB_PID=$(svc "$OWN" web pid) STARTS=$(own_starts)
docker exec -i "$OWN" python3 - <<'PY'
import os, sys, time
sys.path.insert(0, "/app")
import ntsca
path = "/var/lib/chrony/nts-ca/"
now, ca = time.time(), ntsca.split_pem(open(path + "ca.pem", "rb").read())
key = ntsca.new_key()
old = ntsca._issue("ntp-gui NTS", key, "zeit.example.test", now - 2 * 86400, now + 10 * 86400, ca)
fd = os.open(path + "alt.tmp", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
os.write(fd, key + old)
os.close(fd)
os.replace(path + "alt.tmp", path + "server.pem")
PY
OLD_SUM=$(own_sum nts-ca/server.pem)
docker exec "$OWN" python3 /app/ntsca.py ensure
if [[ -n "$OLD_SUM" && "$(own_sum nts-ca/server.pem)" != "$OLD_SUM" ]]; then ok "Gealtertes Zertifikat wird erneuert"
else bad "Gealtertes Zertifikat wird nicht erneuert"; fi
check "Die Stelle bleibt dabei gleich" "$CA_SUM" "$(own_sum nts-ca/ca.pem)"
for ((i = 0; i < 150; i++)); do (( $(own_starts) > STARTS )) && break; sleep 1; done
sleep 75   # eine weitere Prüfung des Watchdogs abwarten: kein zweiter Neustart
check "Erneuerung startet chronyd genau einmal neu" $((STARTS + 1)) "$(own_starts)"
check "Dashboard behält seine PID" "$WEB_PID" "$(svc "$OWN" web pid)"
check "Client braucht nach der Erneuerung keine neue Datei" NTS "$(own_client "$NTS_DIR/own-ca.crt")"

# Neuer Container, gleiches Volume.
docker rm -f "$OWN" >/dev/null 2>&1
start_own
own_wait 'd["state"] == "ok"' 120 || true
check "Stelle übersteht das Neuerstellen" "$CA_SUM" "$(own_sum nts-ca/ca.pem)"

# Neu ausstellen: neue Stelle, neue Cookie-Schlüssel, alte Datei gilt nicht mehr.
# Ausgestellt wird nur mit gestellter Uhr, der Container ist gerade erst gestartet.
CLOCK=nein
for ((i = 0; i < 90; i++)); do
  docker exec "$OWN" python3 -c 'import sys, time; sys.path.insert(0, "/app"); import ntsca; sys.exit(not ntsca.clock_ok(time.time()))' 2>/dev/null \
    && CLOCK=ja && break
  sleep 1
done
check "Uhr ist nach dem Neuerstellen gestellt" ja "$CLOCK"
KEYS_SUM=$(own_sum ntskeys)
check "Neu ausstellen ohne Anmeldung" 401 "$(curl -s -o /dev/null -w '%{http_code}' -H 'X-NTP-GUI: 1' -H 'Content-Type: application/json' -d '{"confirm":true}' "$OWN_URL/api/nts/replace")"
check "Neu ausstellen mit Anmeldung" 202 "$(own_post /api/nts/replace '{"confirm":true}')"
for ((i = 0; i < 60; i++)); do
  [[ "$(own_sum nts-ca/ca.pem)" != "$CA_SUM" ]] && ! docker exec "$OWN" test -e /var/lib/chrony/nts-ca/drop-ntskeys && break
  sleep 1
done
if [[ -n "$(own_sum nts-ca/ca.pem)" && "$(own_sum nts-ca/ca.pem)" != "$CA_SUM" ]]; then ok "Neue Stelle ist da"; else
  bad "Stelle wurde nicht ersetzt"
  docker exec "$OWN" cat /run/ntp-gui/nts-own.json 2>/dev/null; docker logs "$OWN" 2>&1 | grep -F "[nts]" | tail -5
fi
if [[ -n "$KEYS_SUM" && "$(own_sum ntskeys)" != "$KEYS_SUM" ]]; then ok "Cookie-Schlüssel sind erneuert"
else bad "Cookie-Schlüssel sind nicht erneuert (vorher: ${KEYS_SUM:-keine})"; fi
check "Client mit der alten Datei bekommt keine Zeit mehr" "kein NTS" "$(own_client "$NTS_DIR/own-ca.crt")"
curl -s --max-time 10 "${OWN_AUTH[@]}" "$OWN_URL/api/nts/ca.crt" > "$NTS_DIR/own-ca.crt"
check "Client mit der neuen Datei bekommt Zeit" NTS "$(own_client "$NTS_DIR/own-ca.crt")"
if grep -q "PRIVATE KEY" <<<"$(docker logs "$OWN" 2>&1)"; then bad "Schlüssel im Container-Log"; else ok "Kein Schlüssel im Container-Log"; fi

echo
echo "12a-2) Umzug auf ein neues Gerät, samt eigener Stelle"
MOVE_PASSWORD=ABCDEFGHJKLMNPQRSTUV MOVE_FILE="$NTS_DIR/umzug.ntpumzug"
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)" 2>/dev/null; }   # field <python-Ausdruck über d>
move_post() { curl -s --max-time 90 "${OWN_AUTH[@]}" -H 'Content-Type: application/json' -d "$2" "$OWN_URL/api/move/$1"; }
own_source() { curl -s --max-time 10 "${OWN_AUTH[@]}" "$OWN_URL/api/nts/certificate" | field 'd["source"]'; }
own_wait 'd["state"] == "ok"' 60 || true
CA_SUM=$(own_sum nts-ca/ca.pem)
check "Export ohne Anmeldung" 401 "$(curl -s -o /dev/null -w '%{http_code}' -H 'X-NTP-GUI: 1' -H 'Content-Type: application/json' \
  -d "{\"password\":\"$MOVE_PASSWORD\",\"current_password\":\"geheim123\"}" "$OWN_URL/api/move/export")"
check "Umzugsdatei herunterladen" 200 "$(curl -s --max-time 60 "${OWN_AUTH[@]}" -H 'Content-Type: application/json' \
  -d "{\"password\":\"$MOVE_PASSWORD\",\"current_password\":\"geheim123\"}" -D "$NTS_DIR/umzug.kopf" -o "$MOVE_FILE" -w '%{http_code}' \
  "$OWN_URL/api/move/export")"
MOVE_NUMBER=$(tr -d '\r' < "$NTS_DIR/umzug.kopf" | sed -n 's/^X-NTPGUI-NTS: //Ip')
sleep 1
MOVE_CODE=$(docker logs "$OWN" 2>&1 | sed -n "s/^\[nts\] Umzugscode ${MOVE_NUMBER:-fehlt}: //p" | tail -1)
if [[ "$MOVE_CODE" =~ ^([A-Z2-9]{5}-){3}[A-Z2-9]{5}$ ]]; then ok "Umzugscode steht in docker logs"
else bad "Umzugscode fehlt in docker logs (Nummer: ${MOVE_NUMBER:-keine})"; docker logs "$OWN" 2>&1 | grep -F "[nts]" | tail -5; fi
# Alles, was das Dashboard lesen darf: Mitschnitt, Ereignisse, Kasten, Datenordner.
check "Umzugscode nirgends für das Dashboard lesbar" keiner "$(docker exec -u ntpgui "$OWN" sh -c \
  'cat /run/ntp-gui/ntp-gui.log >/dev/null || { echo Mitschnitt nicht lesbar; exit; }; grep -rlaE "$1|$2" /run/ntp-gui /var/lib/chrony/ntp-gui 2>/dev/null | grep . || echo keiner' \
  _ "${MOVE_CODE:-fehlt}" "$(tr -d - <<<"${MOVE_CODE:-fehlt}")")"
if grep -qaE "PRIVATE KEY|$(tr -d - <<<"${MOVE_CODE:-fehlt}")" "$MOVE_FILE"; then bad "Umzugsdatei enthält Offenes"; else ok "Umzugsdatei ist verschlüsselt"; fi
docker rm -f "$OWN" >/dev/null 2>&1

# Das neue Gerät startet leer: einmal normal, einmal mit schreibgeschütztem Root wie in docker-compose.vps.yml.
OWN="${PREFIX}-ownneu"
for MOVE_KIND in normal schreibgeschützt; do
  MOVE_OPTIONS=()
  [[ "$MOVE_KIND" == normal ]] || MOVE_OPTIONS=(--read-only --tmpfs /run:rw,nosuid,nodev,noexec,mode=0755,size=64m
    --tmpfs /tmp:rw,nosuid,nodev,noexec,size=16m --tmpfs /var/log:rw,nosuid,nodev,noexec,mode=0755,size=32m)
  docker run -d --name "$OWN" --network "$OWNNET" --ip "$OWN_IP" --network-alias zeit.example.test -p 18199:8080 \
    -v "${PREFIX}-ownneuvol:/var/lib/chrony" -e WEB_USER=admin -e WEB_PASSWORD=geheim123 -e NTP_POOLS="" -e NTP_SERVERS=172.31.78.10 \
    -e NTP_MINSOURCES=1 -e NTP_SERVER_OPTIONS="iburst minpoll 4 maxpoll 4" "${MOVE_OPTIONS[@]}" "$IMAGE" >/dev/null
  wait_for_health "$OWN_URL/healthz" 90 || true
  check "Neues Gerät ($MOVE_KIND) hat noch keine Stelle" "" "$(own_sum nts-ca/ca.pem)"
  TOKEN=$(curl -s --max-time 60 "${OWN_AUTH[@]}" -H 'Content-Type: application/octet-stream' --data-binary "@$MOVE_FILE" \
    "$OWN_URL/api/move/upload" | field 'd["token"]')
  check "Vorschau nennt die Stelle ($MOVE_KIND)" "$MOVE_NUMBER zeit.example.test" \
    "$(move_post open "{\"token\":\"$TOKEN\",\"password\":\"$MOVE_PASSWORD\"}" | field 'd["preview"]["nts"]["number"] + " " + d["preview"]["nts"]["name"]')"
  check "Falscher Code ändert nichts ($MOVE_KIND)" "code none" \
    "$(move_post apply "{\"token\":\"$TOKEN\",\"code\":\"$MOVE_PASSWORD\"}" | field 'd["reason"]') $(own_source)"
  check "Übernehmen samt Stelle ($MOVE_KIND)" "True done" \
    "$(move_post apply "{\"token\":\"$TOKEN\",\"code\":\"$MOVE_CODE\"}" | field 'str(d["ok"]) + " " + d["nts"]')"
  check "Dieselbe Stelle, nur für root ($MOVE_KIND)" "$CA_SUM root:root 600" \
    "$(own_sum nts-ca/ca.pem) $(docker exec "$OWN" stat -c '%U:%G %a' /var/lib/chrony/nts-ca/ca.pem 2>/dev/null)"
  if own_wait 'd["source"] == "own" and d["state"] == "ok"' 180; then ok "Server-Zertifikat ist da ($MOVE_KIND)"
  else bad "Server-Zertifikat entsteht nicht ($MOVE_KIND)"; docker logs "$OWN" 2>&1 | tail -20; fi
  for ((i = 0; i < 90; i++)); do
    docker exec "$OWN" sh -c 'grep -qs "^ntsservercert" /etc/chrony/chrony.conf /run/ntp-gui-conf/chrony.conf' && [[ "$(svc "$OWN" chronyd state)" == running ]] && break
    sleep 1
  done
  check "Client braucht nach dem Umzug keine neue Datei ($MOVE_KIND)" NTS "$(own_client "$NTS_DIR/own-ca.crt")"
  check "Karte „Umzug fertig“ ($MOVE_KIND)" "done False" \
    "$(curl -s --max-time 10 "${OWN_AUTH[@]}" "$OWN_URL/api/move" | field 'd["done"]["nts"] + " " + str(d["nts_open"])')"
  LOGS=$(docker logs "$OWN" 2>&1)
  if grep -qE "PRIVATE KEY|$MOVE_PASSWORD|${MOVE_CODE:-fehlt}|$(tr -d - <<<"${MOVE_CODE:-fehlt}")" <<<"$LOGS"; then bad "Geheimnis im Log des neuen Geräts ($MOVE_KIND)"
  else ok "Kein Geheimnis im Log des neuen Geräts ($MOVE_KIND)"; fi
  docker rm -f "$OWN" >/dev/null 2>&1
  docker volume rm "${PREFIX}-ownneuvol" >/dev/null 2>&1
done
docker rm -f "$OWNTIME" "$OWNCLIENT" >/dev/null 2>&1
docker network rm "$OWNNET" >/dev/null 2>&1

echo
echo "12b) Verlauf aus 1.2 (history.json.gz) wird übernommen"
docker volume create "${PREFIX}-hist" >/dev/null
docker run --rm -v "${PREFIX}-hist:/var/lib/chrony" --entrypoint python3 "$IMAGE" -c "
import gzip, json, os, time
os.makedirs('/var/lib/chrony/ntp-gui', exist_ok=True)
now = int(time.time())
samples = [{'t': now - 10 * (300 - i), 'offset': 1e-5 * (i % 7), 'stratum': 2, 'sources': {}} for i in range(300)]
with gzip.open('/var/lib/chrony/ntp-gui/history.json.gz', 'wt') as h:
    json.dump(samples, h)
" >/dev/null 2>&1
docker run -d --name "${PREFIX}-k" -p 18090:8080 -v "${PREFIX}-hist:/var/lib/chrony" \
  -e NTP_PORT=10134 -e NTP_POOLS="" -e NTP_SERVERS="" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18090/healthz 90 || true
COUNT=$(curl -s --max-time 10 'http://127.0.0.1:18090/api/history?range=0&points=3000' \
  | python3 -c "import json,sys; print(len(json.load(sys.stdin)['samples']))" 2>/dev/null)
if [[ "$COUNT" =~ ^[0-9]+$ ]] && (( COUNT >= 300 )); then ok "Alter Verlauf ist da ($COUNT Punkte)"; else bad "Alter Verlauf fehlt (${COUNT:-?} Punkte)"; fi
FILES=$(docker exec "${PREFIX}-k" ls /var/lib/chrony/ntp-gui)
contains "Alte Datei als .migrated aufbewahrt" "$FILES" "history.json.gz.migrated"
contains "SQLite-Datenbank angelegt" "$FILES" "ntp-gui.db"
docker rm -f "${PREFIX}-k" >/dev/null 2>&1

echo
echo "12c) DNS für ntp-gui (Modus servers, Upstream im Container – kein Internet nötig)"
docker run -d --name "${PREFIX}-l" -p 18091:8080 -e NTP_PORT=10135 -e NTP_POOLS="" -e NTP_SERVERS="" \
  -e DNS_MODE=servers -e DNS_SERVERS=127.0.0.1:5354 -e DNS_FALLBACK=false "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18091/healthz 90 || true
# Fake-Upstream: beantwortet jede Frage mit 192.0.2.53 (A).
docker exec -d "${PREFIX}-l" python3 -c '
import socket, struct
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 5354))
while True:
    q, a = s.recvfrom(4096)
    i = 12
    while q[i]: i += q[i] + 1
    end = i + 5
    s.sendto(q[:2] + b"\x81\x80" + q[4:6] + b"\x00\x01\x00\x00\x00\x00" + q[12:end]
             + b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + bytes([192, 0, 2, 53]), a)'
sleep 1
RESOLV=$(docker exec "${PREFIX}-l" cat /etc/resolv.conf)
contains "resolv.conf zeigt auf 127.0.0.1" "$RESOLV" "nameserver 127.0.0.1"
contains "resolv.conf trägt die ntp-gui-Markierung" "$RESOLV" "# ntp-gui: dnsfwd"
check "dnsfwd läuft (services.json)" running "$(svc "${PREFIX}-l" dnsfwd state)"
check "dnsfwd läuft nicht als root (Benutzer ntpgui)" ntpgui \
  "$(docker exec "${PREFIX}-l" sh -c 'ps -o user= -p "$(pgrep -f -o "dnsfwd.py serve")"' | tr -d ' ')"
check "Name wird über den Weiterleiter aufgelöst" 192.0.2.53 \
  "$(docker exec "${PREFIX}-l" getent ahostsv4 ntpgui-test.example 2>/dev/null | awk 'NR==1 {print $1}')"
DNSJ=$(curl -s --max-time 10 http://127.0.0.1:18091/api/v1/dns)
check "/api/v1/dns meldet ok" ok "$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get('state'))" "$DNSJ" 2>/dev/null)"
contains "Weiterleiter lauscht auf 127.0.0.1:53" "$(docker exec "${PREFIX}-l" cat /proc/net/udp)" "0100007F:0035"
check "Weiterleiter nur auf Loopback" "" "$(docker exec "${PREFIX}-l" sh -c "cat /proc/net/udp /proc/net/tcp | awk '\$2 ~ /:0035\$/ {print \$2}' | grep -v '^0100007F:'")"
# Absturz: resolv.conf muss sofort zurück auf den System-DNS, dann Neustart mit Backoff.
docker exec "${PREFIX}-l" pkill -KILL -f 'dnsfwd.py serve' >/dev/null 2>&1
if wait_svc "${PREFIX}-l" dnsfwd state restarting 10; then ok "Absturz erkannt, Neustart geplant"; else bad "Absturz nicht erkannt"; fi
check "Nach Absturz: Original-resolv.conf zurück" 0 "$(docker exec "${PREFIX}-l" grep -c 'ntp-gui: dnsfwd' /etc/resolv.conf)"
if wait_svc "${PREFIX}-l" dnsfwd state running 20; then ok "dnsfwd läuft wieder"; else bad "dnsfwd startet nicht neu"; fi
sleep 1
contains "resolv.conf zeigt wieder auf 127.0.0.1" "$(docker exec "${PREFIX}-l" cat /etc/resolv.conf)" "# ntp-gui: dnsfwd"
# Zurück auf „system“: Weiterleiter aus, Original-resolv.conf zurück.
curl -s --max-time 10 -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"changes":{"dns_mode":"system"}}' http://127.0.0.1:18091/api/settings >/dev/null
if wait_svc "${PREFIX}-l" dnsfwd state stopped 30; then ok "Modus system: dnsfwd gestoppt"; else bad "dnsfwd läuft weiter"; fi
check "Modus system: resolv.conf ohne Markierung" 0 "$(docker exec "${PREFIX}-l" grep -c 'ntp-gui: dnsfwd' /etc/resolv.conf)"
contains "Modus system: Original-Resolver wieder eingetragen" "$(docker exec "${PREFIX}-l" cat /etc/resolv.conf)" "nameserver"
docker rm -f "${PREFIX}-l" >/dev/null 2>&1

echo
echo "12d) DNS für ntp-gui mit „dns: 127.0.0.1“ und DoT-Namen ohne feste Adresse"
# Der System-DNS ist dann der Weiterleiter selbst: Die Adresse von dns.quad9.net ist nicht
# ermittelbar. Erwartet: schneller Fehler statt Schleife und der Hinweis auf „Feste Adressen“.
docker run -d --name "${PREFIX}-m" -p 18092:8080 --dns 127.0.0.1 -e NTP_PORT=10136 -e NTP_POOLS="" \
  -e NTP_SERVERS="" -e DNS_MODE=dot -e DNS_DOT=dns.quad9.net "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18092/healthz 90 || true
if wait_svc "${PREFIX}-m" dnsfwd state running 20; then ok "dnsfwd läuft"; else bad "dnsfwd startet nicht"; fi
docker exec "${PREFIX}-m" getent hosts ntpgui-test.example >/dev/null 2>&1
sleep 1
DNSJ=$(curl -s --max-time 10 http://127.0.0.1:18092/api/v1/dns)
check "Upstream meldet: Adresse nicht ermittelbar" True \
  "$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['upstreams'][0].get('bootstrap_failed'))" "$DNSJ" 2>/dev/null)"
check "Keine Schleife im Kreis (höchstens wenige Anfragen)" True \
  "$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['stats']['queries'] < 20)" "$DNSJ" 2>/dev/null)"
contains "Hinweis „Feste Adressen“ unter den Hinweisen" "$(curl -s --max-time 20 http://127.0.0.1:18092/api/status)" "dns_pin_needed"
docker rm -f "${PREFIX}-m" >/dev/null 2>&1

echo
echo "12e) Schleifen-Erkennung: DNS-Umschreibung ohne Ausnahme für ntp-gui (1.5)"
# Fehlerbild: Der DNS im LAN (hier ein Fake-Resolver statt AdGuard) schreibt den Quellnamen auf
# ntp-gui selbst um, und ntp-gui fragt genau diesen DNS. Erwartet: Ereignis „source/crit“ mit
# dem richtigen Satz in ≤ 2 Poll-Intervallen (minpoll 4 = 16 s), danach mit eigenem DNS-Server
# für ntp-gui (Modus servers, ehrliche Antwort → 172.31.77.20, dort läuft ein echter
# Zeitserver) „Schleife behoben … erreicht wieder einen fremden Server“.
LOOPNET="${PREFIX}-net"
docker network create --subnet 172.31.77.0/24 "$LOOPNET" >/dev/null
docker run -d --name "${PREFIX}-n" --network "$LOOPNET" --ip 172.31.77.53 --entrypoint python3 "$IMAGE" -c '
import socket, struct, threading
def serve(port, target):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("0.0.0.0", port))
    while True:
        q, a = s.recvfrom(4096)
        i, labels = 12, []
        while q[i]:
            labels.append(q[i + 1:i + 1 + q[i]].decode()); i += q[i] + 1
        qtype, end = struct.unpack("!H", q[i + 1:i + 3])[0], i + 5
        name = ".".join(labels).lower()
        hit = name == "loop.lab.test" and qtype == 1
        flags = 0x8180 | (0 if name == "loop.lab.test" else 3)
        body = q[12:end] + (b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 5, 4) + socket.inet_aton(target) if hit else b"")
        s.sendto(q[:2] + struct.pack("!HHHHH", flags, 1, 1 if hit else 0, 0, 0) + body, a)
threading.Thread(target=serve, args=(5353, "172.31.77.20"), daemon=True).start()
serve(53, "172.31.77.10")' >/dev/null
# fremder Zeitserver für die „ehrliche“ Antwort: ntp-gui im Inselbetrieb (local stratum)
docker run -d --name "${PREFIX}-t" --network "$LOOPNET" --ip 172.31.77.20 -e NTP_POOLS="" -e NTP_SERVERS="" "$IMAGE" >/dev/null
docker run -d --name "${PREFIX}-o" --network "$LOOPNET" --ip 172.31.77.10 --dns 172.31.77.53 -p 18093:8080 \
  -e NTP_POOLS="" -e NTP_SERVERS="loop.lab.test" -e NTP_SERVER_OPTIONS="iburst minpoll 4 maxpoll 4" "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18093/healthz 90 || true
STARTED=$(date +%s)
LOOPS=""
for ((i = 0; i < 60; i++)); do
  LOOPS=$(curl -s --max-time 10 http://127.0.0.1:18093/api/v1/loops)
  grep -q '"cause": "dns"' <<<"$LOOPS" && break
  sleep 1
done
WAITED=$(( $(date +%s) - STARTED ))
contains "Schleife erkannt (Ursache DNS-Umschreibung)" "$LOOPS" '"cause": "dns"'
if (( WAITED <= 40 )); then ok "Erkannt nach ${WAITED} s (≤ 2 Poll-Intervalle à 16 s + Start)"; else bad "Erkennung zu langsam (${WAITED} s)"; fi
# JSON mit Umlauten/Gedankenstrich lesbar machen (der Server schreibt \uXXXX).
utf() { python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin), ensure_ascii=False))' 2>/dev/null; }
EVENTS=$(curl -s --max-time 10 'http://127.0.0.1:18093/api/v1/events?kinds=source' | utf)
contains "Ereignis mit dem richtigen Satz" "$EVENTS" "loop.lab.test zeigt auf ntp-gui selbst – vermutlich schreibt dein DNS-Server den Namen um"
contains "Hinweis „Schleife durch DNS-Umschreibung“ in der Übersicht" "$(curl -s --max-time 20 http://127.0.0.1:18093/api/status)" '"key": "dns_loop"'
CHAIN=$(curl -s --max-time 20 http://127.0.0.1:18093/api/v1/enforce/check)
contains "Upstream-Kette im Selbsttest zeigt die Schleife" "$CHAIN" '"state": "self_address"'
# Abhilfe: eigener DNS für ntp-gui, der den Namen nicht umschreibt.
curl -s --max-time 10 -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"changes":{"dns_mode":"servers","dns_servers":["172.31.77.53:5353"]}}' http://127.0.0.1:18093/api/settings >/dev/null
for ((i = 0; i < 90; i++)); do
  grep -q "Schleife behoben: loop.lab.test" <<<"$(curl -s --max-time 10 'http://127.0.0.1:18093/api/v1/events?kinds=source' | utf)" && break
  sleep 1
done
contains "Mit eigenem DNS: „Schleife behoben“" "$(curl -s --max-time 10 'http://127.0.0.1:18093/api/v1/events?kinds=source' | utf)" \
  "Schleife behoben: loop.lab.test erreicht wieder einen fremden Server"
check "Keine Schleife mehr" '[]' "$(curl -s --max-time 10 http://127.0.0.1:18093/api/v1/loops | python3 -c 'import json,sys; print(json.load(sys.stdin)["loops"])' 2>/dev/null)"
docker rm -f "${PREFIX}-n" "${PREFIX}-o" "${PREFIX}-t" >/dev/null 2>&1
docker network rm "$LOOPNET" >/dev/null 2>&1

echo
echo "12f) GPS-Sperre und Holdover-Test per selectopts (1.5)"
# Zwei ntp-gui ohne eigene Quellen liefern ihre Uhr aus (Inselbetrieb, local stratum) und dienen
# als Netzquellen/Messreferenzen; der dritte hat dazu ein GPS auf /dev/null (die SHM-Refclock
# „GPS“ steht in chrony, liefert nur nichts). Geprüft wird, was chrony selbst meldet.
HONET="${PREFIX}-net2"
docker network create --subnet 172.31.78.0/24 "$HONET" >/dev/null
for n in p q; do
  docker run -d --name "${PREFIX}-${n}" --network "$HONET" --ip "172.31.78.1$([[ $n == p ]] && echo 1 || echo 2)" \
    -e NTP_POOLS="" -e NTP_SERVERS="" "$IMAGE" >/dev/null
done
docker run -d --name "${PREFIX}-r" --network "$HONET" --ip 172.31.78.20 -p 18094:8080 \
  -e NTP_POOLS="" -e NTP_SERVERS="172.31.78.11 172.31.78.12" -e NTP_SERVER_OPTIONS="iburst minpoll 4 maxpoll 4" \
  -e GPS_ENABLE=true -e GPS_DEVICE=/dev/null "$IMAGE" >/dev/null
wait_for_health http://127.0.0.1:18094/healthz 90 || true
# effopts <quelle> -> wirksame Optionen laut chronyc selectdata, z. B. "['noselect']" (leer: "[]")
effopts() {
  docker exec "${PREFIX}-r" python3 -c "import sys; sys.path.insert(0, '/app'); import chrony
print([r['effective_options'] for r in chrony.selectdata() if r['name'] == sys.argv[1]][:1] or 'fehlt')" "$1" 2>/dev/null
}
wait_effopts() { # wait_effopts <quelle> <erwartet> <sekunden>
  local i
  for ((i = 0; i < $3; i++)); do
    [[ "$(effopts "$1")" == "$2" ]] && return 0
    sleep 1
  done
  return 1
}
HOJSON=""
for ((i = 0; i < 90; i++)); do
  HOJSON=$(curl -s --max-time 10 http://127.0.0.1:18094/api/v1/holdover)
  grep -q '"ok": true' <<<"$HOJSON" && break
  sleep 1
done
contains "Holdover-Vorprüfung: zwei Messreferenzen erreichbar" "$HOJSON" '"ok": true'
check "GPS-Refclock in chrony auswählbar" "[[]]" "$(effopts GPS)"
check "GPS von Hand sperren" 200 "$(post -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' -d '{"action":"lock"}' http://127.0.0.1:18094/api/gnss)"
check "chronyc selectdata: GPS noselect" "[['noselect']]" "$(effopts GPS)"
check "Netzquelle bleibt auswählbar" "[[]]" "$(effopts 172.31.78.11)"
check "Sperrliste für den Supervisor geschrieben" "GPS" "$(docker exec "${PREFIX}-r" cat /var/lib/chrony/ntp-gui/noselect.list 2>/dev/null)"
# Einstellungen speichern startet chronyd neu – die Sperre muss danach wieder gesetzt werden.
curl -s --max-time 10 -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"changes":{"ntp_minsources":2}}' http://127.0.0.1:18094/api/settings >/dev/null
for ((i = 0; i < 60; i++)); do
  grep -q "minsources 2" <<<"$(docker exec "${PREFIX}-r" cat /etc/chrony/chrony.conf 2>/dev/null)" && break
  sleep 1
done
if wait_effopts GPS "[['noselect']]" 60; then ok "Sperre übersteht Einstellungs-Speichern (chronyd-Neustart)"; else bad "Sperre nach Neustart weg ($(effopts GPS))"; fi
EVENTS=$(curl -s --max-time 10 'http://127.0.0.1:18094/api/v1/events?kinds=gps' | utf)
contains "Ereignis: GPS von Hand gesperrt" "$EVENTS" "GPS von Hand gesperrt"
# Der Supervisor wählt das GPS direkt nach dem Start von chronyd wieder ab (noselect.list) – nicht erst
# der ~10-s-Prüftakt des Dashboards (dessen Ereignis „erneuert“ kommt dann nur noch als Rückfallebene).
contains "Supervisor: Sperre direkt nach chronyd-Start erneuert" "$(docker logs "${PREFIX}-r" 2>&1)" \
  "GPS-Sperre: GPS nach dem Start von chronyd wieder abgewählt"
check "GPS freigeben" 200 "$(post -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' -d '{"action":"unlock"}' http://127.0.0.1:18094/api/gnss)"
check "GPS wieder auswählbar" "[[]]" "$(effopts GPS)"
check "Sperrliste nach Freigabe entfernt" 1 "$(docker exec "${PREFIX}-r" sh -c 'test -e /var/lib/chrony/ntp-gui/noselect.list; echo $?')"
# Holdover: alle Quellen abwählen, dann abbrechen → alle wieder auswählbar.
for ((i = 0; i < 60; i++)); do
  grep -q '"ok": true' <<<"$(curl -s --max-time 10 http://127.0.0.1:18094/api/v1/holdover)" && break
  sleep 1
done
check "Holdover-Test starten" 200 "$(post -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
  -d '{"action":"start","hours":1,"include_network":true,"limit_ms":1000}' http://127.0.0.1:18094/api/holdover)"
check "Holdover: GPS noselect" "[['noselect']]" "$(effopts GPS)"
check "Holdover: Netzquelle noselect" "[['noselect']]" "$(effopts 172.31.78.12)"
MEASURED=""
for ((i = 0; i < 40; i++)); do
  MEASURED=$(curl -s --max-time 10 http://127.0.0.1:18094/api/v1/holdover | python3 -c 'import json,sys; print((json.load(sys.stdin).get("run") or {}).get("measured"))' 2>/dev/null)
  [[ "$MEASURED" == "2" ]] && break
  sleep 1
done
check "Holdover: abgewählte Netzquellen werden weiter gemessen" 2 "$MEASURED"
contains "Holdover-Hinweis in der Übersicht" "$(curl -s --max-time 20 http://127.0.0.1:18094/api/status)" '"key": "holdover_running"'
check "Holdover abbrechen" 200 "$(post -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' -d '{"action":"abort"}' http://127.0.0.1:18094/api/holdover)"
check "Nach dem Test: GPS auswählbar" "[[]]" "$(effopts GPS)"
check "Nach dem Test: Netzquellen auswählbar" "[[]]" "$(effopts 172.31.78.11)"
# Neustart von chronyd während des Tests → Test abgebrochen, Zustand sauber.
# 1.5.3: Ein neuer Test startet erst RESTART_PAUSE (10 s) nach dem letzten (409 bis dahin).
SECOND=""
for ((i = 0; i < 30; i++)); do
  SECOND=$(post -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' -d '{"action":"start","hours":2}' http://127.0.0.1:18094/api/holdover)
  [[ "$SECOND" == 200 ]] && break
  sleep 1
done
check "Zweiter Test startet nach kurzer Pause" 200 "$SECOND"
check "Zweiter Test: Netzquelle noselect" "[['noselect']]" "$(effopts 172.31.78.11)"
post -H 'X-NTP-GUI: 1' -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:18094/api/reload >/dev/null
HOJSON=""
for ((i = 0; i < 90; i++)); do
  HOJSON=$(curl -s --max-time 10 http://127.0.0.1:18094/api/v1/holdover | utf)
  grep -q '"outcome": "restart"' <<<"$HOJSON" && break
  sleep 1
done
contains "Neustart von chronyd bricht den Test ab" "$HOJSON" '"outcome": "restart"'
contains "Kein Test mehr aktiv" "$HOJSON" '"active": false'
check "Nach dem Abbruch: GPS auswählbar" "[[]]" "$(effopts GPS)"
contains "Ergebnis-Satz gespeichert" "$HOJSON" "chronyd wurde neu gestartet – Test nach"
docker rm -f "${PREFIX}-p" "${PREFIX}-q" "${PREFIX}-r" >/dev/null 2>&1
docker network rm "$HONET" >/dev/null 2>&1

echo
echo "12g) HTTPS per Caddy-Beispiel aus docs/integrationen/https.md (1.5, eigener Stack ab 1.5.1)"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TPL_DIR="$(mktemp -d)"
# Die Kommentar-Regel der Datei: „#  “ hinter der Einrückung löschen = alles einkommentiert.
sed -E 's/^( +)#  /\1/' "$REPO_ROOT/docker-compose.all-in-one.yml" > "$TPL_DIR/docker-compose.yml"
# Das Caddy-Beispiel der Doku (Block nach der Markierung „compose-caddy“) als eigene Compose-Datei.
awk '/<!-- compose-caddy/{f=1; next} f && /^```yaml/{p=1; next} p && /^```/{exit} p' \
  "$REPO_ROOT/docs/integrationen/https.md" > "$TPL_DIR/caddy-compose.yml"
if docker compose version >/dev/null 2>&1; then
  if docker compose -f "$REPO_ROOT/docker-compose.all-in-one.yml" config -q 2>/dev/null; then
    ok "Vorlage wie ausgeliefert ist gültiges Compose"
  else bad "Vorlage wie ausgeliefert ist kein gültiges Compose"; fi
  if docker compose -f "$REPO_ROOT/docker-compose.vps.yml" config -q 2>/dev/null; then
    ok "VPS-Vorlage ist gültiges Compose"
  else bad "VPS-Vorlage ist kein gültiges Compose"; fi
  if TPL_CFG=$(docker compose -f "$TPL_DIR/docker-compose.yml" config 2>&1); then
    ok "Vorlage mit allen Optionen ist gültiges Compose"
    contains "TRUSTED_PROXIES in der Vorlage" "$TPL_CFG" "TRUSTED_PROXIES: 127.0.0.1/32,::1/128"
    if grep -q "caddy" <<<"$TPL_CFG"; then bad "Vorlage enthält noch einen Caddy-Dienst"
    else ok "Vorlage ohne Caddy-Dienst (Caddy nur in der Doku)"; fi
  else bad "Vorlage mit allen Optionen ist kein gültiges Compose: $TPL_CFG"; fi
  if CADDY_CFG=$(docker compose -f "$TPL_DIR/caddy-compose.yml" config 2>&1); then
    ok "Caddy-Beispiel der Doku ist eigenständiges, gültiges Compose"
    contains "Caddy-Beispiel mit internen Zertifikaten" "$CADDY_CFG" "--internal-certs"
  else bad "Caddy-Beispiel der Doku ist kein gültiges Compose: $CADDY_CFG"; fi
else
  echo "  – docker compose fehlt, Compose-Prüfung übersprungen"
fi
CADDY_IMAGE="${CADDY_IMAGE:-$(sed -nE 's/^ +image: (caddy:[0-9.]+)$/\1/p' "$TPL_DIR/caddy-compose.yml" | head -1)}"
CADDY_IMAGE="${CADDY_IMAGE:-caddy:2.10.2}"
if ! docker image inspect "$CADDY_IMAGE" >/dev/null 2>&1; then
  docker pull -q "$CADDY_IMAGE" >/dev/null 2>&1 \
    || { docker pull -q "mirror.gcr.io/library/$CADDY_IMAGE" >/dev/null 2>&1 \
         && docker tag "mirror.gcr.io/library/$CADDY_IMAGE" "$CADDY_IMAGE"; }
fi
if docker image inspect "$CADDY_IMAGE" >/dev/null 2>&1; then
  # Wie das Beispiel: Caddy im selben Netz-Namensraum wie ntp-gui (dort: Host-Netzwerk), ntp-gui nur an 127.0.0.1.
  docker run -d --name "${PREFIX}-s" -p 18095:443 -p 18096:8080 \
    -e WEB_BIND=127.0.0.1 -e TRUSTED_PROXIES="127.0.0.1/32,::1/128" -e WEB_ACCESS_LOG=true \
    -e WEB_USER=admin -e WEB_PASSWORD=geheim123 \
    -e NTP_PORT=10140 -e NTP_POOLS="" -e NTP_SERVERS="" "$IMAGE" >/dev/null
  docker run -d --name "${PREFIX}-t" --network "container:${PREFIX}-s" "$CADDY_IMAGE" \
    caddy reverse-proxy --from https://zeitserver.lan --to 127.0.0.1:8080 --internal-certs >/dev/null
  # --noproxy: ein gesetztes HTTPS_PROXY schickte zeitserver.lan sonst über den Proxy.
  RESOLVE=(--noproxy '*' --resolve zeitserver.lan:18095:127.0.0.1)
  HTTPS_UP=0
  for ((i = 0; i < 90; i++)); do
    [[ "$(http -k "${RESOLVE[@]}" https://zeitserver.lan:18095/healthz)" == "200" ]] && { HTTPS_UP=1; break; }
    sleep 1
  done
  if [[ "$HTTPS_UP" == 1 ]]; then ok "Dashboard über HTTPS (Caddy) erreichbar"; else bad "Dashboard über HTTPS nicht erreichbar"; fi
  docker cp "${PREFIX}-t:/data/caddy/pki/authorities/local/root.crt" "$TPL_DIR/root.crt" >/dev/null 2>&1
  check "Zertifikat prüft gegen Caddys Root-Zertifikat" 200 \
    "$(http --cacert "$TPL_DIR/root.crt" "${RESOLVE[@]}" https://zeitserver.lan:18095/healthz)"
  check "Direkt per HTTP nicht erreichbar (WEB_BIND=127.0.0.1)" 000 "$(http http://127.0.0.1:18096/healthz)"
  check "Ohne Passwort auch über HTTPS 401" 401 "$(http --cacert "$TPL_DIR/root.crt" "${RESOLVE[@]}" https://zeitserver.lan:18095/api/v1)"
  check "Mit Passwort über HTTPS 200" 200 \
    "$(http --cacert "$TPL_DIR/root.crt" "${RESOLVE[@]}" -u admin:geheim123 -H 'X-Forwarded-For: 6.6.6.6' https://zeitserver.lan:18095/api/v1)"
  # Speichern über den Proxy: Origin passt zum (unveränderten) Host – sonst lehnte der CSRF-Schutz ab.
  check "Speichern über den Proxy klappt (Host bleibt erhalten)" 200 \
    "$(http --cacert "$TPL_DIR/root.crt" "${RESOLVE[@]}" -u admin:geheim123 -X POST -H 'Content-Type: application/json' \
        -H 'X-NTP-GUI: 1' -H 'Origin: https://zeitserver.lan:18095' -d '{"changes":{"web_title":"HTTPS-Test"}}' \
        https://zeitserver.lan:18095/api/settings)"
  STATUS_JSON=$(curl -s --max-time 10 --cacert "$TPL_DIR/root.crt" "${RESOLVE[@]}" -u admin:geheim123 \
    https://zeitserver.lan:18095/api/status)
  contains "Status über HTTPS lesbar" "$STATUS_JSON" '"insights"'
  if grep -q '"web_plain_http"\|"web_proxy_untrusted"\|"web_proxy_hop_plain"\|"web_proxy_no_proto"' <<<"$STATUS_JSON"; then
    bad "HTTPS über eingetragenen Proxy löst trotzdem einen HTTPS-Hinweis aus"
  else ok "Kein HTTPS-Hinweis bei HTTPS über eingetragenen Proxy"; fi
  ACCESS=$(docker logs "${PREFIX}-s" 2>&1 | grep '"GET /api/v1 HTTP' || true)
  if [[ -n "$ACCESS" ]] && ! grep -q '^127\.0\.0\.1 \|^6\.6\.6\.6 ' <<<"$ACCESS"; then
    ok "Zugriffsprotokoll nennt den Browser, nicht den Proxy und keine gefälschte Adresse"
  else bad "Zugriffsprotokoll: $(head -2 <<<"$ACCESS")"; fi
  docker rm -f "${PREFIX}-s" "${PREFIX}-t" >/dev/null 2>&1
else
  echo "  – Caddy-Image ($CADDY_IMAGE) nicht verfügbar, HTTPS-Start übersprungen"
fi
rm -rf "$TPL_DIR"

echo
echo "12h) VPS-Vorlage: schreibgeschützt, gehärtet, mit Anmeldung (1.9)"
# docker-compose.vps.yml unverändert, nur Image, Ports und Passwortdatei per Override – Host-Netzwerk.
VPS_DIR="$(mktemp -d)"
cp "$REPO_ROOT/docker-compose.vps.yml" "$VPS_DIR/vps.yml"
cp -r "$REPO_ROOT/app" "$REPO_ROOT/docker" "$REPO_ROOT/Dockerfile" "$VPS_DIR/" 2>/dev/null   # nur für „build: .“ in config
printf 'Vps-Pruef-%s\n' "$$" > "$VPS_DIR/web_password.txt"
chmod 600 "$VPS_DIR/web_password.txt"
cat > "$VPS_DIR/override.yml" <<YAML
services:
  ntp-gui:
    image: ${IMAGE}
    pull_policy: never
    container_name: ${PREFIX}-vps
    environment:
      WEB_PORT: "18187"
      NTP_PORT: "10137"
      NTP_POOLS: ""
      NTP_SERVERS: ""
secrets:
  web_password:
    file: ${VPS_DIR}/web_password.txt
YAML
VPSC=(docker compose -p "${PREFIX}-vps" -f "$VPS_DIR/vps.yml" -f "$VPS_DIR/override.yml")
VPW="admin:Vps-Pruef-$$"
if ! docker compose version >/dev/null 2>&1; then
  echo "  – docker compose fehlt, VPS-Vorlage übersprungen"
elif "${VPSC[@]}" up -d --no-build >/dev/null 2>&1 && wait_for_health http://127.0.0.1:18187/healthz 90; then
  ok "VPS-Vorlage startet mit read_only"
  check "Root-Dateisystem schreibgeschützt" true "$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "${PREFIX}-vps")"
  contains "no-new-privileges gesetzt" "$(docker inspect -f '{{.HostConfig.SecurityOpt}}' "${PREFIX}-vps")" "no-new-privileges"
  contains "Log-Rotation gesetzt" "$(docker inspect -f '{{.HostConfig.LogConfig.Config}}' "${PREFIX}-vps")" "max-size:10m"
  check "Schreiben ins Image scheitert" 1 "$(docker exec "${PREFIX}-vps" sh -c 'touch /etc/probe 2>/dev/null; echo $?')"
  VLOGS=$(docker logs "${PREFIX}-vps" 2>&1)
  contains "chrony.conf liegt unter /run" "$VLOGS" "Dateisystem schreibgeschützt"
  VCONF=$(docker exec "${PREFIX}-vps" cat /run/ntp-gui-conf/chrony.conf 2>/dev/null)
  contains "Ratelimit streng" "$VCONF" "ratelimit interval 1 burst 16 leak 2"
  VPID=$(docker exec "${PREFIX}-vps" pgrep -f -o '^python3 /app/server.py')
  VST=$(docker exec "${PREFIX}-vps" cat "/proc/${VPID}/status")
  check "VPS: Dashboard als ntpgui" 990 "$(awk '/^Uid:/ {print $2}' <<<"$VST")"
  check "VPS: Dashboard ohne Capabilities" 0000000000000000 "$(awk '/^CapEff:/ {print $2}' <<<"$VST")"
  check "VPS: ohne Anmeldung 401" 401 "$(http http://127.0.0.1:18187/api/status)"
  check "VPS: mit Passwort aus dem Secret 200" 200 "$(http -u "$VPW" http://127.0.0.1:18187/api/status)"
  check "VPS: chronyd antwortet dem Dashboard" True \
    "$(curl -s --max-time 10 -u "$VPW" http://127.0.0.1:18187/api/status | python3 -c "import json,sys; print(json.load(sys.stdin)['chrony_running'])" 2>/dev/null)"
  # Speichern mit Neustart der Dienste: braucht KILL (chronyd gehört _chrony).
  curl -s -o /dev/null --max-time 10 -u "$VPW" -X POST -H 'Content-Type: application/json' -H 'X-NTP-GUI: 1' \
    -d '{"changes":{"ntp_minsources":3,"web_title":"VPS-Uhr"}}' http://127.0.0.1:18187/api/settings
  VSTATE=""
  for _ in $(seq 1 40); do
    VSTATE=$(curl -s --max-time 5 -u "$VPW" http://127.0.0.1:18187/api/reload | python3 -c "import json,sys; print(json.load(sys.stdin).get('state'))" 2>/dev/null)
    [[ "$VSTATE" == "done" || "$VSTATE" == "error" ]] && break
    sleep 1
  done
  check "VPS: Speichern startet die Dienste neu" done "$VSTATE"
  # Passwortwechsel ohne Neustart: Inhalt der Secret-Datei ersetzen (gleiche Datei, Bind-Mount).
  printf 'Vps-Neu-%s\n' "$$" > "$VPS_DIR/web_password.txt"
  VNEW=""
  for _ in $(seq 1 45); do
    VNEW=$(http -u "admin:Vps-Neu-$$" http://127.0.0.1:18187/api/status)
    [[ "$VNEW" == 200 ]] && break
    sleep 1
  done
  check "VPS: neues Passwort gilt ohne Neustart" 200 "$VNEW"
  check "VPS: altes Passwort gilt nicht mehr" 401 "$(http -u "$VPW" http://127.0.0.1:18187/api/status)"
  VPW="admin:Vps-Neu-$$"
  docker restart "${PREFIX}-vps" >/dev/null 2>&1
  if wait_for_health http://127.0.0.1:18187/healthz 90; then ok "VPS: Neustart des Containers"; else bad "VPS: nach Neustart ungesund"; fi
  contains "VPS: Einstellung überlebt den Neustart" "$(curl -s --max-time 10 -u "$VPW" http://127.0.0.1:18187/api/settings)" "VPS-Uhr"
else
  bad "VPS-Vorlage startet nicht: $(docker logs "${PREFIX}-vps" 2>&1 | tail -n 5)"
fi
"${VPSC[@]}" down -v >/dev/null 2>&1
rm -rf "$VPS_DIR"; VPS_DIR=""

echo
echo "13) Sauberes Stoppen"
docker stop -t 15 "${PREFIX}-c" >/dev/null
check "Exit-Code bei SIGTERM" 0 "$(docker inspect -f '{{.State.ExitCode}}' "${PREFIX}-c")"
docker exec "${PREFIX}-a" pkill -x chronyd >/dev/null 2>&1
sleep 5
check "Exit-Code, wenn ein Dienst stirbt" 1 "$(docker inspect -f '{{.State.ExitCode}}' "${PREFIX}-a")"
contains "Watchdog meldet den per Signal beendeten chronyd" "$(docker logs "${PREFIX}-a" 2>&1)" "Dienst 'chronyd' (PID"

echo
echo "------------------------------------------------------------"
printf 'Bestanden: %d   Fehlgeschlagen: %d\n' "$PASS" "$FAIL"
[[ "$FAIL" -eq 0 ]]
