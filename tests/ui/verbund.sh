#!/usr/bin/env bash
# Rundgang „Eigene Instanzen“ (1.14): zwei Testserver mit erfundenem chronyc und OUTBOUND_TARGETS=loopback, die
# sich gegenseitig eintragen, dazu eine bösartige Gegenstelle (verbund.js). Prüft Kacheln mit Urteil binnen 60 s,
# Ablehnung gesperrter Ziele, ungültige Antworten und Titel nur als Text; Bildschirmfotos bei 390 und 1440 px.
# Aufruf aus dem Repository: tests/ui/verbund.sh [Port A] [Port B] [Port der bösartigen Gegenstelle]
#   (Standard 19800 19801 19802). TOUR_SHOTS=<Ordner> legt die Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT_A="${1:-19800}"
PORT_B="${2:-19801}"
PORT_FAKE="${3:-19802}"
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

start_server a "$PORT_A"
start_server b "$PORT_B"
for port in "$PORT_A" "$PORT_B"; do
  for _ in $(seq 1 50); do
    if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$port/" 2>/dev/null; then break; fi
    sleep 0.2
  done
done
sleep "${TOUR_WARMUP:-5}"
node "$HERE/verbund.js" "http://127.0.0.1:$PORT_A" "http://127.0.0.1:$PORT_B" "$PORT_FAKE"
