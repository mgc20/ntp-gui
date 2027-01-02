#!/usr/bin/env bash
# ntp-gui installieren: Docker (falls es fehlt), ntp-gui und ein freier Port 123.
#
#   sudo bash install.sh              # fragt nach, wenn ein USB-GPS steckt
#   sudo bash install.sh --gps        # mit USB-GPS, auch nachträglich
#   sudo bash install.sh --ohne-gps   # ohne GPS, auch nachträglich
#   sudo bash install.sh --vps        # Server im Internet: Zeit für alle, Dashboard nur über SSH oder HTTPS
#   sudo bash install.sh --hilfe      # alle Möglichkeiten
#
# Noch einmal starten aktualisiert ntp-gui. Deine docker-compose.yml und deine Daten bleiben dabei, wie sie sind. Das GPS steht in
# docker-compose.override.yml daneben.
# Läuft unter Debian, Ubuntu und Raspberry Pi OS (64 Bit). ntp-gui stellt die Uhr dieses Geräts.
set -euo pipefail
export LC_ALL=C

SOURCE="${NTPGUI_QUELLE:-https://raw.githubusercontent.com/mgc20/ntp-gui/main}"
MARK="# ntp-gui GPS, geschrieben von install.sh"
TIME_SERVICES=(systemd-timesyncd chrony chronyd ntp ntpsec openntpd)
GPS_SERVICES=(gpsd.socket gpsd)   # belegen den Empfänger

dir=/opt/ntp-gui ; gps="" ; device="" ; pps=0 ; place="" ; answer="" ; action=install

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
die() { printf '\nFehler: %s\n' "$*" >&2; exit 1; }

help() {
  cat <<'H'
ntp-gui installieren oder aktualisieren

  sudo bash install.sh [Optionen]

  --gps             nutzt einen GPS-Empfänger an diesem Gerät, auch wenn ntp-gui schon läuft
  --ohne-gps        richtet ohne GPS ein oder schaltet es wieder ab
  --empfaenger PFAD anderer Anschluss, zum Beispiel /dev/ttyUSB0 oder /dev/serial0
  --pps             der Empfänger liefert PPS über /dev/pps0
  --vps             Server im Internet: Zeit für alle, das Dashboard ist von außen nicht erreichbar und hat ein Passwort
  --heimnetz        Server im eigenen Netz, auch wenn er eine öffentliche IP-Adresse hat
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
      --ohne-gps) gps=0 ;;
      --vps) place=vps ;;
      --heimnetz) place=lan ;;
      --pps) pps=1; gps=1 ;;
      --empfaenger) need "$@"; [[ $2 =~ ^/dev/(tty[A-Z][A-Za-z0-9]*|serial0|serial/by-id/[A-Za-z0-9_.:+-]+)$ ]] || die "„$2“ ist kein Anschluss wie /dev/ttyACM0."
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

has_terminal() { { : </dev/tty; } 2>/dev/null; }

ask() {   # ask <Frage> <Vorgabe>: Antwort in $answer
  read -rp "$1" answer </dev/tty || die "Abgebrochen."
  answer=${answer:-$2}
}

receivers() {
  local path
  for path in /dev/ttyACM* /dev/ttyUSB*; do [[ ! -e $path ]] || printf '%s\n' "$path"; done
}

# Öffentliche IPv4-Adresse an diesem Rechner. IPv6 zählt nicht: Die hat auch ein Rechner hinter einem Router zu Hause.
public_ip() {
  local ip
  for ip in $(hostname -I 2>/dev/null); do
    [[ $ip =~ ^[0-9.]+$ ]] || continue
    [[ $ip =~ ^(0|10|127)\. || $ip =~ ^192\.168\. || $ip =~ ^169\.254\. || $ip =~ ^172\.(1[6-9]|2[0-9]|3[01])\. \
       || $ip =~ ^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\. ]] && continue
    printf '%s\n' "$ip"
    return
  done
}

# Die Vorlage fürs Heimnetz öffnet das Dashboard ohne Passwort. Im Internet darf das nie unbemerkt passieren.
ask_place() {
  local ip
  ip=$(public_ip)
  [[ -z $place ]] || return 0
  place=lan
  [[ -n $ip ]] || return 0
  has_terminal || die "Dieser Rechner hat die öffentliche Adresse $ip. Steht er im Internet, nimm --vps, sonst --heimnetz."
  say "Dieser Rechner hat die öffentliche Adresse $ip."
  ask "Steht er im Internet, zum Beispiel als VPS? [J/n]: " j
  [[ $answer != [jJyY]* ]] || place=vps
}

make_password() {
  [[ ! -s $dir/web_password.txt ]] || return 0
  ( umask 077 && head -c 18 /dev/urandom | base64 >"$dir/web_password.txt" )
}

# Steckt ein USB-Gerät mit einem Chip, wie ihn GPS-Empfänger haben? (u-blox, Prolific, Silicon Labs, CH340, FTDI)
usb_chip() {
  local file
  for file in /sys/bus/usb/devices/*/idVendor; do
    [[ -r $file ]] && [[ $(<"$file") =~ ^(1546|067b|10c4|1a86|0403)$ ]] && return 0
  done
  return 1
}

# Schlanken Kerneln, etwa in Ubuntu-Cloud-Images, fehlen die Treiber für USB-Empfänger.
load_driver() {
  local name
  for name in cdc_acm pl2303 cp210x ch341 ftdi_sio; do modprobe "$name" 2>/dev/null || true; done
  sleep 2
  [[ -z $(receivers) ]] || return 0
  if [[ $(uname -r) == *cloud* ]]; then
    die "Diesem Kernel fehlen die USB-Treiber. Nimm für die VM das Debian-Image „generic“ statt „genericcloud“."
  fi
  grep -qs '^ID=ubuntu' /etc/os-release || die "Der USB-Empfänger steckt, aber es gibt keinen Anschluss wie /dev/ttyACM0. Mehr sagt: dmesg | tail"
  step "USB-Treiber installieren"
  apt-get update -q
  apt-get install -y -q "linux-modules-extra-$(uname -r)" || apt-get install -y -q linux-image-generic
  for name in cdc_acm pl2303 cp210x ch341 ftdi_sio; do modprobe "$name" 2>/dev/null || true; done
  sleep 2
  [[ -n $(receivers) ]] || die "Die Treiber sind installiert. Starte das Gerät neu (sudo reboot) und dann dieses Skript noch einmal."
}

find_gps() {
  local found=() link n
  if [[ -z $device ]]; then
    if [[ -z $(receivers) ]] && usb_chip; then load_driver; fi
    mapfile -t found < <(receivers)
    (( ${#found[@]} )) || die "Kein USB-Empfänger gefunden. Steckt er? In einer VM musst du ihn erst durchreichen und die VM danach ganz
aus- und wieder einschalten. Sitzt er auf den GPIO-Pins eines Pi: --empfaenger /dev/serial0"
    if (( ${#found[@]} > 1 )); then
      has_terminal || die "Mehrere Geräte gefunden: ${found[*]}. Wähl eins mit --empfaenger."
      say "Mehrere Geräte gefunden:"
      for n in "${!found[@]}"; do say "  $((n + 1))  ${found[n]}"; done
      while :; do
        ask "Welches ist der GPS-Empfänger? [1]: " 1
        [[ $answer =~ ^[1-9]$ ]] && (( answer <= ${#found[@]} )) && break
        say "Gib eine der Nummern ein."
      done
      found=("${found[answer - 1]}")
    fi
    device=${found[0]}
    # Der Name unter by-id bleibt gleich, auch wenn der Empfänger einmal ttyACM1 heißt
    for link in /dev/serial/by-id/*; do
      [[ -e $link && $link =~ ^[A-Za-z0-9/_.:+-]+$ && $(readlink -f "$link") == "$device" ]] && { device=$link; break; }
    done
  fi
  [[ -e $device ]] || die "$device gibt es nicht. Steckt der Empfänger?"
  (( ! pps )) || [[ -e /dev/pps0 ]] || die "/dev/pps0 gibt es nicht. Wie du PPS einschaltest: docs/handbuch/gps.md"
  say "GPS-Empfänger: $device"
}

# Ohne Angabe: nur beim ersten Einrichten und nur, wenn ein Empfänger steckt
ask_gps() {
  local found
  found=$(receivers)
  if [[ -z $found ]] && ! usb_chip; then gps=0; return; fi
  if ! has_terminal; then
    gps=0
    say "Ein USB-Gerät steckt, das ein GPS-Empfänger sein kann. Nutzen: dieses Skript mit --gps starten."
    return
  fi
  ask "USB-Gerät gefunden${found:+ (${found//$'\n'/, })}. Ist das dein GPS-Empfänger? [J/n]: " j
  if [[ $answer == [jJyY]* ]]; then gps=1; else gps=0; fi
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

# Nur ein Dienst darf die Uhr stellen und den Empfänger lesen. Gemerkt wird, was lief, damit --entfernen es wieder einschaltet.
stop_services() {   # stop_services <Dienst> …
  local name
  for name in "$@"; do
    systemctl is-active --quiet "$name" 2>/dev/null || continue
    step "$name ausschalten, das übernimmt ntp-gui"
    systemctl disable --now "$name" >/dev/null 2>&1 || die "$name lässt sich nicht ausschalten."
    grep -qxF "$name" "$dir/zeitdienste-vorher" 2>/dev/null || say "$name" >>"$dir/zeitdienste-vorher"
  done
}

port_free() {   # port_free <-lnu|-lnt> <port>
  command -v ss >/dev/null || return 0
  [[ -z $(ss -H "$1" "sport = :$2" 2>/dev/null || true) ]]
}

# Im Ordner aufgerufen, nimmt Docker die docker-compose.override.yml von selbst dazu.
compose() { ( cd "$dir" && docker compose "$@" ); }

set_gps() {
  local file="$dir/docker-compose.override.yml" major
  if [[ -e $file ]] && ! grep -qF "$MARK" "$file"; then
    die "$file ist von dir. Trag das GPS dort selbst ein oder benenn die Datei um."
  fi
  if (( ! gps )); then rm -f "$file"; return; fi
  {
    say "$MARK"
    say "# Abschalten: install.sh --ohne-gps. Der Container startet auch, wenn der Empfänger einmal nicht steckt."
    say "services:"
    say "  ntp-gui:"
    say "    volumes:"
    say "      - /dev:/dev"
    say "    device_cgroup_rules:"
    for major in $(majors); do say "      - \"c $major:* rwm\""; done
    say "    environment:"
    say "      GPS_ENABLE: \"true\""
    say "      GPS_DEVICE: \"$device\""
    (( ! pps )) || say "      GPS_PPS_DEVICE: \"/dev/pps0\""
  } >"$file"
}

# Nur diese Gerätearten darf der Container öffnen: USB-Empfänger, dazu der gewählte Anschluss und PPS
majors() {
  {
    printf '166\n188\n'
    printf '%d\n' "0x$(stat -L -c %t "$device")"
    (( ! pps )) || printf '%d\n' "0x$(stat -L -c %t /dev/pps0)"
  } | sort -nu
}

wait_ready() {
  local n
  for (( n = 0; n < 45; n++ )); do
    curl -fsS -m 3 -o /dev/null http://127.0.0.1:8080/healthz 2>/dev/null && return 0
    sleep 2
  done
  return 1
}

install() {
  local file="$dir/docker-compose.yml" fresh=0 ip template=docker-compose.all-in-one.yml
  check_host
  if [[ ! -e $file ]]; then
    fresh=1
    ask_place
    if [[ $place == vps ]]; then
      [[ $gps != 1 ]] || die "--vps und --gps gehen nicht zusammen."
      template=docker-compose.vps.yml
      gps=""
    fi
    [[ -n $gps || $place == vps ]] || ask_gps
  elif [[ -n $place ]]; then
    die "In $dir ist ntp-gui schon eingerichtet. --vps und --heimnetz gelten nur beim ersten Mal. Für einen Wechsel nimm einen neuen Ordner (--ordner) und entfern vorher das alte ntp-gui mit --entfernen."
  fi
  [[ $gps != 1 ]] || find_gps
  install_docker
  if (( fresh )) && [[ $(docker ps -a --format '{{.Image}}') == *ntp-gui* ]]; then
    die "ntp-gui ist hier schon installiert, aber nicht in $dir. Nenn den Ordner mit --ordner."
  fi
  mkdir -p "$dir"
  stop_services "${TIME_SERVICES[@]}"
  [[ $gps != 1 ]] || stop_services "${GPS_SERVICES[@]}"
  if (( fresh )); then
    port_free -lnu 123 || die "Port 123 ist belegt. Welches Programm das ist, zeigt: ss -lunp 'sport = :123'"
    port_free -lnt 8080 || die "Port 8080 ist belegt. Welches Programm das ist, zeigt: ss -ltnp 'sport = :8080'"
    step "ntp-gui einrichten in $dir"
    fetch "$SOURCE/$template" "$file.neu"
    [[ $place != vps ]] || make_password
    mv "$file.neu" "$file"
  else
    step "ntp-gui aktualisieren in $dir"
  fi
  [[ -z $gps ]] || set_gps
  compose pull
  compose up -d --no-build
  step "Warten, bis ntp-gui antwortet"
  if ! wait_ready; then
    say "ntp-gui antwortet noch nicht auf Port 8080. Läuft es bei dir auf einem anderen Port, ist das in Ordnung. Sonst sieh nach:"
    say "  cd $dir && docker compose logs --tail 50"
    exit 1
  fi
  ip=$(hostname -I 2>/dev/null | awk '{ print $1 }')
  if local_only; then next_steps_vps "$ip"; return; fi
  say ""
  say "ntp-gui läuft: http://${ip:-<IP dieses Geräts>}:8080"
  ip=$(public_ip)
  if [[ -n $ip ]] && curl -fsS -m 3 -o /dev/null "http://$ip:8080/healthz" 2>/dev/null; then
    say "ACHTUNG: Das Dashboard antwortet auch unter der öffentlichen Adresse $ip. Sperr Port 8080 in der Firewall oder nimm --vps."
  fi
  (( ! fresh )) || say "Setz dort gleich ein Passwort: Einstellungen → Dashboard & Zugang. Ohne kann jeder im Netz alles ändern."
  if [[ $gps == 1 ]]; then
    say "GPS: Der erste Empfang kann 15 Minuten dauern. Ob es läuft, zeigt die Seite GPS. Ist es im Dashboard ausgeschaltet, gilt das."
  elif [[ -z $gps && ! -e $dir/docker-compose.override.yml && -n $(receivers) ]]; then
    say "Ein USB-Gerät steckt. Ist es ein GPS-Empfänger, starte das Skript mit --gps."
  fi
  say "Gib diesem Gerät im Router eine feste IP-Adresse."
  say "Aktualisieren: dieses Skript noch einmal starten."
}

local_only() { grep -qE '^ +WEB_BIND: "127\.0\.0\.1"' "$dir/docker-compose.yml"; }

next_steps_vps() {
  say ""
  say "ntp-gui läuft und gibt jedem im Internet die Zeit. Das Dashboard ist von außen nicht erreichbar."
  say "So öffnest du es, auf deinem eigenen Rechner:"
  say "  ssh -L 8080:127.0.0.1:8080 <Benutzer>@${1:-<Adresse>}"
  say "und dann im Browser http://127.0.0.1:8080"
  say "Benutzer: admin. Das Passwort zeigt: sudo cat $dir/web_password.txt"
  say "In der Firewall brauchst du von außen nur 123/udp und SSH, auch beim Anbieter. 8080 bleibt zu."
  say "HTTPS, Firewall und NTS: https://github.com/mgc20/ntp-gui/blob/main/docs/integrationen/vps.md"
}

remove() {
  local name
  [[ -e $dir/docker-compose.yml ]] || die "In $dir ist ntp-gui nicht eingerichtet. Anderer Ordner: --ordner"
  compose down
  if [[ -f $dir/zeitdienste-vorher ]]; then
    while read -r name; do
      [[ " ${TIME_SERVICES[*]} ${GPS_SERVICES[*]} " != *" $name "* ]] || systemctl enable --now "$name" >/dev/null 2>&1 || say "$name ließ sich nicht einschalten."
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
