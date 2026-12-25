#!/usr/bin/env bash
# Turn a Raspberry Pi 5 into the RoadBench handheld. Safe to run again after an update.
#
#   bash system/install.sh                         display and app
#   bash system/install.sh --with-ups --with-can   when those boards are fitted
#   bash system/install.sh --uninstall             put the Pi back
#
# Setting DESTDIR writes the files under that folder and runs no system commands (for tests).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

UPS=0; CAN=0; REMOVE=0
for a in "$@"; do
  case $a in
    --with-ups) UPS=1 ;;
    --with-can) CAN=1 ;;
    --uninstall) REMOVE=1 ;;
    *) echo "Unknown option: $a"; exit 2 ;;
  esac
done

D=${DESTDIR:-}
WHO=${ROADBENCH_USER:-$(id -un)}
APP=/opt/roadbench
DATA=/var/lib/roadbench
BOOT=/boot/firmware/config.txt
AUTOSTART=$(getent passwd "$WHO" | cut -d: -f6)/.config/labwc/autostart
START="# >>> roadbench"; END="# <<< roadbench"

if [ -n "$D" ]; then as_root() { "$@"; }; live() { :; }
else as_root() { sudo "$@"; }; live() { "$@"; }; fi

put() {  # put MODE PATH < content, owned by root
  local tmp; tmp=$(mktemp)
  cat > "$tmp"
  as_root mkdir -p "$D$(dirname "$2")"
  as_root install -m "$1" "$tmp" "$D$2"
  rm -f "$tmp"
}
without_block() {  # print a file without our part
  if [ -f "$1" ]; then sed "/^$START/,/^$END/d" "$1"; fi
}

if [ "$REMOVE" = 1 ]; then
  live sudo systemctl disable --now roadbench roadbench-power roadbench-can 2>/dev/null || true
  without_block "$D$BOOT" | put 644 "$BOOT"
  t=$(mktemp); without_block "$D$AUTOSTART" > "$t"; cat "$t" > "$D$AUTOSTART"; rm "$t"
  as_root rm -rf "$D$APP" "$D"/etc/systemd/system/roadbench{,-power,-can}.service \
    "$D/usr/lib/systemd/system-shutdown/roadbench" "$D/usr/local/sbin/roadbench-can" \
    "$D/usr/local/bin/roadbench-screen" "$D/etc/udev/rules.d/60-roadbench.rules" \
    "$D/etc/sudoers.d/roadbench"
  live sudo systemctl daemon-reload
  echo "Removed. Your cars, reports and recordings are still in $DATA."
  exit 0
fi

if [ -z "$D" ]; then
  [ "$WHO" != root ] || { echo "Run this as your normal user, not root."; exit 1; }
  model=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || true)
  case $model in *"Raspberry Pi 5"*) ;; *) echo "This is not a Raspberry Pi 5."; exit 1 ;; esac
  [ "$(uname -m)" = aarch64 ] || { echo "Use the 64-bit Raspberry Pi OS."; exit 1; }
  [ -f "$BOOT" ] || { echo "$BOOT is missing. Use Raspberry Pi OS with desktop."; exit 1; }
  command -v labwc >/dev/null || { echo "Use Raspberry Pi OS with desktop, not Lite."; exit 1; }
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' ||
    { echo "Python 3.11 or newer is needed. Update Raspberry Pi OS."; exit 1; }
  sudo apt-get update
  sudo apt-get install -y chromium git build-essential i2c-tools can-utils curl
  scripts/check_driver.sh
  sudo usermod -aG dialout,i2c "$WHO"
fi

echo "Installing the app"
as_root rm -rf "$D$APP.new"
as_root mkdir -p "$D$APP.new/lib" "$D$DATA"
as_root cp -r src "$D$APP.new/"
as_root find "$D$APP.new" -name __pycache__ -prune -exec rm -rf {} +
driver=third_party/build/libj2534_mongoose/libj2534_mongoose.so
if [ -f "$driver" ]; then as_root install -m 755 "$driver" "$D$APP.new/lib/"; fi
as_root rm -rf "$D$APP"
as_root mv "$D$APP.new" "$D$APP"
as_root cp -rn vehicles "$D$DATA/" 2>/dev/null || true  # keep cars that are already there
live sudo chown -R "$WHO:" "$DATA"
live sudo chmod 700 "$DATA"

put 644 /etc/systemd/system/roadbench.service <<EOF
[Unit]
Description=RoadBench vehicle diagnostics
After=network.target

[Service]
User=$WHO
RuntimeDirectory=roadbench-ui
RuntimeDirectoryMode=0700
Environment=PYTHONPATH=$APP/src PYTHONDONTWRITEBYTECODE=1 ROADBENCH_DEVICE=1
Environment=ROADBENCH_HOME=$DATA ROADBENCH_MONGOOSE_LIB=$APP/lib/libj2534_mongoose.so
ExecStart=/usr/bin/python3 -m roadbench ui --port 8080 --url-file /run/roadbench-ui/url
Restart=always
RestartSec=2
TimeoutStopSec=15

[Install]
WantedBy=multi-user.target
EOF

put 755 /usr/local/bin/roadbench-screen <<'EOF'
#!/bin/sh
# Show RoadBench full screen, and reopen it if the app restarts with a new key.
FILE=/run/roadbench-ui/url
while :; do
  while [ ! -s "$FILE" ]; do sleep 0.5; done
  URL=$(cat "$FILE")
  chromium --kiosk --ozone-platform=wayland --noerrdialogs --disable-infobars \
    --no-first-run --disable-session-crashed-bubble --disable-pinch \
    --overscroll-history-navigation=0 --password-store=basic \
    --user-data-dir="$HOME/.cache/roadbench-screen" "$URL" &
  PID=$!
  while kill -0 "$PID" 2>/dev/null && [ "$(cat "$FILE" 2>/dev/null)" = "$URL" ]; do sleep 2; done
  kill "$PID" 2>/dev/null
  wait "$PID" 2>/dev/null
  sleep 1
done
EOF

t=$(mktemp)
{ without_block "$D$AUTOSTART"; echo "$START"; echo "/usr/local/bin/roadbench-screen &"; echo "$END"; } > "$t"
mkdir -p "$(dirname "$D$AUTOSTART")"
cat "$t" > "$D$AUTOSTART"; rm "$t"

# Keep ModemManager away from the Mongoose, and let the screen brightness be changed.
put 644 /etc/udev/rules.d/60-roadbench.rules <<'EOF'
SUBSYSTEM=="usb", ATTR{idVendor}=="18e1", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="tty", ATTRS{idVendor}=="18e1", ENV{ID_MM_DEVICE_IGNORE}="1"
EOF

{
  echo "$WHO ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff"
  if [ "$CAN" = 1 ]; then
    echo "$WHO ALL=(root) NOPASSWD: /usr/local/sbin/roadbench-can listen"
    echo "$WHO ALL=(root) NOPASSWD: /usr/local/sbin/roadbench-can talk"
  fi
} | put 440 /etc/sudoers.d/roadbench
if command -v visudo >/dev/null; then as_root visudo -cqf "$D/etc/sudoers.d/roadbench"; fi

if [ "$UPS" = 1 ]; then
  put 644 /etc/systemd/system/roadbench-power.service <<EOF
[Unit]
Description=RoadBench battery monitor

[Service]
RuntimeDirectory=roadbench
RuntimeDirectoryMode=0755
Environment=PYTHONPATH=$APP/src PYTHONDONTWRITEBYTECODE=1
ExecStart=/usr/bin/python3 -m roadbench.power
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
  # systemd runs this at the very end of a shutdown, when the disks are already safe.
  put 755 /usr/lib/systemd/system-shutdown/roadbench <<EOF
#!/bin/sh
[ "\$1" = poweroff ] || exit 0
PYTHONPATH=$APP/src PYTHONDONTWRITEBYTECODE=1 timeout 5 /usr/bin/python3 -m roadbench.power cut
exit 0
EOF
fi

if [ "$CAN" = 1 ]; then
  put 755 /usr/local/sbin/roadbench-can <<'EOF'
#!/bin/sh
# Set CAN board channel 0 to listen without taking part, or to talk. Always 500 kbit/s.
case "$1" in
  listen) MODE=on ;;
  talk) MODE=off ;;
  *) echo "use: roadbench-can listen|talk" >&2; exit 2 ;;
esac
for path in /sys/class/net/can*; do
  case "$(readlink -f "$path/device")" in
    */spi0.0|*/spi0.0/*)
      name=${path##*/}
      ip link set "$name" down &&
        ip link set "$name" type can bitrate 500000 fd off listen-only $MODE berr-reporting on &&
        exec ip link set "$name" up
      exit 1 ;;
  esac
done
echo "CAN board not found" >&2
exit 1
EOF
  put 644 /etc/systemd/system/roadbench-can.service <<'EOF'
[Unit]
Description=RoadBench CAN board, listening only

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/roadbench-can listen

[Install]
WantedBy=multi-user.target
EOF
fi

if [ ! -f "$D$BOOT.before-roadbench" ] && [ -f "$D$BOOT" ]; then
  as_root cp "$D$BOOT" "$D$BOOT.before-roadbench"
fi
rest=$(without_block "$D$BOOT")
add() { grep -qxF "$1" <<< "$rest" || echo "$1"; }  # skip lines the Pi already has
{
  printf '%s\n' "$rest"
  echo "$START"
  echo "[all]"
  add "dtoverlay=vc4-kms-v3d"
  echo "dtoverlay=vc4-kms-dsi-waveshare-panel-v2,7_0_inch_c"
  if [ "$UPS" = 1 ]; then
    add "dtparam=i2c_arm=on"
    echo "# The UPS HAT (E) can really supply this"
    echo "usb_max_current_enable=1"
  fi
  if [ "$CAN" = 1 ]; then
    add "dtparam=spi=on"
    echo "dtoverlay=spi1-3cs"
    echo "dtoverlay=mcp251xfd,spi0-0,interrupt=25"
    echo "dtoverlay=mcp251xfd,spi1-0,interrupt=24"
  fi
  echo "$END"
} | put 644 "$BOOT"

live sudo raspi-config nonint do_boot_behaviour B4  # desktop, signed in
live sudo raspi-config nonint do_blanking 1         # screen stays on
live sudo systemctl daemon-reload
live sudo udevadm control --reload
units=(roadbench)
if [ "$UPS" = 1 ]; then units+=(roadbench-power); fi
if [ "$CAN" = 1 ]; then units+=(roadbench-can); fi
live sudo systemctl enable "${units[@]}"

echo "Done. Restart with: sudo reboot"
echo "The screen should open RoadBench by itself. To undo: bash system/install.sh --uninstall"
