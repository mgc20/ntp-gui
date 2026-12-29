#!/usr/bin/env bash
# Rundgang „Umzug auf ein neues Gerät“ (1.22): der ganze Weg über echte Dashboards. Ein altes Gerät mit Login, Kanälen, API-Schlüssel und
# eigenem NTS-Zertifikat, dazu vier frische neue Geräte (hell und dunkel, 390 und 1280 px). Nur den root-Teil der NTS-Stelle spielt
# seed_umzug.py nach.
# Aufruf aus dem Repository: tests/ui/umzug.sh [Port] (Standard 20510; belegt fünf Ports ab dort).
#   TOUR_SHOTS=<Ordner> legt die Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT="${1:-20510}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-umzug-XXXXXX")"

if ! node -e "require.resolve('playwright')" >/dev/null 2>&1; then
  rm -rf "${TMP:?}"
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
  if [ -n "${TOUR_SERVER_LOG:-}" ]; then cat "$TMP"/*.log >"$TOUR_SERVER_LOG" 2>/dev/null || true; fi
  rm -rf "${TMP:?}"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

# start <Name> <Port> [NAME=WERT …]: ein Dashboard mit eigenem Daten- und Laufordner
start() {
  local dir="$TMP/$1" port="$2"
  shift 2
  mkdir -p "$dir/data" "$dir/run" "$dir/etc"
  echo 1 >"$dir/run/supervisor.pid"   # sonst schreibt das Dashboard keine Anforderungen
  env NTPGUI_DATA_DIR="$dir/data" NTPGUI_RUN_DIR="$dir/run" NTPGUI_REQUEST_DIR="$dir/run" CHRONY_CONF="$dir/etc/chrony.conf" \
    PTP4L_CONF="$dir/etc/ptp4l.conf" NTPGUI_NTS_CERT_DIR="$dir/nts-certs" NTPGUI_CHRONYC="$HERE/fake_chronyc.py" \
    WEB_BIND=127.0.0.1 WEB_PORT="$port" "$@" python3 "$ROOT/app/server.py" >"$dir.log" 2>&1 &
  PIDS+=("$!")
}

mkdir -p "$TMP/alt/data" "$TMP/alt/run"
NTPGUI_DATA_DIR="$TMP/alt/data" NTPGUI_RUN_DIR="$TMP/alt/run" python3 "$HERE/seed_umzug.py" alt | tail -n 1 >"$TMP/api-schluessel"
echo "erfunden" >"$TMP/alt/run/ntp-gui-ca.crt"
start alt "$PORT" NTS_SERVER=true NTS_OWN_CA=true NTS_SERVER_NAME=zeit.example.com EXTRA_CHRONY_CONF="# von Hand" \
  GPS_ENABLE=true GPS_DEVICE=/dev/ttyACM-rundgang
NEW=()
for i in 1 2 3 4; do
  start "neu$i" "$((PORT + i))"
  NEW+=("$TMP/neu$i/run")
done
touch "$TMP/neu1/run/erst-nein"   # dort klappt die NTS-Stelle erst beim zweiten Mal
python3 "$HERE/seed_umzug.py" root "$TMP/container-log" "$TMP/alt/run" "${NEW[@]}" >"$TMP/root.log" 2>&1 &
PIDS+=("$!")
for i in 0 1 2 3 4; do
  for _ in $(seq 1 50); do
    if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$((PORT + i))/healthz" 2>/dev/null; then break; fi
    if (exec 3<>"/dev/tcp/127.0.0.1/$((PORT + i))") 2>/dev/null; then break; fi
    sleep 0.2
  done
done
sleep "${TOUR_WARMUP:-3}"
node "$HERE/umzug.js" "$PORT" "$TMP"
