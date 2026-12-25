#!/usr/bin/env bash
# Build the pinned Mongoose driver and run its no-hardware self-test. Needs no car or cable.
set -euo pipefail
cd "$(dirname "$0")/.."
COMMIT=822997400798819fc6ff3f284b9571f5f97cd7a1
SRC=third_party/build/libj2534_mongoose
LOG="docs/evidence/phase0/driver-$(uname -m).txt"

if [ ! -d "$SRC/.git" ]; then
  mkdir -p third_party/build
  git clone -q https://github.com/roffe/libj2534_mongoose "$SRC"
fi
git -C "$SRC" -c advice.detachedHead=false checkout -q "$COMMIT"

{
  echo "date    $(date -u +%FT%TZ)"
  echo "machine $(uname -m)"
  echo "kernel  $(uname -r)"
  [ -r /proc/device-tree/model ] && echo "model   $(tr -d '\0' < /proc/device-tree/model)"
  echo "commit  $(git -C "$SRC" rev-parse HEAD)"
  make -C "$SRC" clean
  make -C "$SRC"
  (cd "$SRC" && python3 test_fake.py)
} 2>&1 | tee "$LOG"

grep -qx PASS "$LOG" || { echo "FAILED: no PASS line"; exit 1; }
if [ "$(uname -m)" = aarch64 ]; then
  echo "Gate passed on aarch64. Evidence: $LOG"
else
  echo "Passed, but this machine is $(uname -m). Run it on the Pi for the gate."
fi
