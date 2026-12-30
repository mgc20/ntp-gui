#!/usr/bin/env bash
# Rundgang „GPS im Netz“ (Karte auf der GPS-Seite): ein Testserver mit erfundenem chronyc (fake_chronyc.py) und einem kleinen
# NTP-Server (tests/fake_ntp.py) als GPS-Gerät. netgps.js geht die drei Schritte durch, lässt das Gerät mitzählen, nimmt es
# zurück und zeigt alle Zustände, bei 390 und 1280 px, hell und dunkel.
# Aufruf aus dem Repository: tests/ui/netgps.sh [Port] (Standard 20380; der NTP-Server nutzt den Port darüber).
#   TOUR_SHOTS=<Ordner> legt die Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT="${1:-20380}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-netgps-XXXXXX")"
PID=""
NTP_PID=""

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
  if [ -n "$NTP_PID" ]; then kill "$NTP_PID" 2>/dev/null || true; fi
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

python3 "$ROOT/tests/fake_ntp.py" "$((PORT + 1))" 0.2 - 1 &
NTP_PID=$!

found=0
for state in ablauf zustand schreibschutz; do
  DIR="$TMP/$state"
  mkdir -p "$DIR/data" "$DIR/run" "$DIR/etc"
  extra=(NTPGUI_UI_TEST=1)
  if [ "$state" = schreibschutz ]; then extra=(WEB_READONLY=true); fi
  vars=(NTPGUI_DATA_DIR="$DIR/data" NTPGUI_RUN_DIR="$DIR/run" CHRONY_CONF="$DIR/etc/chrony.conf" PTP4L_CONF="$DIR/etc/ptp4l.conf"
    NTPGUI_NTS_CERT_DIR="$DIR/nts-certs" NTPGUI_CHRONYC="$HERE/fake_chronyc.py" NTPGUI_CHRONYD="$DIR/kein-chronyd"
    NTPGUI_FAKE_CHRONYC_NETGPS="$DIR/geraet" NTPGUI_DEVICE_NTP_PORT="$((PORT + 1))" WEB_BIND=127.0.0.1 WEB_PORT="$PORT"
    OUTBOUND_TARGETS=loopback NTP_SERVERS=192.0.2.1,198.51.100.7,203.0.113.9)
  if [ "$state" != ablauf ]; then echo "ok 127.0.0.1" >"$DIR/geraet"; fi
  env "${vars[@]}" "${extra[@]}" python3 "$ROOT/app/server.py" >>"$TMP/server.log" 2>&1 &
  PID=$!
  for _ in $(seq 1 50); do
    if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$PORT/" 2>/dev/null; then break; fi
    sleep 0.2
  done
  sleep "${TOUR_WARMUP:-3}"
  node "$HERE/netgps.js" "http://127.0.0.1:$PORT" "$state" "$DIR/geraet" || found=1
  stop_server
done
if [ "$found" != 0 ]; then echo "Rundgang „GPS im Netz“: Befunde, siehe oben" >&2; exit 1; fi
echo "Rundgang „GPS im Netz“: ohne Befund"
