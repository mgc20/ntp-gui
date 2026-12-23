#!/usr/bin/env bash
# Rundgang „Verlauf im Raster“ (1.15): ein Testserver mit 3 Tagen erfundenem Verlauf samt Ereignissen
# (seed_bericht.py). Prüft auf der Seite Uhrqualität das Raster der Verläufe (kein Diagramm mit mehr als 40 % Leerraum
# daneben), den gekoppelten Cursor (Maus, Tastatur, Zeitleiste „Heute“, Ansage), Touch und Scrollen bei 390 px,
# Druck und „mehr Kontrast“. Aufruf aus dem Repository: tests/ui/verlauf.sh [Port] (Standard 20030).
# TOUR_SHOTS=<Ordner> legt Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT="${1:-20030}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-verlauf-XXXXXX")"

if ! node -e "require.resolve('playwright')" >/dev/null 2>&1; then
  rm -rf "$TMP"
  if [ "${TOUR_REQUIRE_PLAYWRIGHT:-}" = "1" ]; then
    echo "Node mit Playwright fehlt – Rundgang nicht möglich." >&2
    exit 3
  fi
  echo "Node mit Playwright fehlt – Rundgang übersprungen." >&2
  exit 0
fi

PID=""
cleanup() {
  if [ -n "$PID" ]; then
    kill "$PID" 2>/dev/null || true
    for _i in $(seq 1 50); do kill -0 "$PID" 2>/dev/null || break; sleep 0.2; done
    kill -9 "$PID" 2>/dev/null || true
    wait "$PID" 2>/dev/null || true
  fi
  if [ -n "${TOUR_SERVER_LOG:-}" ]; then cat "$TMP/server.log" >"$TOUR_SERVER_LOG" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

mkdir -p "$TMP/data" "$TMP/run" "$TMP/etc"
python3 "$HERE/seed_bericht.py" "$TMP/data" 3
NTPGUI_DATA_DIR="$TMP/data" NTPGUI_RUN_DIR="$TMP/run" CHRONY_CONF="$TMP/etc/chrony.conf" \
PTP4L_CONF="$TMP/etc/ptp4l.conf" NTPGUI_NTS_CERT_DIR="$TMP/nts-certs" \
NTPGUI_CHRONYC="$HERE/fake_chronyc.py" WEB_BIND=127.0.0.1 WEB_PORT="$PORT" \
  python3 "$ROOT/app/server.py" >"$TMP/server.log" 2>&1 &
PID="$!"
for _ in $(seq 1 50); do
  if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$PORT/" 2>/dev/null; then break; fi
  sleep 0.2
done
sleep "${TOUR_WARMUP:-3}"
node "$HERE/verlauf.js" "http://127.0.0.1:$PORT"
