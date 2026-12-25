"""Byte links to a serial OBD adapter: a kernel serial port, or an FTDI chip over raw USB.

The raw USB way needs no kernel driver and no root, so it works in Termux with the handle
that termux-usb passes in.
"""

import ctypes as C
import fcntl
import os
import select
import termios
import time
from pathlib import Path
from typing import Any, Protocol

from roadbench.core.errors import LinkError

BAUD_DIVISOR = 26  # 3 MHz / 26 = 115200 baud, within 0.2 percent
OUT, IN, PACKET = 0x02, 0x81, 64


class Port(Protocol):
    def write(self, data: bytes) -> None: ...
    def read(self, seconds: float) -> bytes: ...
    def close(self) -> None: ...


class Tty:
    """/dev/ttyUSB0 on Linux, or on Android when the kernel has the FTDI driver."""

    def __init__(self, path: Path) -> None:
        try:
            self._fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as e:
            raise LinkError(f"could not open {path}: {e.strerror}") from e
        a = termios.tcgetattr(self._fd)
        a[0] = a[1] = a[3] = 0
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[4] = a[5] = termios.B115200
        termios.tcsetattr(self._fd, termios.TCSANOW, a)

    def write(self, data: bytes) -> None:
        try:
            os.write(self._fd, data)
        except OSError as e:
            raise LinkError("the OBD cable was unplugged") from e

    def read(self, seconds: float) -> bytes:
        try:
            if not select.select([self._fd], [], [], max(seconds, 0))[0]:
                return b""
            data = os.read(self._fd, 4096)
        except OSError as e:
            raise LinkError("the OBD cable was unplugged") from e
        if not data:
            raise LinkError("the OBD cable was unplugged")
        return data

    def close(self) -> None:
        os.close(self._fd)


class _Control(C.Structure):
    _fields_ = [("kind", C.c_uint8), ("request", C.c_uint8), ("value", C.c_uint16),
                ("index", C.c_uint16), ("size", C.c_uint16), ("timeout", C.c_uint32),
                ("data", C.c_void_p)]


class _Bulk(C.Structure):
    _fields_ = [("endpoint", C.c_uint32), ("size", C.c_uint32), ("timeout", C.c_uint32),
                ("data", C.c_void_p)]


class _Command(C.Structure):
    _fields_ = [("interface", C.c_int32), ("code", C.c_int32), ("data", C.c_void_p)]


def _code(way: int, number: int, size: int) -> int:
    return way << 30 | size << 16 | ord("U") << 8 | number


CONTROL = _code(3, 0, C.sizeof(_Control))
BULK = _code(3, 2, C.sizeof(_Bulk))
CLAIM, RELEASE = _code(2, 15, 4), _code(2, 16, 4)
COMMAND, DISCONNECT = _code(3, 18, C.sizeof(_Command)), _code(0, 22, 0)


def without_status(raw: bytes) -> bytes:
    """The chip starts every USB packet with two status bytes."""
    return b"".join(raw[i + 2:i + PACKET] for i in range(0, len(raw), PACKET))


class FtdiUsb:
    def __init__(self, fd: int) -> None:
        self._fd = os.dup(fd)
        try:
            self._ioctl(COMMAND, _Command(0, DISCONNECT, None))
        except OSError:
            pass  # no kernel driver was holding it
        try:
            self._ioctl(CLAIM, C.c_uint32(0))
            for request, value in ((0, 0),              # reset
                                   (3, BAUD_DIVISOR), (4, 8),  # 115200, 8N1
                                   (2, 0),              # no flow control
                                   (9, 2),              # answer within 2 ms
                                   (1, 0x0303),         # DTR and RTS on
                                   (0, 1), (0, 2)):     # empty both buffers
                self._ioctl(CONTROL, _Control(0x40, request, value, 0, 0, 1000, None))
        except OSError as e:
            os.close(self._fd)
            raise LinkError(f"could not set up the OBD cable's USB chip: {e.strerror}") from e

    def _ioctl(self, code: int, argument: Any) -> int:
        return int(fcntl.ioctl(self._fd, code, argument))

    def _bulk(self, endpoint: int, buffer: Any, size: int, ms: int) -> int:
        return self._ioctl(BULK, _Bulk(endpoint, size, ms, C.addressof(buffer)))

    def write(self, data: bytes) -> None:
        try:
            self._bulk(OUT, C.create_string_buffer(data, len(data)), len(data), 1000)
        except OSError as e:
            raise LinkError("the OBD cable was unplugged") from e

    def read(self, seconds: float) -> bytes:
        buffer = C.create_string_buffer(512)
        end = time.monotonic() + seconds
        while True:
            left = int((end - time.monotonic()) * 1000)
            try:  # the chip answers every 2 ms; a shorter wait could cut a packet off
                size = self._bulk(IN, buffer, 512, min(max(left, 20), 200))
                got = without_status(buffer.raw[:size])
            except TimeoutError:
                got = b""
            except OSError as e:
                raise LinkError("the OBD cable was unplugged") from e
            if got or time.monotonic() >= end:
                return got

    def close(self) -> None:
        try:
            self._ioctl(RELEASE, C.c_uint32(0))
        except OSError:
            pass  # already unplugged
        os.close(self._fd)
