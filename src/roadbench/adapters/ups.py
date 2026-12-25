"""Waveshare UPS HAT (E) over I2C. Registers: data/SOURCES.md."""

import ctypes as C
import os
from dataclasses import dataclass
from typing import Protocol

ADDRESS = 0x2D
CUT_POWER = (0x01, 0x55)  # cuts the Pi's power about 30 seconds later
_I2C_RDWR, _READ = 0x0707, 0x0001


class Bus(Protocol):
    def read(self, register: int, size: int) -> bytes: ...
    def write(self, register: int, value: int) -> None: ...


class _Message(C.Structure):
    _fields_ = [("address", C.c_uint16), ("flags", C.c_uint16), ("size", C.c_uint16),
                ("data", C.POINTER(C.c_uint8))]


class _Transfer(C.Structure):
    _fields_ = [("messages", C.POINTER(_Message)), ("count", C.c_uint32)]


class I2cBus:
    """One combined write-then-read, which is what the board's own demo does."""

    def __init__(self, path: str = "/dev/i2c-1") -> None:
        self._path = path
        self._ioctl = C.CDLL(None, use_errno=True).ioctl
        self._ioctl.argtypes = (C.c_int, C.c_ulong, C.c_void_p)

    def _run(self, *messages: _Message) -> None:
        batch = (_Message * len(messages))(*messages)
        job = _Transfer(batch, len(messages))
        fd = os.open(self._path, os.O_RDWR)
        try:
            if self._ioctl(fd, _I2C_RDWR, C.byref(job)) < 0:
                raise OSError(C.get_errno(), "the UPS board did not answer")
        finally:
            os.close(fd)

    def read(self, register: int, size: int) -> bytes:
        ask, answer = (C.c_uint8 * 1)(register), (C.c_uint8 * size)()
        self._run(_Message(ADDRESS, 0, 1, ask), _Message(ADDRESS, _READ, size, answer))
        return bytes(answer)

    def write(self, register: int, value: int) -> None:
        self._run(_Message(ADDRESS, 0, 2, (C.c_uint8 * 2)(register, value)))


@dataclass(frozen=True)
class Battery:
    percent: int
    volts: float
    lowest_cell: float
    milliamps: int  # negative while running from the battery
    plugged_in: bool
    minutes_left: int | None


def read_battery(bus: Bus) -> Battery | None:
    """Return None when the values cannot be right, so nothing acts on a bad read."""
    status = bus.read(0x02, 2)
    pack = bus.read(0x20, 12)
    cells = bus.read(0x30, 8)

    def word(raw: bytes, at: int) -> int:
        return int.from_bytes(raw[at:at + 2], "little")

    volts, percent = word(pack, 0) / 1000, word(pack, 4)
    lowest = min(word(cells, i) for i in range(0, 8, 2)) / 1000
    if percent > 100 or not 8 <= volts <= 18 or not 2 <= lowest <= 4.5 or not status[1] & 0x02:
        return None
    current = int.from_bytes(pack[2:4], "little", signed=True)
    left = word(pack, 8)
    return Battery(percent, volts, lowest, current, bool(status[0] & 0x20),
                   left if current < 0 and 0 < left < 6000 else None)


def cut_power_soon(bus: Bus) -> None:
    bus.write(*CUT_POWER)
