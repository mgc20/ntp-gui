#!/usr/bin/env bash
# Rundgang „Autopilot“ (1.21, #/system/autopilot): ein Testserver mit erfundenem chronyc und einer vorbereiteten Datenbank
# (seed_autopilot.py). autopilot.js zeigt die Seite leer, mit Vorschlägen, geplant, wartend, schreibgeschützt und mit einer
# Quelle aus der Umgebung – bei 390 und 1280 px, hell und dunkel.
# Aufruf aus dem Repository: tests/ui/autopilot.sh [Port] (Standard 20360).
#   TOUR_SHOTS=<Ordner> legt die Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT="${1:-20360}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-autopilot-XXXXXX")"
PID=""

stop_server() {
  if [ -n "$PID" ]; then
    kill "$PID" 2>/dev/null || true
    for _i in $(seq 1 50); do kill -0 "$PID" 2>/dev/null || break; sleep 0.1; done
    kill -9 "$PID" 2>/dev/null || true
    wait "$PID" 2>/dev/null || true
    PID=""
  fi
}
cleanup() {
  stop_server
  if [ -n "${TOUR_SERVER_LOG:-}" ]; then cat "$TMP"/server.log >"$TOUR_SERVER_LOG" 2>/dev/null || true; fi
  rm -rf "${TMP:?}"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

if ! node -e "require.resolve('playwright')" >/dev/null 2>&1; then
  if [ "${TOUR_REQUIRE_PLAYWRIGHT:-}" = "1" ]; then
    echo "Node mit Playwright fehlt – Rundgang nicht möglich." >&2
    exit 3
  fi
  echo "Node mit Playwright fehlt – Rundgang übersprungen." >&2
  exit 0
fi

found=0
for state in leer vorschlag geplant wartet schreibschutz umgebung; do
  DIR="$TMP/$state"
  mkdir -p "$DIR/data" "$DIR/run" "$DIR/etc"
  extra=(NTPGUI_UI_TEST=1)
  if [ "$state" = schreibschutz ]; then extra=(WEB_READONLY=true); fi
  if [ "$state" = umgebung ]; then extra=("NTP_SERVERS=schief.example.net,192.0.2.1"); fi
  vars=(NTPGUI_DATA_DIR="$DIR/data" NTPGUI_RUN_DIR="$DIR/run" CHRONY_CONF="$DIR/etc/chrony.conf" PTP4L_CONF="$DIR/etc/ptp4l.conf"
    NTPGUI_NTS_CERT_DIR="$DIR/nts-certs" NTPGUI_CHRONYC="$HERE/fake_chronyc.py" NTPGUI_CHRONYD="$DIR/kein-chronyd"
    WEB_BIND=127.0.0.1 WEB_PORT="$PORT")
  env "${vars[@]}" "${extra[@]}" python3 "$HERE/seed_autopilot.py" "$state"
  env "${vars[@]}" "${extra[@]}" python3 "$ROOT/app/server.py" >>"$TMP/server.log" 2>&1 &
  PID=$!
  for _ in $(seq 1 50); do
    if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$PORT/" 2>/dev/null; then break; fi
    sleep 0.2
  done
  sleep "${TOUR_WARMUP:-3}"
  node "$HERE/autopilot.js" "http://127.0.0.1:$PORT" "$state" || found=1
  stop_server
done
if [ "$found" != 0 ]; then echo "Rundgang „Autopilot“: Befunde, siehe oben" >&2; exit 1; fi
echo "Rundgang „Autopilot“: ohne Befund"
