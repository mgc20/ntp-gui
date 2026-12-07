#!/usr/bin/env bash
# Rundgang „E-Mail-Kanal“ (1.16, #/system/benachrichtigungen): ein Testserver und daneben der kleine Test-SMTP-Server
# aus tests/_smtp_server.py (nur 127.0.0.1, ohne Verschlüsselung; OUTBOUND_TARGETS=loopback erlaubt das Ziel).
# mail.js legt einen E-Mail-Kanal an, prüft die Ablehnung von Klartext an eine öffentliche Adresse, schickt eine
# Testnachricht und prüft, dass sie ankommt; Bildschirmfotos des Kanal-Dialogs bei 390 und 1440 px.
# Aufruf aus dem Repository: tests/ui/mail.sh [Port des Servers] (Standard 20340).
#   TOUR_SHOTS=<Ordner> legt die Bildschirmfotos dort ab.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PORT="${1:-20340}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ntpgui-mail-XXXXXX")"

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

mkdir -p "$TMP/data" "$TMP/run" "$TMP/etc" "$TMP/mails"
python3 "$ROOT/tests/_smtp_server.py" "$TMP/smtp.port" "$TMP/mails" >"$TMP/smtp.log" 2>&1 &
PIDS+=("$!")
for _ in $(seq 1 50); do [ -s "$TMP/smtp.port" ] && break; sleep 0.1; done
NTPGUI_DATA_DIR="$TMP/data" NTPGUI_RUN_DIR="$TMP/run" CHRONY_CONF="$TMP/etc/chrony.conf" \
PTP4L_CONF="$TMP/etc/ptp4l.conf" NTPGUI_NTS_CERT_DIR="$TMP/nts-certs" OUTBOUND_TARGETS=loopback \
NTPGUI_CHRONYC="$HERE/fake_chronyc.py" WEB_BIND=127.0.0.1 WEB_PORT="$PORT" \
  python3 "$ROOT/app/server.py" >"$TMP/server.log" 2>&1 &
PIDS+=("$!")
for _ in $(seq 1 50); do
  if python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=1)" "http://127.0.0.1:$PORT/" 2>/dev/null; then break; fi
  sleep 0.2
done
sleep "${TOUR_WARMUP:-3}"
TOUR_MAILS="$TMP/mails" node "$HERE/mail.js" "http://127.0.0.1:$PORT" "$(cat "$TMP/smtp.port")"
