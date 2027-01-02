#!/usr/bin/env bash
# GPS-Gerät für ntp-gui: macht aus einem Raspberry Pi (Zero W, Zero 2 W, 3, 4, 5) mit GPS-Empfänger eine Zeitquelle im Netz.
#
#   sudo bash gps-geraet.sh                          # fragt nach der IP-Adresse deines ntp-gui-Servers
#   sudo bash gps-geraet.sh --server 192.168.1.10    # ohne Nachfrage
#   sudo bash gps-geraet.sh --hilfe                  # alle Möglichkeiten
#
# Installiert gpsd und chrony, sonst nichts. Der Pi antwortet nur deinem Server. Seine Position bleibt auf dem Pi.
# Rückgängig: --zurueck. Anleitung: docs/integrationen/gps-im-netz.md
set -euo pipefail
export LC_ALL=C

ROOT="${GPS_GERAET_ROOT:-}"       # nur für Tests: anderer Ordner statt /
CHRONY_CONF="$ROOT/etc/chrony/chrony.conf"
GPSD_CONF="$ROOT/etc/default/gpsd"
WLAN_CONF="$ROOT/etc/NetworkManager/conf.d/ntp-gui-wlan.conf"
MARK_A="# ntp-gui GPS Anfang"
MARK_Z="# ntp-gui GPS Ende"

servers=() ; device="" ; pps=0 ; pin=18 ; offset="" ; action=install ; wait_fix=180 ; reboot=0

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
die() { printf '\nFehler: %s\n' "$*" >&2; exit 1; }

help() {
  cat <<'H'
GPS-Gerät für ntp-gui

  sudo bash gps-geraet.sh [Optionen]

  --server IP       IP-Adresse deines ntp-gui-Servers, auch mehrfach. Nur er darf den Pi fragen.
  --pps             Empfänger steckt auf den GPIO-Pins und hat PPS
  --pin N           GPIO-Nummer des PPS-Signals (Standard 18)
  --empfaenger PFAD anderer Anschluss, zum Beispiel /dev/ttyUSB0
  --offset S        fester Ausgleich in Sekunden, zum Beispiel 0.080 (nur ohne PPS)

  --status          zeigt Empfang und Zustand
  --kalibrieren     misst gegen deinen Server, wie viel das GPS zu spät kommt, und gleicht es aus (nur ohne PPS)
  --zurueck         stellt die Einstellungen von vorher wieder her
  --hilfe           diese Hilfe
H
}

valid_ip() {
  local ip=$1 part
  if [[ $ip =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
    for part in ${ip//./ }; do (( 10#$part <= 255 )) || return 1; done
    return 0
  fi
  [[ $ip == *:*:* && $ip =~ ^[0-9a-fA-F:]{3,39}$ ]]
}

valid_offset() { [[ $1 =~ ^-?[01](\.[0-9]{1,9})?$|^-?\.[0-9]{1,9}$ ]] && awk -v o="$1" 'BEGIN { exit !(o >= -1 && o <= 1) }'; }

need() { [[ $# -ge 2 && -n $2 ]] || die "Nach $1 fehlt ein Wert."; }

parse() {
  while (( $# )); do
    case $1 in
      --server) need "$@"; valid_ip "$2" || die "„$2“ ist keine IP-Adresse."; servers+=("$2"); shift ;;
      --pps) pps=1 ;;
      --pin) need "$@"; [[ $2 =~ ^[0-9]{1,2}$ ]] && (( 10#$2 >= 2 && 10#$2 <= 27 )) || die "--pin braucht eine Zahl von 2 bis 27."
             pin=$((10#$2)); shift ;;
      --empfaenger) need "$@"; [[ $2 =~ ^/dev/[A-Za-z0-9/_.:+-]+$ ]] || die "„$2“ ist kein Gerät unter /dev."; device=$2; shift ;;
      --offset) need "$@"; valid_offset "$2" || die "--offset braucht Sekunden zwischen -1 und 1, zum Beispiel 0.080."; offset=$2; shift ;;
      --status) action=status ;;
      --kalibrieren) action=calibrate ;;
      --zurueck) action=undo ;;
      --hilfe|-h|--help) help; exit 0 ;;
      *) die "„$1“ kenne ich nicht. Hilfe: --hilfe" ;;
    esac
    shift
  done
}

model() { tr -d '\0' 2>/dev/null <"$ROOT/proc/device-tree/model" || true; }

boot_file() {
  local dir
  for dir in "$ROOT/boot/firmware" "$ROOT/boot"; do [[ -f $dir/$1 ]] && { printf '%s' "$dir/$1"; return 0; }; done
  return 1
}

keep() { [[ ! -e $1 || -e $1.vorher ]] || cp -p "$1" "$1.vorher"; }

ours() { [[ -f $CHRONY_CONF ]] && grep -q "ntp-gui GPS-Gerät" "$CHRONY_CONF"; }

ask_server() {
  local answer
  (( ${#servers[@]} )) && return
  # Zweiter Lauf: der Server von beim letzten Mal
  if ours; then
    while read -r answer; do valid_ip "$answer" && servers+=("$answer"); done < <(awk '$1 == "allow" { print $2 }' "$CHRONY_CONF")
    (( ${#servers[@]} )) && { say "Server wie bisher: ${servers[*]}"; return; }
  fi
  { : </dev/tty; } 2>/dev/null || die "Sag mir, wo ntp-gui läuft: --server <IP-Adresse>"
  while :; do
    read -rp "IP-Adresse deines ntp-gui-Servers: " answer </dev/tty || die "Abgebrochen."
    valid_ip "$answer" && { servers=("$answer"); return; }
    say "Das ist keine IP-Adresse. Beispiel: 192.168.1.10"
  done
}

check_host() {
  local own ip
  command -v apt-get >/dev/null || die "Das Skript braucht Raspberry Pi OS, Debian oder Ubuntu."
  if command -v docker >/dev/null && [[ $(docker ps --format '{{.Image}}' 2>/dev/null || true) == *ntp-gui* ]]; then
    die "Auf diesem Gerät läuft schon ntp-gui. Es kann das GPS selbst nutzen, dann brauchst du dieses Skript nicht."
  fi
  own=$(hostname -I 2>/dev/null || true)
  for ip in "${servers[@]}"; do
    [[ " $own " != *" $ip "* ]] || die "$ip ist dieses Gerät selbst. Gemeint ist die Adresse deines ntp-gui-Servers."
  done
}

find_usb() {
  local found=() link path
  if [[ -n $device ]]; then
    [[ -e $ROOT$device ]] || die "$device gibt es nicht. Steckt der Empfänger?"
    return
  fi
  for path in "$ROOT"/dev/ttyACM* "$ROOT"/dev/ttyUSB*; do [[ -e $path ]] && found+=("$path"); done
  (( ${#found[@]} )) || die "Kein USB-Empfänger gefunden. Steck ihn an (am Pi Zero in die Buchse „USB“, mit OTG-Adapter) und starte das
Skript noch einmal. Sitzt er auf den GPIO-Pins, nimm --pps."
  (( ${#found[@]} == 1 )) || die "Mehrere Geräte gefunden: ${found[*]#"$ROOT"}. Wähl eins mit --empfaenger."
  device=${found[0]#"$ROOT"}
  # Der Name unter by-id bleibt gleich, auch wenn der Empfänger einmal ttyACM1 heißt
  for link in "$ROOT"/dev/serial/by-id/*; do
    [[ -e $link && $(readlink -f "$link") == "$(readlink -f "${found[0]}")" ]] && { device=${link#"$ROOT"}; break; }
  done
  [[ $device =~ ^/dev/[A-Za-z0-9/_.:+-]+$ ]] || device=${found[0]#"$ROOT"}
  say "Empfänger: ${found[0]#"$ROOT"}"
}

prepare_pps() {
  local config cmdline name
  device=${device:-/dev/serial0}
  if [[ -e $ROOT/dev/pps0 && -e $ROOT$device ]]; then return; fi
  name=$(model)
  [[ $name == *"Raspberry Pi"* ]] || die "Es gibt kein /dev/pps0. Einrichten kann ich das nur auf einem Raspberry Pi."
  config=$(boot_file config.txt) || die "config.txt nicht gefunden."
  if grep -qF "$MARK_A" "$config"; then
    grep -qxF "dtoverlay=pps-gpio,gpiopin=$pin" "$config" && die "PPS ist eingetragen, aber /dev/pps0 oder $device fehlt. Schon neu gestartet?
Wenn ja, sieh in der Anleitung des Empfängers nach dem PPS-Pin und nimm --pin."
    sed -i "/^$MARK_A\$/,/^$MARK_Z\$/d" "$config"
  fi
  step "PPS und serielle Schnittstelle einschalten"
  keep "$config"
  {
    printf '\n%s\n[all]\nenable_uart=1\ndtoverlay=pps-gpio,gpiopin=%s\n' "$MARK_A" "$pin"
    # Der genaue UART gehört auf die Pins, Bluetooth ist dann aus. Beim Pi 5 sind beide getrennt.
    [[ $name == *"Pi 5"* ]] || printf 'dtoverlay=disable-bt\n'
    printf '%s\n' "$MARK_Z"
  } >>"$config"
  if cmdline=$(boot_file cmdline.txt) && grep -qE 'console=(serial0|ttyAMA0|ttyS0)' "$cmdline"; then
    keep "$cmdline"
    sed -i -E 's/console=(serial0|ttyAMA0|ttyS0)(,[0-9a-z]+)? ?//g' "$cmdline"
  fi
  systemctl disable hciuart >/dev/null 2>&1 || true
  reboot=1
}

write_gpsd() {
  local devices=$device
  (( pps )) && devices="$device /dev/pps0"
  keep "$GPSD_CONF"
  # Ohne -G hört gpsd nur auf dem Pi selbst: Die Position geht nicht ins Netz.
  printf 'DEVICES="%s"\nGPSD_OPTIONS="-n"\nUSBAUTO="false"\nSTART_DAEMON="true"\n' "$devices" >"$GPSD_CONF"
}

old_offset() {
  ours || return 0
  awk '$1 == "refclock" && $2 == "SHM" { for (i = 3; i < NF; i++) if ($i == "offset") print $(i + 1) }' "$CHRONY_CONF" | head -n 1
}

write_chrony() {
  local shm ip
  [[ -n $offset ]] || offset=$(old_offset)
  shm="refclock SHM 0 refid GPS precision 1e-1 offset ${offset:-0.0} delay 0.2 poll 3"
  keep "$CHRONY_CONF"
  {
    say "# ntp-gui GPS-Gerät, geschrieben von gps-geraet.sh"
    say "# Zeit nur vom GPS. Trag hier nie den Server ein, der dieses Gerät als Quelle nutzt."
    if (( pps )); then
      say "$shm noselect"
      say "refclock PPS /dev/pps0 lock GPS refid PPS poll 3"
    else
      say "$shm"
    fi
    for ip in "${servers[@]}"; do say "allow $ip"; done
    say "driftfile /var/lib/chrony/chrony.drift"
    say "makestep 1 3"
    say "rtcsync"
  } >"$CHRONY_CONF.neu"
  mv "$CHRONY_CONF.neu" "$CHRONY_CONF"
  chmod 644 "$CHRONY_CONF"
}

wlan_awake() {
  local path name
  for path in "$ROOT"/sys/class/net/*/wireless; do
    [[ -e $path ]] || continue
    name=$(basename "$(dirname "$path")")
    step "WLAN-Stromsparen ausschalten ($name), sonst schwankt die Zeit"
    command -v iw >/dev/null && { iw dev "$name" set power_save off 2>/dev/null || true; }
    if [[ -d $ROOT/etc/NetworkManager ]]; then
      mkdir -p "$(dirname "$WLAN_CONF")"
      printf '[connection]\nwifi.powersave = 2\n' >"$WLAN_CONF"
    fi
  done
}

restart() {
  systemctl enable gpsd chrony >/dev/null 2>&1 || true
  systemctl restart gpsd.socket gpsd chrony
}

# Fragt gpsd nur nach Empfang und Satellitenzahl. Die Position wird nicht ausgegeben.
gps_state() {
  local line mode=0 used="" end=$((SECONDS + 5))
  { exec 3<>/dev/tcp/127.0.0.1/2947; } 2>/dev/null || { printf 'aus'; return; }
  printf '?WATCH={"enable":true,"json":true};\n' >&3
  while (( SECONDS < end )) && IFS= read -r -t 3 line <&3; do
    [[ $line =~ \"class\":\"TPV\".*\"mode\":([0-3]) ]] && mode=${BASH_REMATCH[1]}
    [[ $line =~ \"class\":\"SKY\".*\"uSat\":([0-9]+) ]] && used=${BASH_REMATCH[1]}
    (( mode >= 2 )) && [[ -n $used ]] && break
  done
  exec 3>&-
  printf '%s %s' "$mode" "$used"
}

clock_source() { chronyc -n tracking 2>/dev/null | sed -n 's/^Reference ID.*(\(.*\))$/\1/p'; }
follows_gps() { [[ $(clock_source) == GPS || $(clock_source) == PPS ]]; }

status() {
  local state mode used ok=0
  state=$(gps_state); mode=${state%% *}; used=${state#* }
  case $mode in
    2|3) say "GPS:  Empfang${used:+, $used Satelliten genutzt}" ;;
    aus) say "GPS:  gpsd läuft nicht. Sieh nach mit: systemctl status gpsd" ; ok=1 ;;
    *)   say "GPS:  noch kein Empfang. Antenne ans Fenster, das erste Mal dauert es bis zu 15 Minuten." ; ok=1 ;;
  esac
  if follows_gps; then say "Zeit: kommt vom GPS ($(clock_source))"
  else say "Zeit: noch nicht vom GPS"; ok=1; fi
  return $ok
}

next_steps() {
  local own
  own=$(hostname -I 2>/dev/null | awk '{ print $1 }')
  say ""
  say "Jetzt in ntp-gui: GPS → GPS im Netz → „Raspberry Pi mit chrony“ → Adresse ${own:-dieses Geräts} eintragen und prüfen."
  say "Gib diesem Gerät im Router eine feste IP-Adresse."
  (( pps )) || say "Nach etwa einer Stunde mit Empfang: sudo bash gps-geraet.sh --kalibrieren"
}

install() {
  local end
  ask_server
  check_host
  if (( pps )); then
    [[ -z $offset ]] || die "--offset gibt es nur ohne PPS."
    prepare_pps
    if (( reboot )); then
      say ""
      say "Fertig mit Teil 1. Starte den Pi neu und ruf denselben Befehl noch einmal auf:"
      say "  sudo reboot"
      say "  sudo bash gps-geraet.sh --pps --pin $pin$(printf -- ' --server %s' "${servers[@]}")"
      return
    fi
  else
    find_usb
  fi
  step "gpsd und chrony installieren"
  apt-get update -q
  # Vorhandene Einstellungen behalten: Sonst hält apt mit einer Rückfrage an.
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q -o Dpkg::Options::=--force-confold gpsd chrony
  step "Einstellungen schreiben"
  write_gpsd
  write_chrony
  wlan_awake
  restart
  step "Auf Empfang warten (höchstens $((wait_fix / 60)) Minuten, Abbrechen mit Strg+C schadet nicht)"
  end=$((SECONDS + wait_fix))
  while (( SECONDS < end )) && ! follows_gps; do sleep 5; done
  status || say "Das kommt meist von selbst. Später nachsehen: sudo bash gps-geraet.sh --status"
  next_steps
}

calibrate() {
  local server values=() value middle old new n
  ours || die "Richte das Gerät zuerst ein."
  ! grep -q '^refclock PPS' "$CHRONY_CONF" || die "Mit PPS gibt es nichts zu kalibrieren."
  follows_gps || die "Die Zeit kommt noch nicht vom GPS. Warte auf Empfang und versuch es später noch einmal."
  (( ${#servers[@]} )) || ask_server
  server=${servers[0]}
  step "Gegen $server messen (etwa eine Minute)"
  for n in 1 2 3 4 5; do
    value=$(chronyd -Q -t 12 "server $server iburst maxsamples 4" 2>&1 | sed -n 's/.*System clock wrong by \(-\{0,1\}[0-9.]*\) seconds.*/\1/p' || true)
    [[ -n $value ]] && { values+=("$value"); say "  Messung $n: $value s"; }
  done
  (( ${#values[@]} >= 3 )) || die "$server antwortet nicht oder hat selbst noch keine Zeit."
  middle=$(printf '%s\n' "${values[@]}" | sort -g | awk '{ v[NR] = $1 } END { print v[int((NR + 1) / 2)] }')
  awk -v m="$middle" 'BEGIN { exit !(m > -0.5 && m < 0.5) }' \
    || die "$middle s Abstand ist zu viel für einen GPS-Empfänger. Prüf, ob die Uhr des Servers stimmt. Geändert ist nichts."
  old=$(old_offset)
  new=$(awk -v o="${old:-0}" -v m="$middle" 'BEGIN { printf "%.4f", o + m }')
  valid_offset "$new" || die "Der Ausgleich wäre $new s, das kann nicht stimmen. Geändert ist nichts."
  sed -i -E "/^refclock SHM 0 /s/ offset [^ ]+/ offset $new/" "$CHRONY_CONF"
  systemctl restart chrony
  say "Ausgleich: $new s (vorher ${old:-0} s). Der Server war dabei der Maßstab, also muss seine Uhr stimmen."
}

undo() {
  local file config
  config=$(boot_file config.txt) || config=""
  [[ -z $config ]] || grep -qF "$MARK_A" "$config" || config=""
  ours || [[ -n $config ]] || die "Hier ist nichts eingerichtet."
  for file in "$CHRONY_CONF" "$GPSD_CONF"; do [[ ! -e $file.vorher ]] || mv "$file.vorher" "$file"; done
  rm -f "$WLAN_CONF"
  if [[ -n $config ]]; then
    sed -i "/^$MARK_A\$/,/^$MARK_Z\$/d" "$config"
    say "PPS und serielle Schnittstelle sind nach dem nächsten Neustart wieder wie vorher."
    if file=$(boot_file cmdline.txt) && [[ -e $file.vorher ]]; then mv "$file.vorher" "$file"; fi
    systemctl enable hciuart >/dev/null 2>&1 || true
  fi
  systemctl restart gpsd.socket gpsd chrony 2>/dev/null || true
  say "Die Einstellungen von vorher gelten wieder. gpsd und chrony bleiben installiert."
  say "Nimm das Gerät auch in ntp-gui heraus: GPS → GPS im Netz → Entfernen."
}

main() {
  parse "$@"
  [[ $action == status ]] && { status; return; }
  [[ $(id -u) == 0 ]] || die "Das braucht Verwaltungsrechte: sudo bash gps-geraet.sh"
  "$action"
}

main "$@"
