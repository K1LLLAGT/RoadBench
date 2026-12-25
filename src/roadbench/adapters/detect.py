"""Works out which OBD cable is plugged in."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from roadbench.adapters.mongoose import Cable, find_cable, usb_id
from roadbench.adapters.serialport import FtdiUsb, Port, Tty

FTDI = {(0x0403, 0x6015), (0x0403, 0x6001)}  # OBDLink SX is 6015


@dataclass(frozen=True)
class SerialAdapter:
    open_port: Callable[[], Port]
    problem: str | None = None


def find_adapter(root: Path, usb_fd: int | None = None,
                 serial: Path = Path("/dev/serial/by-id")) -> Cable | SerialAdapter:
    if usb_fd is not None:
        if usb_id(usb_fd) in FTDI:
            return SerialAdapter(lambda: FtdiUsb(usb_fd))
        return find_cable(root, usb_fd)
    if override := os.environ.get("ROADBENCH_OBD_PORT"):
        return SerialAdapter(lambda: Tty(Path(override)))
    if serial.is_dir():
        for path in sorted(serial.iterdir()):
            if any(n in path.name.lower() for n in ("obdlink", "scantool")):
                return SerialAdapter(partial(Tty, path))
    return find_cable(root)
