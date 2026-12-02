#!/usr/bin/env bash
# Rundgang „Meldung“ (1.14): Fehlermeldungen mit Code, Ursache, „Was tun?“, kopierbaren Details und „Log dieser
# Minute“. Ein Testserver mit erfundenem chronyc, dessen Ausgabe wie im Container durch logtee.py läuft (gestempelte
# Zeilen in ntp-gui.log). meldung.js schaltet chronyd per Zustandsdatei ab („crit“) und provoziert eine 403.
# Aufruf aus dem Repository: tests/ui/meldung.sh [Port] (Standard 19940). TOUR_SHOTS=<Ordner> legt die
# Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT="${1:-19940}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-meldung-XXXXXX")"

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
    pkill -P "$PID" 2>/dev/null || true
    kill "$PID" 2>/dev/null || true
    for _i in $(seq 1 50); do kill -0 "$PID" 2>/dev/null || break; sleep 0.2; done
    kill -9 "$PID" 2>/dev/null || true
    wait "$PID" 2>/dev/null || true
  fi
  if [ -n "${TOUR_SERVER_LOG:-}" ]; then cp "$TMP/run/ntp-gui.log" "$TOUR_SERVER_LOG" 2>/dev/null || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

mkdir -p "$TMP/data" "$TMP/run" "$TMP/etc"
echo ok >"$TMP/state"
(
  NTPGUI_DATA_DIR="$TMP/data" NTPGUI_RUN_DIR="$TMP/run" CHRONY_CONF="$TMP/etc/chrony.conf" \
  PTP4L_CONF="$TMP/etc/ptp4l.conf" NTPGUI_NTS_CERT_DIR="$TMP/nts-certs" \
  NTPGUI_CHRONYC="$HERE/fake_chronyc.py" NTPGUI_FAKE_CHRONYC_STATE="$TMP/state" WEB_BIND=127.0.0.1 WEB_PORT="$PORT" \
    python3 -u "$ROOT/app/server.py" 2>&1 | python3 -u "$ROOT/app/logtee.py" "$TMP/run/ntp-gui.log" >/dev/null
) &
PID="$!"
for _ in $(seq 1 50); do
  if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$PORT/" 2>/dev/null; then break; fi
  sleep 0.2
done
sleep "${TOUR_WARMUP:-3}"
node "$HERE/meldung.js" "http://127.0.0.1:$PORT" "$TMP/state"
