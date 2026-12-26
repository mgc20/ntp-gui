#!/usr/bin/env bash
# Rundgang „Gerät verwalten“: ein Testserver mit erfundenem chronyc und OUTBOUND_TARGETS=loopback, dazu ein
# Test-NTP-Server (tests/fake_ntp.py, +3 ms, Referenz-ID 192.168.1.10) für Port 123 der Geräte
# (NTPGUI_DEVICE_NTP_PORT). geraete.js prüft im ersten Teil Dialog und Detailseite mit den Beispielantworten aus
# devices_beispiel.json bei 390, 820 und 1440 px, hell und dunkel, im zweiten Teil die regelmäßige Prüfung mit dem
# echten Server: Zustand, abgelehnte Ziele, Zeilen für chrony, genau ein Ereignis, /metrics nur mit Kürzeln.
# Aufruf aus dem Repository: tests/ui/geraete.sh [Port des Servers] [NTP-Port] (Standard 20300 20301).
#   TOUR_SHOTS=<Ordner> legt die Bildschirmfotos dort ab. TOUR_EVENT_WAIT=0 überspringt das Warten auf das
#   Ereignis (das braucht eine zweite Prüfung nach 64 s). TOUR_PART=1 oder 2 läuft nur einen Teil.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT="${1:-20300}"
PORT_NTP="${2:-20301}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-geraete-XXXXXX")"

if ! node -e "require.resolve('playwright')" >/dev/null 2>&1; then
  rm -rf "$TMP"
  if [ "${TOUR_REQUIRE_PLAYWRIGHT:-}" = "1" ]; then
    echo "Node mit Playwright fehlt – Rundgang nicht möglich." >&2
    exit 3
  fi
  echo "Node mit Playwright fehlt – Rundgang übersprungen." >&2
  exit 0
fi

PIDS=()
cleanup() {
  for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${PIDS[@]}"; do
    for _i in $(seq 1 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
    kill -9 "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
  if [ -n "${TOUR_SERVER_LOG:-}" ]; then cat "$TMP"/server.log >"$TOUR_SERVER_LOG" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

python3 "$ROOT/tests/fake_ntp.py" "$PORT_NTP" 3 192.168.1.10 >"$TMP/fake_ntp.log" 2>&1 &
PIDS+=("$!")
mkdir -p "$TMP/data" "$TMP/run" "$TMP/etc"
NTPGUI_DATA_DIR="$TMP/data" NTPGUI_RUN_DIR="$TMP/run" CHRONY_CONF="$TMP/etc/chrony.conf" \
PTP4L_CONF="$TMP/etc/ptp4l.conf" NTPGUI_NTS_CERT_DIR="$TMP/nts-certs" \
NTPGUI_CHRONYC="$HERE/fake_chronyc.py" WEB_BIND=127.0.0.1 WEB_PORT="$PORT" OUTBOUND_TARGETS=loopback \
NTPGUI_DEVICE_NTP_PORT="$PORT_NTP" NTPGUI_FAKE_CHRONYC_REMOTE_REF=192.168.1.10 \
  python3 "$ROOT/app/server.py" >"$TMP/server.log" 2>&1 &
PIDS+=("$!")
for _ in $(seq 1 50); do
  if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$PORT/" 2>/dev/null; then break; fi
  sleep 0.2
done
sleep "${TOUR_WARMUP:-3}"
node "$HERE/geraete.js" "http://127.0.0.1:$PORT"
