#!/usr/bin/env bash
# Rundgang „Quellen-Zeugnis“ (1.14): ein Testserver mit sieben Tagen erfundenem Verlauf (seed_zeugnis.py: eine
# Quelle um +5 ms verstellt, Pool-Mitglieder) und einer ohne Verlauf (zeugnis.js). Prüft die Tabelle „Zeugnis“ auf
# der Zeitquellen-Seite, den Hinweis in der Übersicht und den Leerzustand; Bildschirmfotos bei 390 und 1440 px.
# Aufruf aus dem Repository: tests/ui/zeugnis.sh [Port mit Verlauf] [Port ohne Verlauf]
#   (Standard 19930 19931). TOUR_SHOTS=<Ordner> legt die Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT_A="${1:-19930}"
PORT_B="${2:-19931}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-zeugnis-XXXXXX")"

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
  NTPGUI_CHRONYC="$HERE/fake_chronyc.py" NTPGUI_FAKE_CHRONYC_POOL=1 WEB_BIND=127.0.0.1 WEB_PORT="$port" \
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

mkdir -p "$TMP/a/data"
python3 "$HERE/seed_zeugnis.py" "$TMP/a/data" 7
start_server a "$PORT_A"
start_server b "$PORT_B"
for port in "$PORT_A" "$PORT_B"; do
  for _ in $(seq 1 50); do
    if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$port/" 2>/dev/null; then break; fi
    sleep 0.2
  done
done
sleep "${TOUR_WARMUP:-5}"
node "$HERE/zeugnis.js" "http://127.0.0.1:$PORT_A" "http://127.0.0.1:$PORT_B"
