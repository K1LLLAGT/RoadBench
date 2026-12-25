"""Watches the handheld's own battery. Runs as root, apart from the app.

    python3 -m roadbench.power          publish the level and shut down when it is low
    python3 -m roadbench.power cut      last step of a power-off: tell the board to cut power
"""

import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from roadbench.adapters.ups import Battery, Bus, I2cBus, cut_power_soon, read_battery

LEVEL = Path("/run/roadbench/power.json")
LOW_PERCENT, LOW_CELL = 10, 3.1
READS_IN_A_ROW = 3
EVERY_SECONDS = 10
FRESH_SECONDS = 60


def is_low(b: Battery) -> bool:
    return not b.plugged_in and (b.percent <= LOW_PERCENT or b.lowest_cell < LOW_CELL)


class Watcher:
    def __init__(self, bus: Bus, level: Path) -> None:
        self._bus, self._level, self._low = bus, level, 0

    def step(self) -> bool:
        """Read once and publish. True means it is time to shut down."""
        try:
            battery = read_battery(self._bus)
        except OSError:
            battery = None
        if battery is None:
            return False  # an unreadable board is not proof of an empty battery
        self._low = self._low + 1 if is_low(battery) else 0
        draft = self._level.with_suffix(".new")
        draft.write_text(json.dumps(asdict(battery) | {"at": time.time()}), encoding="utf-8")
        draft.chmod(0o644)
        draft.replace(self._level)
        return self._low >= READS_IN_A_ROW


def published(level: Path = LEVEL) -> dict[str, Any] | None:
    """What the app shows. None when there is no battery board or the value is old."""
    try:
        data: dict[str, Any] = json.loads(level.read_text(encoding="utf-8"))
        return data if abs(time.time() - data["at"]) < FRESH_SECONDS else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def cut(bus: Bus) -> bool:
    """Only on battery: with a charger connected the board would start the Pi again."""
    battery = read_battery(bus)
    if battery is None or battery.plugged_in:
        return False
    cut_power_soon(bus)
    return True


def main() -> None:
    if sys.argv[1:] == ["cut"]:
        try:
            cut(I2cBus())
        except OSError:
            pass  # powering off matters more
        return
    os.umask(0o022)
    watcher = Watcher(I2cBus(), LEVEL)
    while not watcher.step():
        time.sleep(EVERY_SECONDS)
    print("Battery is low. Shutting down.", flush=True)
    subprocess.run(["systemctl", "poweroff"], check=True)


if __name__ == "__main__":
    main()
