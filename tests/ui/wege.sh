#!/usr/bin/env bash
# Rundgang „Kurze Wege“: ein Testserver mit Pool-Mitgliedern (NTPGUI_FAKE_CHRONYC_POOL=1) und einer mit Leserechten.
# wege.js prüft den Sprung zu einem Feld, die Wege von einer Quelle zu ihrem Eintrag, die Aufgaben der Suche, das Anlegen
# und Testen eines ntfy-Kanals gegen einen eigenen Empfänger auf 127.0.0.1 und die Tippflächen bei 390 und 820 px.
# Aufruf aus dem Repository: tests/ui/wege.sh [Port] (Standard 20440; der Port darüber gehört dem Server mit Leserechten).
#   TOUR_SHOTS=<Ordner> legt Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT="${1:-20440}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-wege-XXXXXX")"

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

start() {   # Name, Port, weitere Variablen
  local dir="$TMP/$1" port="$2"; shift 2
  mkdir -p "$dir/data" "$dir/run" "$dir/etc"
  env "$@" NTPGUI_DATA_DIR="$dir/data" NTPGUI_RUN_DIR="$dir/run" CHRONY_CONF="$dir/etc/chrony.conf" \
  PTP4L_CONF="$dir/etc/ptp4l.conf" NTPGUI_NTS_CERT_DIR="$dir/nts-certs" OUTBOUND_TARGETS=loopback NTPGUI_FAKE_CHRONYC_POOL=1 \
  NTPGUI_CHRONYC="$HERE/fake_chronyc.py" WEB_BIND=127.0.0.1 WEB_PORT="$port" \
    python3 "$ROOT/app/server.py" >>"$TMP/server.log" 2>&1 &
  PIDS+=("$!")
  for _ in $(seq 1 50); do
    if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$port/" 2>/dev/null; then break; fi
    sleep 0.2
  done
}
start haupt "$PORT"
start lesen "$((PORT + 1))" WEB_READONLY=true
sleep "${TOUR_WARMUP:-3}"
node "$HERE/wege.js" "http://127.0.0.1:$PORT" "http://127.0.0.1:$((PORT + 1))"
