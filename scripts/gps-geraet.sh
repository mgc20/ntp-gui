#!/usr/bin/env bash
# GPS-Gerät für ntp-gui: macht aus einem Raspberry Pi (Zero W, Zero 2 W, 3, 4, 5) mit GPS-Empfänger eine Zeitquelle im Netz.
#
#   sudo bash gps-geraet.sh                          # fragt alles ab
#   sudo bash gps-geraet.sh --server 192.168.1.10    # USB-Empfänger, ohne Nachfrage
#   sudo bash gps-geraet.sh --hilfe                  # alle Möglichkeiten
#
# Installiert gpsd und chrony und legt sich selbst als Befehl „ntp-gui-gps“ ab. Der Pi antwortet nur deinem Server. Seine
# Position bleibt auf dem Pi. Rückgängig: sudo ntp-gui-gps --zurueck. Anleitung: docs/integrationen/gps-im-netz.md
set -euo pipefail
export LC_ALL=C

ROOT="${GPS_GERAET_ROOT:-}"       # nur für Tests: anderer Ordner statt /
CHRONY_CONF="$ROOT/etc/chrony/chrony.conf"
GPSD_CONF="$ROOT/etc/default/gpsd"
WLAN_CONF="$ROOT/etc/NetworkManager/conf.d/ntp-gui-wlan.conf"
UDEV_RULE="$ROOT/etc/udev/rules.d/99-ntp-gui-gps.rules"
UNITS="$ROOT/etc/systemd/system"
COMMAND="$ROOT/usr/local/sbin/ntp-gui-gps"
TIMER=ntp-gui-gps-kalibrieren
MARK_A="# ntp-gui GPS Anfang"
MARK_Z="# ntp-gui GPS Ende"

servers=() ; nets=() ; kind="" ; device="" ; pps="" ; pin="" ; offset="" ; action=install ; quiet=0 ; wait_fix=180 ; reboot=0 ; keep_nets=0 ; answer=""

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
die() { printf '\nFehler: %s\n' "$*" >&2; exit 1; }

help() {
  cat <<'H'
GPS-Gerät für ntp-gui

  sudo bash gps-geraet.sh [Optionen]

Ohne Optionen fragt das Skript alles ab.

  --server IP       IP-Adresse deines ntp-gui-Servers, auch mehrfach. Nur er darf den Pi fragen.
  --netz IP/LÄNGE   auch diese Geräte dürfen fragen, zum Beispiel 192.168.1.0/24

Empfänger:
  --usb             USB-Empfänger (Standard)
  --gpio            Empfänger auf den GPIO-Pins, mit PPS
  --pps             PPS-Leitung an einem GPIO-Pin, auch zusammen mit --usb
  --ohne-pps        Empfänger auf den GPIO-Pins ohne PPS
  --pin N           GPIO-Nummer des PPS-Signals (Standard 18)
  --empfaenger PFAD anderer Anschluss, zum Beispiel /dev/ttyUSB0
  --offset S        fester Ausgleich in Sekunden, zum Beispiel 0.080 (nur ohne PPS)

Nach dem Einrichten, mit sudo ntp-gui-gps:
  --status          zeigt Empfang und Zustand
  --kalibrieren     misst gegen deinen Server, wie viel das GPS zu spät kommt, und gleicht es aus. Ohne PPS passiert das nach
                    einer Stunde von selbst.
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

valid_net() {
  local ip=${1%/*} len=${1##*/}
  [[ $1 == */* && $len =~ ^[0-9]{1,3}$ ]] && valid_ip "$ip" || return 1
  if [[ $ip == *:* ]]; then (( 10#$len >= 1 && 10#$len <= 128 )); else (( 10#$len >= 1 && 10#$len <= 32 )); fi
}

valid_offset() { [[ $1 =~ ^-?[01](\.[0-9]{1,9})?$|^-?\.[0-9]{1,9}$ ]] && awk -v o="$1" 'BEGIN { exit !(o >= -1 && o <= 1) }'; }

need() { [[ $# -ge 2 && -n $2 ]] || die "Nach $1 fehlt ein Wert."; }

parse() {
  while (( $# )); do
    case $1 in
      --server) need "$@"; valid_ip "$2" || die "„$2“ ist keine IP-Adresse."; servers+=("$2"); shift ;;
      --netz) need "$@"; valid_net "$2" || die "„$2“ ist kein Netz wie 192.168.1.0/24."; nets+=("$2"); shift ;;
      --usb) kind=usb ;;
      --gpio) kind=gpio ;;
      --pps) pps=1 ;;
      --ohne-pps) pps=0 ;;
      --automatisch) quiet=1 ;;   # Aufruf durch den Timer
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

has_terminal() { { : </dev/tty; } 2>/dev/null; }

ask() {   # ask <Frage> <Vorgabe>: Antwort in $answer
  read -rp "$1" answer </dev/tty || die "Abgebrochen."
  answer=${answer:-$2}
}

# Zweiter Lauf: Was du nicht neu angibst, bleibt.
load_previous() {
  local word first second
  ours || return 0
  if (( ! ${#servers[@]} )); then
    while read -r word; do
      if valid_ip "$word"; then servers+=("$word"); elif valid_net "$word" && (( ! keep_nets )); then nets+=("$word"); fi
    done < <(awk '$1 == "allow" { print $2 }' "$CHRONY_CONF")
    (( ! ${#servers[@]} )) || say "Server wie bisher: ${servers[*]}"
  fi
  [[ -z $kind$device$pps ]] || return 0
  if grep -q '^refclock PPS' "$CHRONY_CONF"; then pps=1; else pps=0; fi
  read -r first second < <(sed -n 's/^DEVICES="\(.*\)"$/\1/p' "$GPSD_CONF" 2>/dev/null) || true
  : "$second"
  if [[ $first == /dev/serial0 ]]; then kind=gpio; else kind=usb; fi
  if [[ $first =~ ^/dev/[A-Za-z0-9/_.:+-]+$ && -e $ROOT$first ]]; then device=$first; fi
}

ask_server() {
  (( ! ${#servers[@]} )) || return 0
  has_terminal || die "Sag mir, wo ntp-gui läuft: --server <IP-Adresse>"
  while :; do
    ask "IP-Adresse deines ntp-gui-Servers: " ""
    valid_ip "$answer" && { servers=("$answer"); return; }
    say "Das ist keine IP-Adresse. Beispiel: 192.168.1.10"
  done
}

ask_kind() {
  local usb=() path
  if [[ -n $kind$device$pps ]]; then
    [[ -n $kind ]] || { if [[ -n $device && $device != /dev/serial0 ]]; then kind=usb; else kind=gpio; fi; }
    [[ -n $pps ]] || { if [[ $kind == gpio ]]; then pps=1; else pps=0; fi; }
    return 0
  fi
  kind=usb ; pps=0
  has_terminal || return 0
  for path in "$ROOT"/dev/ttyACM* "$ROOT"/dev/ttyUSB*; do [[ ! -e $path ]] || usb+=("${path#"$ROOT"}"); done
  say ""
  say "Wie ist der GPS-Empfänger angeschlossen?"
  say "  1  per USB$( (( ${#usb[@]} )) && printf ' (gefunden: %s)' "${usb[*]}")"
  say "  2  auf den GPIO-Pins, mit PPS"
  say "  3  auf den GPIO-Pins, ohne PPS"
  say "  4  per USB, dazu eine PPS-Leitung an einem GPIO-Pin"
  while :; do
    ask "Nummer [1]: " 1
    case $answer in
      1) ;;
      2) kind=gpio ; pps=1 ;;
      3) kind=gpio ;;
      4) pps=1 ;;
      *) say "Gib 1, 2, 3 oder 4 ein."; continue ;;
    esac
    break
  done
  (( pps )) || return 0
  while [[ -z $pin ]]; do
    ask "An welcher GPIO-Nummer liegt PPS? [18]: " 18
    if [[ $answer =~ ^[0-9]{1,2}$ ]] && (( 10#$answer >= 2 && 10#$answer <= 27 )); then pin=$((10#$answer)); else say "Eine Zahl von 2 bis 27."; fi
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
  local found=() link path n
  if [[ -n $device ]]; then
    [[ -e $ROOT$device ]] || die "$device gibt es nicht. Steckt der Empfänger?"
    return
  fi
  for path in "$ROOT"/dev/ttyACM* "$ROOT"/dev/ttyUSB*; do [[ -e $path ]] && found+=("$path"); done
  (( ${#found[@]} )) || die "Kein USB-Empfänger gefunden. Steck ihn an (am Pi Zero in die Buchse „USB“, mit OTG-Adapter) und starte das
Skript noch einmal. Sitzt er auf den GPIO-Pins, nimm --gpio."
  if (( ${#found[@]} > 1 )); then
    has_terminal || die "Mehrere Geräte gefunden: ${found[*]#"$ROOT"}. Wähl eins mit --empfaenger."
    say "Mehrere Geräte gefunden:"
    for n in "${!found[@]}"; do say "  $((n + 1))  ${found[n]#"$ROOT"}"; done
    while :; do
      ask "Welches ist der GPS-Empfänger? [1]: " 1
      [[ $answer =~ ^[1-9]$ ]] && (( answer <= ${#found[@]} )) && break
      say "Gib eine der Nummern ein."
    done
    found=("${found[answer - 1]}")
  fi
  device=${found[0]#"$ROOT"}
  # Der Name unter by-id bleibt gleich, auch wenn der Empfänger einmal ttyACM1 heißt
  for link in "$ROOT"/dev/serial/by-id/*; do
    [[ -e $link && $(readlink -f "$link") == "$(readlink -f "${found[0]}")" ]] && { device=${link#"$ROOT"}; break; }
  done
  [[ $device =~ ^/dev/[A-Za-z0-9/_.:+-]+$ ]] || device=${found[0]#"$ROOT"}
  say "Empfänger: ${found[0]#"$ROOT"}"
}

serial_console() {
  local file
  file=$(boot_file cmdline.txt) && grep -qE 'console=(serial0|ttyAMA0|ttyS0)' "$file"
}

# Schaltet ein, was an den GPIO-Pins fehlt. Das gilt erst nach einem Neustart.
prepare_pins() {
  local config cmdline name uart=0 block
  if [[ $kind == gpio ]]; then device=${device:-/dev/serial0}; uart=1; fi
  (( uart || pps )) || return 0
  name=$(model)
  config=$(boot_file config.txt) || config=""
  if [[ -z $config || $name != *"Raspberry Pi"* ]]; then
    if (( pps )) && [[ ! -e $ROOT/dev/pps0 ]]; then die "Es gibt kein /dev/pps0. Einrichten kann ich das nur auf einem Raspberry Pi."; fi
    [[ -e $ROOT$device ]] || die "$device gibt es nicht."
    return 0
  fi
  if ! grep -qF "$MARK_A" "$config" && [[ -e $ROOT$device ]] && { (( ! uart )) || ! serial_console; } \
     && { (( ! pps )) || [[ -z $pin && -e $ROOT/dev/pps0 ]]; }; then
    return 0   # schon von Hand eingerichtet
  fi
  [[ -n $pin ]] || pin=$(sed -n "/^$MARK_A\$/,/^$MARK_Z\$/s/^dtoverlay=pps-gpio,gpiopin=//p" "$config")
  pin=${pin:-18}
  block="$MARK_A"$'\n[all]'
  # Der genaue UART gehört auf die Pins, Bluetooth ist dann aus. Beim Pi 5 sind beide getrennt.
  if (( uart )); then
    block+=$'\nenable_uart=1'
    [[ $name == *"Pi 5"* ]] || block+=$'\ndtoverlay=disable-bt'
  fi
  if (( pps )); then block+=$'\n'"dtoverlay=pps-gpio,gpiopin=$pin"; fi
  block+=$'\n'"$MARK_Z"
  if [[ $(sed -n "/^$MARK_A\$/,/^$MARK_Z\$/p" "$config") == "$block" ]]; then
    if [[ -e $ROOT$device ]] && { (( ! pps )) || [[ -e $ROOT/dev/pps0 ]]; }; then return 0; fi
    reboot=1   # eingetragen, aber noch nicht neu gestartet
    return 0
  fi
  step "Anschluss an den GPIO-Pins einschalten"
  sed -i "/^$MARK_A\$/,/^$MARK_Z\$/d" "$config"
  printf '%s\n' "$block" >>"$config"
  if (( uart )); then
    if serial_console; then
      cmdline=$(boot_file cmdline.txt)
      keep "$cmdline"
      sed -i -E 's/console=(serial0|ttyAMA0|ttyS0)(,[0-9a-z]+)? ?//g' "$cmdline"
    fi
    systemctl disable hciuart >/dev/null 2>&1 || true
  fi
  reboot=1
}

write_gpsd() {
  local devices=$device
  (( pps )) && devices="$device /dev/pps0"
  keep "$GPSD_CONF"
  # Ohne -G hört gpsd nur auf dem Pi selbst: Die Position geht nicht ins Netz.
  mkdir -p "$(dirname "$GPSD_CONF")"
  printf 'DEVICES="%s"\nGPSD_OPTIONS="-n"\nUSBAUTO="false"\nSTART_DAEMON="true"\n' "$devices" >"$GPSD_CONF"
}

old_offset() {
  ours || return 0
  awk '$1 == "refclock" && $2 == "SHM" { for (i = 3; i < NF; i++) if ($i == "offset") print $(i + 1) }' "$CHRONY_CONF" | head -n 1
}

# Ein eigener Ausgleich, also nicht die 0.0 vom ersten Einrichten
old_offset_set() { old_offset | grep -vxE -- '-?0?\.?0*' || true; }

write_chrony() {
  local shm ip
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
    for ip in "${servers[@]}" ${nets[@]+"${nets[@]}"}; do say "allow $ip"; done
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

# Damit es ohne dich weiterläuft: Empfänger neu eingesteckt, PPS beim Start noch nicht da, Ausgleich nach einer Stunde.
write_helpers() {
  mkdir -p "$(dirname "$COMMAND")" "$(dirname "$UDEV_RULE")" "$UNITS/chrony.service.d"
  if [[ ! $0 -ef $COMMAND ]]; then cp "$0" "$COMMAND.neu" && chmod 755 "$COMMAND.neu" && mv "$COMMAND.neu" "$COMMAND"; fi
  if [[ $kind == usb ]]; then
    printf 'ACTION=="add", SUBSYSTEM=="tty", KERNEL=="ttyACM[0-9]*|ttyUSB[0-9]*", RUN+="/bin/systemctl --no-block restart gpsd.service"\n' >"$UDEV_RULE"
  else
    rm -f "$UDEV_RULE"
  fi
  udevadm control --reload >/dev/null 2>&1 || true
  {
    say "[Service]"
    if (( pps )); then
      say "ExecStartPre=/bin/sh -c 'n=0; while [ ! -e /dev/pps0 ] && [ \$\$n -lt 30 ]; do sleep 1; n=\$\$((n + 1)); done'"
    fi
    say "Restart=on-failure"
    say "RestartSec=10"
  } >"$UNITS/chrony.service.d/ntp-gui-gps.conf"
  if (( ! pps )) && [[ -z $offset ]]; then
    printf '[Unit]\nDescription=GPS gegen ntp-gui kalibrieren\n[Service]\nType=oneshot\nExecStart=/usr/local/sbin/ntp-gui-gps --kalibrieren --automatisch\n' >"$UNITS/$TIMER.service"
    printf '[Unit]\nDescription=GPS gegen ntp-gui kalibrieren, bis es einmal geklappt hat\n[Timer]\nOnActiveSec=1h\nOnUnitInactiveSec=15min\n[Install]\nWantedBy=timers.target\n' >"$UNITS/$TIMER.timer"
    systemctl daemon-reload
    systemctl enable --now "$TIMER.timer" >/dev/null 2>&1 || true
  else
    drop_timer
    systemctl daemon-reload
  fi
}

drop_timer() {
  systemctl disable --now "$TIMER.timer" >/dev/null 2>&1 || true
  rm -f "$UNITS/$TIMER.timer" "$UNITS/$TIMER.service"
}

firewall() {   # firewall <allow|delete> <Adresse> …
  local what=$1 ip
  shift
  command -v ufw >/dev/null && [[ $(ufw status 2>/dev/null || true) == *"Status: active"* ]] || return 0
  for ip in "$@"; do
    if [[ $what == allow ]]; then ufw allow proto udp from "$ip" to any port 123 >/dev/null
    else ufw delete allow proto udp from "$ip" to any port 123 >/dev/null 2>&1 || true; fi
  done
}

restart() {
  systemctl enable gpsd chrony >/dev/null 2>&1 || true
  systemctl restart gpsd.socket gpsd chrony
}

# Fragt gpsd nur nach Empfang und Satellitenzahl. Die Position wird nicht ausgegeben.
gps_state() {
  local line mode=stumm used="" end=$((SECONDS + 5))
  { exec 3<>/dev/tcp/127.0.0.1/2947; } 2>/dev/null || { printf 'aus'; return; }
  printf '?WATCH={"enable":true,"json":true};\n' >&3
  while (( SECONDS < end )) && IFS= read -r -t 3 line <&3; do
    [[ $line =~ \"class\":\"TPV\".*\"mode\":([0-3]) ]] && mode=${BASH_REMATCH[1]}
    [[ $line =~ \"class\":\"SKY\".*\"uSat\":([0-9]+) ]] && used=${BASH_REMATCH[1]}
    [[ $mode == [23] && -n $used ]] && break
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
    stumm) say "GPS:  Der Empfänger schickt nichts. Richtiger Anschluss? Bei GPIO: TX des Empfängers an RX des Pi (GPIO 15)." ; ok=1 ;;
    aus) say "GPS:  gpsd läuft nicht. Sieh nach mit: systemctl status gpsd" ; ok=1 ;;
    *)   say "GPS:  noch kein Empfang. Antenne ans Fenster, das erste Mal dauert es bis zu 15 Minuten." ; ok=1 ;;
  esac
  if grep -qs '^refclock PPS' "$CHRONY_CONF"; then
    if [[ $(chronyc -n sources 2>/dev/null | awk '$2 == "PPS" { print $5 }') =~ [1-7] ]]; then say "PPS:  Impulse kommen an"
    else say "PPS:  noch keine Impulse. Ohne Empfang sendet kaum ein Empfänger welche. Sonst Pin prüfen (--pin)."; ok=1; fi
  fi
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
  (( pps )) || [[ -n $(old_offset_set) ]] || say "Nach einer Stunde gleicht der Pi die Verzögerung des Empfängers von selbst aus."
  say "Nachsehen: sudo ntp-gui-gps --status"
}

install() {
  local end
  [[ -f $0 ]] || die "Lade das Skript zuerst als Datei herunter: curl -fsSLO …/gps-geraet.sh"
  keep_nets=${#nets[@]}
  load_previous
  ask_server
  check_host
  ask_kind
  [[ -z $offset ]] || (( ! pps )) || die "--offset gibt es nur ohne PPS."
  [[ $kind != usb ]] || find_usb
  step "gpsd und chrony installieren"
  apt-get update -q
  # Vorhandene Einstellungen behalten: Sonst hält apt mit einer Rückfrage an.
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q -o Dpkg::Options::=--force-confold gpsd chrony
  prepare_pins
  step "Einstellungen schreiben"
  [[ -n $offset ]] || offset=$(old_offset_set)
  write_gpsd
  write_chrony
  write_helpers
  wlan_awake
  firewall allow "${servers[@]}" ${nets[@]+"${nets[@]}"}
  if (( reboot )); then
    systemctl enable gpsd chrony >/dev/null 2>&1 || true
    next_steps
    say ""
    say "Alles ist eingetragen. Es fehlt nur noch ein Neustart: sudo reboot"
    if has_terminal; then
      ask "Jetzt neu starten? [J/n]: " j
      [[ $answer != [jJyY]* ]] || systemctl reboot
    fi
    return
  fi
  restart
  step "Auf Empfang warten (höchstens $((wait_fix / 60)) Minuten, Abbrechen mit Strg+C schadet nicht)"
  end=$((SECONDS + wait_fix))
  while (( SECONDS < end )) && ! follows_gps; do sleep 5; done
  status || say "Das kommt meist von selbst."
  next_steps
}

calibrate() {
  local server values=() value middle old new n
  ours || die "Richte das Gerät zuerst ein."
  ! grep -q '^refclock PPS' "$CHRONY_CONF" || die "Mit PPS gibt es nichts zu kalibrieren."
  if (( quiet )) && ! follows_gps; then say "Noch kein Empfang, nächster Versuch in 15 Minuten."; return; fi
  follows_gps || die "Die Zeit kommt noch nicht vom GPS. Warte auf Empfang und versuch es später noch einmal."
  load_previous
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
  drop_timer
  systemctl restart chrony
  say "Ausgleich: $new s (vorher ${old:-0} s). Der Server war dabei der Maßstab, also muss seine Uhr stimmen."
}

undo() {
  local file config allowed=()
  config=$(boot_file config.txt) || config=""
  [[ -z $config ]] || grep -qF "$MARK_A" "$config" || config=""
  ours || [[ -n $config ]] || die "Hier ist nichts eingerichtet."
  if ours; then
    mapfile -t allowed < <(awk '$1 == "allow" { print $2 }' "$CHRONY_CONF")
    firewall delete "${allowed[@]}"
  fi
  drop_timer
  rm -f "$UDEV_RULE" "$UNITS/chrony.service.d/ntp-gui-gps.conf" "$COMMAND"
  rmdir "$UNITS/chrony.service.d" 2>/dev/null || true
  systemctl daemon-reload
  udevadm control --reload >/dev/null 2>&1 || true
  for file in "$CHRONY_CONF" "$GPSD_CONF"; do [[ ! -e $file.vorher ]] || mv "$file.vorher" "$file"; done
  rm -f "$WLAN_CONF"
  if [[ -n $config ]]; then
    sed -i "/^$MARK_A\$/,/^$MARK_Z\$/d" "$config"
    say "Die GPIO-Pins sind nach dem nächsten Neustart wieder wie vorher."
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
