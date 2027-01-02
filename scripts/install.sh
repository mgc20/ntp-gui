#!/usr/bin/env bash
# ntp-gui installieren: Docker (falls es fehlt), ntp-gui und ein freier Port 123.
#
#   sudo bash install.sh              # Zeit aus dem Internet
#   sudo bash install.sh --gps        # mit USB-GPS an diesem Gerät
#   sudo bash install.sh --hilfe      # alle Möglichkeiten
#
# Noch einmal starten aktualisiert ntp-gui. Deine Compose-Datei und deine Daten bleiben dabei, wie sie sind.
# Läuft unter Debian, Ubuntu und Raspberry Pi OS (64 Bit). ntp-gui stellt die Uhr dieses Geräts.
set -euo pipefail
export LC_ALL=C

SOURCE="${NTPGUI_QUELLE:-https://raw.githubusercontent.com/mgc20/ntp-gui/main}"
TIME_SERVICES=(systemd-timesyncd chrony chronyd ntp ntpsec openntpd)

dir=/opt/ntp-gui ; gps=0 ; device="" ; action=install

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
die() { printf '\nFehler: %s\n' "$*" >&2; exit 1; }

help() {
  cat <<'H'
ntp-gui installieren oder aktualisieren

  sudo bash install.sh [Optionen]

  --gps             nutzt einen USB-GPS-Empfänger an diesem Gerät
  --empfaenger PFAD anderer Anschluss, zum Beispiel /dev/ttyUSB0 (schaltet --gps ein)
  --ordner PFAD     Ordner für die Compose-Datei (Standard /opt/ntp-gui)
  --entfernen       stoppt ntp-gui und schaltet den alten Zeitdienst wieder ein. Deine Daten bleiben.
  --hilfe           diese Hilfe
H
}

need() { [[ $# -ge 2 && -n $2 ]] || die "Nach $1 fehlt ein Wert."; }

parse() {
  while (( $# )); do
    case $1 in
      --gps) gps=1 ;;
      --empfaenger) need "$@"; [[ $2 =~ ^/dev/tty[A-Za-z0-9]+$ ]] || die "„$2“ ist kein Anschluss wie /dev/ttyACM0."
                    device=$2; gps=1; shift ;;
      --ordner) need "$@"; [[ $2 =~ ^/[A-Za-z0-9/_.-]+$ ]] || die "Der Ordner braucht einen vollen Pfad ohne Leerzeichen."; dir=$2; shift ;;
      --entfernen) action=remove ;;
      --hilfe|-h|--help) help; exit 0 ;;
      *) die "„$1“ kenne ich nicht. Hilfe: --hilfe" ;;
    esac
    shift
  done
}

check_host() {
  command -v systemctl >/dev/null || die "Das Skript braucht ein Linux mit systemd, zum Beispiel Debian, Ubuntu oder Raspberry Pi OS."
  if command -v pveversion >/dev/null; then
    die "Das ist der Proxmox-Host selbst. Leg eine VM an und starte das Skript darin. Anleitung: docs/integrationen/proxmox.md"
  fi
  if systemd-detect-virt --container --quiet 2>/dev/null; then
    die "Das hier ist ein Container (LXC). Er teilt sich die Uhr mit seinem Host, ntp-gui könnte sie nicht stellen. Nimm eine VM."
  fi
  case $(uname -m) in
    x86_64|amd64|aarch64|arm64) ;;
    *) die "ntp-gui braucht ein 64-Bit-System. Soll dieses Gerät nur GPS liefern, nimm scripts/gps-geraet.sh." ;;
  esac
}

find_gps() {
  local found=() path
  if [[ -z $device ]]; then
    for path in /dev/ttyACM* /dev/ttyUSB*; do [[ ! -e $path ]] || found+=("$path"); done
    (( ${#found[@]} )) || die "Kein USB-Empfänger gefunden. Steckt er? In einer VM musst du ihn erst durchreichen.
Ubuntu-Cloud-Images fehlt oft der Treiber: apt install linux-image-generic, dann neu starten."
    (( ${#found[@]} == 1 )) || die "Mehrere Geräte gefunden: ${found[*]}. Wähl eins mit --empfaenger."
    device=${found[0]}
  fi
  [[ -e $device ]] || die "$device gibt es nicht. Steckt der Empfänger?"
  say "GPS-Empfänger: $device"
}

fetch() { curl -fsSL --retry 3 -o "$2" "$1" || die "Herunterladen hat nicht geklappt: $1"; }

install_docker() {
  local tmp
  if ! command -v curl >/dev/null; then
    command -v apt-get >/dev/null || die "Installier zuerst curl."
    apt-get update -q && apt-get install -y -q curl ca-certificates
  fi
  if ! command -v docker >/dev/null; then
    step "Docker installieren (offizielles Skript von get.docker.com)"
    tmp=$(mktemp)
    fetch https://get.docker.com "$tmp"
    sh "$tmp"
    rm -f "$tmp"
  fi
  docker compose version >/dev/null 2>&1 || die "Docker ist da, aber „docker compose“ fehlt. Installier das Paket docker-compose-plugin."
  docker info >/dev/null 2>&1 || systemctl start docker || die "Docker startet nicht: systemctl status docker"
}

# Nur ein Dienst darf die Uhr stellen. Gemerkt wird, was lief, damit --entfernen es wieder einschaltet.
stop_time_services() {
  local name
  for name in "${TIME_SERVICES[@]}"; do
    systemctl is-active --quiet "$name" 2>/dev/null || continue
    step "Zeitdienst $name ausschalten, das übernimmt ntp-gui"
    systemctl disable --now "$name" >/dev/null 2>&1 || die "$name lässt sich nicht ausschalten."
    grep -qxF "$name" "$dir/zeitdienste-vorher" 2>/dev/null || say "$name" >>"$dir/zeitdienste-vorher"
  done
}

port_free() {   # port_free <-lnu|-lnt> <port>
  command -v ss >/dev/null || return 0
  [[ -z $(ss -H "$1" "sport = :$2" 2>/dev/null || true) ]]
}

compose() { docker compose --project-directory "$dir" -f "$dir/docker-compose.yml" "$@"; }

wait_ready() {
  local n
  for (( n = 0; n < 45; n++ )); do
    curl -fsS -m 3 -o /dev/null http://127.0.0.1:8080/healthz 2>/dev/null && return 0
    sleep 2
  done
  return 1
}

install() {
  local file="$dir/docker-compose.yml" fresh=0 template=docker-compose.all-in-one.yml ip
  check_host
  if [[ -e $file ]]; then
    (( ! gps )) || die "In $dir ist ntp-gui schon eingerichtet. GPS trägst du dort in der docker-compose.yml ein (devices, GPS_ENABLE)."
  else
    fresh=1
    (( ! gps )) || { find_gps; template=docker-compose.gps.yml; }
  fi
  install_docker
  if (( fresh )) && [[ $(docker ps -a --format '{{.Image}}') == *ntp-gui* ]]; then
    die "ntp-gui ist hier schon installiert, aber nicht in $dir. Nenn den Ordner mit --ordner."
  fi
  mkdir -p "$dir"
  stop_time_services
  if (( fresh )); then
    port_free -lnu 123 || die "Port 123 ist belegt. Welches Programm das ist, zeigt: ss -lunp 'sport = :123'"
    port_free -lnt 8080 || die "Port 8080 ist belegt. Welches Programm das ist, zeigt: ss -ltnp 'sport = :8080'"
    step "ntp-gui einrichten in $dir"
    fetch "$SOURCE/$template" "$file.neu"
    (( ! gps )) || sed -i "s#/dev/ttyACM0#$device#g" "$file.neu"
    mv "$file.neu" "$file"
  else
    step "ntp-gui aktualisieren in $dir"
  fi
  compose pull
  compose up -d --no-build
  step "Warten, bis ntp-gui antwortet"
  if ! wait_ready; then
    say "ntp-gui antwortet noch nicht auf Port 8080. Läuft es bei dir auf einem anderen Port, ist das in Ordnung. Sonst sieh nach:"
    say "  cd $dir && docker compose logs --tail 50"
    exit 1
  fi
  ip=$(hostname -I 2>/dev/null | awk '{ print $1 }')
  say ""
  say "ntp-gui läuft: http://${ip:-<IP dieses Geräts>}:8080"
  (( ! fresh )) || say "Setz dort gleich ein Passwort: Einstellungen → Dashboard & Zugang. Ohne kann jeder im Netz alles ändern."
  say "Gib diesem Gerät im Router eine feste IP-Adresse."
  say "Aktualisieren: dieses Skript noch einmal starten."
}

remove() {
  local name
  [[ -e $dir/docker-compose.yml ]] || die "In $dir ist ntp-gui nicht eingerichtet. Anderer Ordner: --ordner"
  compose down
  if [[ -f $dir/zeitdienste-vorher ]]; then
    while read -r name; do
      [[ " ${TIME_SERVICES[*]} " != *" $name "* ]] || systemctl enable --now "$name" >/dev/null 2>&1 || say "$name ließ sich nicht einschalten."
    done <"$dir/zeitdienste-vorher"
    rm -f "$dir/zeitdienste-vorher"
  fi
  say "ntp-gui ist gestoppt. Einstellungen und Verlauf sind noch da, ebenso der Ordner $dir und Docker."
  say "Wieder starten: dieses Skript noch einmal starten."
  say "Auch die Daten für immer löschen: cd $dir && docker compose down -v"
}

main() {
  parse "$@"
  [[ $(id -u) == 0 ]] || die "Das braucht Verwaltungsrechte: sudo bash install.sh"
  "$action"
}

main "$@"
