#!/usr/bin/env bash
# Guided first test with the Mongoose. Read-only.
#   bash scripts/car_test.sh            at the car
#   bash scripts/car_test.sh practice   anywhere: a stand-in cable tries every case
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
CAR=saab
[ -f vehicles/local/saab.toml ] || CAR=example

on_android() { command -v termux-usb >/dev/null; }

# Run roadbench through the cable. Output goes to the screen and to $WORK/log.
through_cable() {
  export ROADBENCH_LOG="$WORK/log"
  : > "$WORK/log"; rm -f "$WORK/log.done"
  if on_android; then
    bash scripts/android_cable.sh "$@" 2>&1 | tee "$WORK/launcher"
    for _ in $(seq 20); do  # the result can arrive just after the launcher ends
      [ -f "$WORK/log.done" ] && break
      sleep 0.5
    done
    if [ ! -f "$WORK/log.done" ]; then
      cp "$WORK/launcher" "$WORK/log"
      grep -q "No USB device" "$WORK/log" &&
        echo "Try this: Reseat the USB adapter, or flip the USB-C end over."
      return 1
    fi
    return "$(cat "$WORK/log.done")"
  fi
  PYTHONPATH=src python3 -m roadbench "$@" 2>&1 | tee "$WORK/log"
  return "${PIPESTATUS[0]}"
}

yes_no() {
  local answer
  read -r -p "$1 [Y/n] " answer || return 1
  [[ ! $answer =~ ^[Nn] ]]
}

practice() {
  local good=0 bad=0 cc
  cc=$(command -v cc || command -v clang || command -v gcc) || { echo "Run: pkg install clang"; exit 1; }
  "$cc" -shared -fPIC -o "$WORK/libj2534_mongoose.so" tests/fake_j2534.c || exit 1
  {
    echo "#!$(command -v bash)"
    echo 'if [ "$1" = -l ]; then echo "$FAKE_LIST"; exit; fi'
    echo 'exec 9<"$FAKE_USB"; exec "$3" 9 >/dev/null'
  } > "$WORK/termux-usb"
  chmod 700 "$WORK/termux-usb"
  python3 - "$WORK" <<'PY'
import sys
from pathlib import Path
for name, product in (("mongoose", b"\x07\x01"), ("other", b"\x04\x01")):
    (Path(sys.argv[1]) / name).write_bytes(bytes(8) + b"\xe1\x18" + product + bytes(6))
PY
  mkdir "$WORK/home"
  export HOME="$WORK/home" PATH="$WORK:$PATH" ROADBENCH_PRACTICE="$WORK/evidence"
  export ROADBENCH_MONGOOSE_LIB="$WORK/libj2534_mongoose.so"

  # name, driver behaviour, USB list, USB device, text that must appear, command
  try() {
    local name=$1 want=$5
    export FAKE_MODE=$2 FAKE_LIST=$3 FAKE_USB="$WORK/$4"
    shift 5
    through_cable "$@" > "$WORK/screen" 2>&1
    if grep -qF -- "$want" "$WORK/screen"; then
      echo "  ok    $name"; good=$((good + 1))
    else
      echo "  FAIL  $name. Expected: $want"; sed 's/^/        /' "$WORK/screen"; bad=$((bad + 1))
    fi
  }
  local one='["/dev/bus/usb/001/002"]' two='["/dev/bus/usb/001/002","/dev/bus/usb/001/003"]'
  echo "PRACTICE. Nothing is sent to a real cable or car."
  try "Good scan, right car"      "" "$one" mongoose "VIN matches Example car" scan --cable --expect example
  if [ "$CAR" = saab ]; then
    try "Good scan, different car" "" "$one" mongoose "DOES NOT match" scan --cable --expect saab
  fi
  try "Cable not found"           "" "[]" mongoose "Reseat the USB adapter" scan --cable --expect example
  try "Two USB devices"           "" "$two" mongoose "Leave only the Mongoose" scan --cable --expect example
  try "Wrong USB device"          "" "$one" other "Unplug any other USB device" scan --cable --expect example
  try "OBD plug has no power"     novolt "$one" mongoose "check the fuse" scan --cable --expect example
  try "Cable not in the car"      loose "$one" mongoose "plug has 0.0 V" scan --cable --expect example
  try "Car's network asleep"      noack "$one" mongoose "plug has 12.6 V" scan --cable --expect example
  try "Ignition off"              silent "$one" mongoose "ignition fully on" scan --cable --expect example
  try "Driver stops"              crash "$one" mongoose "plug it back in" scan --cable --expect example
  try "Reply lost, no wrong VIN"  lost "$one" mongoose "VIN      not reported" scan --cable --expect example
  try "Repeat readings"           "" "$one" mongoose "10 of 10, 10 good" prove --count 10
  echo
  echo "$good passed, $bad failed"
  if [ "$bad" -gt 0 ]; then exit 1; fi
  echo "The test itself works on this device. Next: bash scripts/car_test.sh at the car."
}

car() {
  local report
  report="docs/evidence/phase1/car-test-$(date -u +%Y%m%dT%H%M%SZ).txt"
  if on_android && ! timeout 15 termux-usb -l >/dev/null; then
    echo "Termux:API is not answering. Check that its app is installed."; exit 1
  fi
  cat <<'TEXT'
Do these in order:

  1. Plug the Mongoose into the OBD port.
  2. Turn the ignition on. Leave the engine off.
  3. Connect the USB end to this device.

This test only reads. It cannot change anything on the car.

TEXT
  read -r -p "Press Enter when ready. " _ || exit 1
  while true; do
    echo "Scanning. Approve the USB request if one appears."
    echo
    if through_cable scan --cable --expect "$CAR"; then break; fi
    echo
    yes_no "Scan did not work. Try again?" || { finish "$report" "SCAN FAILED"; exit 1; }
  done
  if ! grep -q "^VIN matches" "$WORK/log"; then
    finish "$report" "VIN NOT CONFIRMED"
    echo "The car answered, but its VIN was missing or not the one on file. Scan again before going on."
    exit 1
  fi
  mkdir -p "$(dirname "$report")"
  cp "$WORK/log" "$report"
  echo
  if ! yes_no "The VIN is right. Run the 100-reading test now? It takes a couple of minutes."; then
    finish "$report" "SCAN PASSED, 100 READINGS NOT RUN" keep
    exit 0
  fi
  if through_cable prove; then finish "$report" "ALL PASSED" keep
  else finish "$report" "SCAN PASSED, 100 READINGS FAILED" keep; exit 1; fi
}

finish() {
  mkdir -p "$(dirname "$1")"
  [ "${3:-}" = keep ] || : > "$1"
  { echo; tr '\r' '\n' < "$WORK/log" | tail -n 60; echo; echo "RESULT: $2"; } >> "$1"
  echo
  echo "RESULT: $2"
  echo "Saved, VIN masked: $1"
  echo "Turn the ignition off so the battery does not drain."
}

case "${1:-car}" in
  practice) practice ;;
  car) car ;;
  *) echo "Use: bash scripts/car_test.sh [practice]"; exit 2 ;;
esac
