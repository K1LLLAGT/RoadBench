"""Waveshare 2-CH CAN FD HAT, channel 0, through Linux SocketCAN.

The board first listens without taking part. It only starts to talk when the traffic it
hears is clean, so a wrong bit rate cannot disturb the car.
"""

import asyncio
import socket
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from roadbench.core.errors import DecodeError, EcuTimeout, LinkError
from roadbench.core.transport import Dialect, EcuReply, LinkConfig, TransportCaps
from roadbench.protocols import isotp

READ_ONLY = frozenset((0x01, 0x02, 0x03, 0x06, 0x07, 0x09, 0x0A))
MODE_HELPER = Path("/usr/local/sbin/roadbench-can")
LISTEN_SECONDS = 1.0
MAX_PENDING = 20
_FRAME = struct.Struct("=IB3x8s")
_ERROR, _EXTENDED = 0x20000000, 0x80000000


class CanBus(Protocol):
    def listen_only(self, on: bool) -> None: ...
    def send(self, can_id: int, data: bytes) -> None: ...
    def receive(self, seconds: float) -> tuple[int, bytes] | None: ...
    def close(self) -> None: ...


class BusError(LinkError):
    """The controller saw damaged traffic."""


@dataclass(frozen=True)
class Board:
    interface: str | None
    problem: str | None


def find_board(network: Path = Path("/sys/class/net"), helper: Path = MODE_HELPER) -> Board:
    """Find channel 0 by the SPI port it is wired to. can0 and can1 can swap at boot."""
    for path in sorted(network.glob("can*")):
        if "spi0.0" in str((path / "device").resolve()):
            if not helper.exists():
                return Board(path.name, "Run system/install.sh --with-can on the Pi first.")
            return Board(path.name, None)
    return Board(None, "No CAN board found. It only works on the assembled handheld.")


# From <linux/can/raw.h>. Python only names it from 3.13 on.
CAN_RAW_ERR_FILTER = 2


class SocketCan:
    def __init__(self, interface: str) -> None:
        self._interface = interface
        self._socket: socket.socket | None = None

    def listen_only(self, on: bool) -> None:
        self.close()
        mode = "listen" if on else "talk"
        done = subprocess.run(["sudo", "-n", str(MODE_HELPER), mode], capture_output=True,
                              text=True, timeout=10)
        if done.returncode:
            raise LinkError(f"could not set up the CAN board: {done.stderr.strip()}")
        s = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
        s.setsockopt(socket.SOL_CAN_RAW, CAN_RAW_ERR_FILTER, 0x1FFFFFFF)
        s.bind((self._interface,))
        self._socket = s

    def _open(self) -> socket.socket:
        if self._socket is None:
            raise LinkError("the CAN board is not open")
        return self._socket

    def send(self, can_id: int, data: bytes) -> None:
        try:
            self._open().send(_FRAME.pack(can_id, len(data), data.ljust(8, b"\0")))
        except OSError as e:
            raise LinkError("the CAN board could not send; check the ignition") from e

    def receive(self, seconds: float) -> tuple[int, bytes] | None:
        s = self._open()
        s.settimeout(max(seconds, 0.001))
        try:
            can_id, size, data = _FRAME.unpack(s.recv(16))
        except TimeoutError:
            return None
        except OSError as e:
            raise LinkError("the CAN board stopped working") from e
        if can_id & _ERROR:
            raise BusError("the CAN board heard damaged traffic")
        return can_id, data[:size]

    def close(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None


class CanBoardTransport:
    def __init__(self, bus: CanBus) -> None:
        self._bus = bus
        self._cfg: LinkConfig | None = None

    @property
    def caps(self) -> TransportCaps:
        return TransportCaps("CAN board", False, frozenset({"ISO15765"}), 7, True)

    async def open(self, cfg: LinkConfig) -> None:
        if cfg.dialect is not Dialect.OBD2:
            raise LinkError("the CAN board only speaks generic OBD-II for now")
        await asyncio.to_thread(self._join)
        self._cfg = cfg

    def _join(self) -> None:
        self._bus.listen_only(True)
        try:
            end = time.monotonic() + LISTEN_SECONDS
            while (left := end - time.monotonic()) > 0:
                self._bus.receive(left)
        except BusError as e:
            self._bus.close()
            raise LinkError("this car's CAN bus does not run at 500 kbit/s, so the board "
                            "stayed silent") from e
        except LinkError:
            self._bus.close()
            raise
        self._bus.listen_only(False)

    async def close(self) -> None:
        self._cfg = None
        try:
            await asyncio.to_thread(self._bus.listen_only, True)
        except LinkError:
            pass
        finally:
            self._bus.close()

    async def battery_voltage(self) -> float | None:
        return None  # the board is not connected to the car's battery pin

    async def request(self, payload: bytes, *, timeout: float) -> bytes:
        cfg = self._link()
        found = await asyncio.to_thread(self._ask, cfg.tx_id, payload, timeout, cfg.rx_id)
        if not found:
            raise EcuTimeout(f"no complete reply from {cfg.rx_id:03X}")
        return found[0].payload

    async def functional(self, payload: bytes, *, window: float) -> list[EcuReply]:
        return await asyncio.to_thread(self._ask, self._link().functional_id, payload, window,
                                       None)

    def _link(self) -> LinkConfig:
        if self._cfg is None:
            raise LinkError("link is not open")
        return self._cfg

    def _ask(self, can_id: int, payload: bytes, window: float, only: int | None
             ) -> list[EcuReply]:
        if not 1 <= len(payload) <= 7 or payload[0] not in READ_ONLY:
            raise LinkError("the CAN board only accepts read-only OBD-II requests for now")
        self._bus.send(can_id, isotp.segment(payload)[0])
        boxes: dict[int, isotp.Reassembler] = {}
        unfinished: dict[int, float] = {}
        replies: list[EcuReply] = []
        waits = 0
        end = time.monotonic() + window
        while (left := max(end, *unfinished.values(), 0) - time.monotonic()) > 0:
            frame = self._bus.receive(left)
            if frame is None or not 0x7E8 <= frame[0] <= 0x7EF or not frame[1]:
                continue
            sender, data = frame
            if isotp.is_flow_control(data):
                continue
            try:
                done, more = boxes.setdefault(sender, isotp.Reassembler()).feed(data)
            except DecodeError:
                unfinished.pop(sender, None)
                continue  # ends as a missing reply
            if more:
                self._bus.send(sender - 8, isotp.FLOW_CONTROL)
            if done is None:
                unfinished[sender] = time.monotonic() + 1
                continue
            unfinished.pop(sender, None)
            if len(done) == 3 and done[0] == 0x7F and done[2] == 0x78:
                waits += 1
                if waits > MAX_PENDING:
                    raise EcuTimeout("the ECU kept asking for more time")
                unfinished[sender] = time.monotonic() + 5
                continue
            if done[0] not in (0x7F, payload[0] + 0x40):
                continue  # a late answer to an earlier request
            if only is None or sender == only:
                replies.append(EcuReply(sender, done))
                if only is not None:
                    break
        return replies
