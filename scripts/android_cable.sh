#!/usr/bin/env bash
# Use the OBD cable (OBDLink SX or MongoosePro GM II) from Termux without root. Needs the Termux:API app and its package.
#   bash scripts/android_cable.sh          touch screens
#   bash scripts/android_cable.sh auto     identify and read any car
#   bash scripts/android_cable.sh prove    the 100-reading test
#   Put --wait first to wait until a cable is plugged in.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
command -v termux-usb >/dev/null || { echo "Run: pkg install termux-api"; exit 1; }
usb_devices() { timeout 15 termux-usb -l | grep -o '/dev/bus/usb/[0-9]*/[0-9]*' || true; }
WAIT=
if [ "${1:-}" = --wait ]; then WAIT=1; shift; fi
DEVICES=$(usb_devices)
if [ -n "$WAIT" ] && [ -z "$DEVICES" ]; then
  echo "Waiting for the OBD cable. Press Ctrl+C to stop."
  while [ -z "$DEVICES" ]; do sleep 2; DEVICES=$(usb_devices); done
fi
if [ -z "$DEVICES" ]; then
  echo "No USB device found. Check the OTG adapter and the cable."
  echo "If this took 15 seconds, install the Termux:API app as well as the package."
  exit 1
fi
if [ "$(echo "$DEVICES" | wc -l)" -gt 1 ]; then
  echo "More than one USB device is connected. Leave only the OBD cable plugged in."
  exit 1
fi
[ $# -gt 0 ] || set -- ui
# The callback must be in Termux's own storage, where programs may run.
RUN="$HOME/.cache/roadbench-usb.sh"
mkdir -p "$HOME/.cache"
{
  echo "#!$(command -v bash)"
  printf 'cd %q\n' "$PWD"
  echo 'export PYTHONPATH=src'
  printf 'python3 -m roadbench'
  printf ' %q' "$@"
  # termux-usb hides normal output, so send it to the error stream.
  if [ -n "${ROADBENCH_LOG:-}" ]; then  # car_test.sh wants a copy and the result
    printf ' --usb-fd "$1" 2>&1 | tee %q 1>&2\necho "${PIPESTATUS[0]}" > %q\n' \
      "$ROADBENCH_LOG" "$ROADBENCH_LOG.done"
  else
    echo ' --usb-fd "$1" 1>&2'
  fi
} > "$RUN"
chmod 700 "$RUN"
exec termux-usb -r -e "$RUN" "$DEVICES"
