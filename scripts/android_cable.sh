#!/usr/bin/env bash
# Use the Mongoose from Termux without root. Needs the Termux:API app and its package.
#   bash scripts/android_cable.sh          touch screens
#   bash scripts/android_cable.sh prove    the 100-reading test
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
command -v termux-usb >/dev/null || { echo "Run: pkg install termux-api"; exit 1; }
DEVICES=$(timeout 15 termux-usb -l | grep -o '/dev/bus/usb/[0-9]*/[0-9]*' || true)
if [ -z "$DEVICES" ]; then
  echo "No USB device found. Check the OTG adapter and the cable."
  echo "If this took 15 seconds, install the Termux:API app as well as the package."
  exit 1
fi
if [ "$(echo "$DEVICES" | wc -l)" -gt 1 ]; then
  echo "More than one USB device is connected. Leave only the Mongoose plugged in."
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
