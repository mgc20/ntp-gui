#!/usr/bin/env bash
# Rundgang „Eigene Instanzen“ (1.14): zwei Testserver mit erfundenem chronyc und OUTBOUND_TARGETS=loopback, die
# sich gegenseitig eintragen, dazu eine bösartige Gegenstelle (verbund.js). Prüft Kacheln mit Urteil binnen 60 s,
# Ablehnung gesperrter Ziele, ungültige Antworten und Titel nur als Text; Bildschirmfotos bei 390 und 1440 px.
# Gegenmessung: Ein Test-NTP-Server (tests/fake_ntp.py) mit +5 ms Versatz steht für Port 123 der Gegenstellen
# (NTPGUI_PEER_NTP_PORT) – die Kachel zeigt „Abweichung zu mir“ mit Verlauf, nach zwei Messungen über der
# Toleranz von 1 ms entsteht genau ein Ereignis „Abweichung über Toleranz“.
# Ein dritter Testserver C mit Passwort und CLOCK_PUBLIC prüft, dass die offene Uhr nichts über andere Server verrät.
# Aufruf aus dem Repository: tests/ui/verbund.sh [Port A] [Port B] [Port der bösartigen Gegenstelle] [NTP-Port] [Port C]
#   (Standard 19800 19801 19802 19803 19804). TOUR_MOTION_ONLY=1: nur Bewegung und Vollbild (verbund.bewegung.js).
#   TOUR_COMPARE_ONLY=1: nur Einstellungen vergleichen und NTS-Schalter (verbund.vergleich.js).
#   TOUR_SHOTS=<Ordner> legt die Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT_A="${1:-19800}"
PORT_B="${2:-19801}"
PORT_FAKE="${3:-19802}"
PORT_NTP="${4:-19803}"
PORT_C="${5:-19804}"
export TOUR_C_USER="rundgang" TOUR_C_PASSWORD="nur-fuer-den-rundgang"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-verbund-XXXXXX")"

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
start_server() {
  local name="$1" port="$2"
  mkdir -p "$TMP/$name/data" "$TMP/$name/run" "$TMP/$name/etc"
  NTPGUI_DATA_DIR="$TMP/$name/data" NTPGUI_RUN_DIR="$TMP/$name/run" CHRONY_CONF="$TMP/$name/etc/chrony.conf" \
  PTP4L_CONF="$TMP/$name/etc/ptp4l.conf" NTPGUI_NTS_CERT_DIR="$TMP/$name/nts-certs" \
  NTPGUI_CHRONYC="$HERE/fake_chronyc.py" WEB_BIND=127.0.0.1 WEB_PORT="$port" OUTBOUND_TARGETS=loopback \
  NTPGUI_PEER_NTP_PORT="$PORT_NTP" \
    python3 "$ROOT/app/server.py" >"$TMP/$name/server.log" 2>&1 &
  PIDS+=("$!")
}
cleanup() {
  for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${PIDS[@]}"; do
    for _i in $(seq 1 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
    kill -9 "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
  if [ -n "${TOUR_SERVER_LOG:-}" ]; then cat "$TMP"/*/server.log >"$TOUR_SERVER_LOG" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

python3 "$ROOT/tests/fake_ntp.py" "$PORT_NTP" 5 >"$TMP/fake_ntp.log" 2>&1 &
PIDS+=("$!")
start_server a "$PORT_A"
start_server b "$PORT_B"
WEB_USER="$TOUR_C_USER" WEB_PASSWORD="$TOUR_C_PASSWORD" CLOCK_PUBLIC=true start_server c "$PORT_C"
for port in "$PORT_A" "$PORT_B" "$PORT_C"; do
  for _ in $(seq 1 50); do
    if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$port/healthz" 2>/dev/null; then break; fi
    sleep 0.2
  done
done
sleep "${TOUR_WARMUP:-5}"
node "$HERE/verbund.js" "http://127.0.0.1:$PORT_A" "http://127.0.0.1:$PORT_B" "$PORT_FAKE" "http://127.0.0.1:$PORT_C"
