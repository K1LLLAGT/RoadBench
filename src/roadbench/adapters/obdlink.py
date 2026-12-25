"""OBDLink SX, and other adapters that understand ELM327 commands.

The adapter finds the car's protocol by itself. Replies from older, non-CAN cars are put
into the same shape as CAN replies, so the rest of the app needs only one decoder.
"""

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from roadbench.adapters.serialport import Port
from roadbench.core.errors import DecodeError, EcuTimeout, LinkError
from roadbench.core.transport import Dialect, EcuReply, LinkConfig, TransportCaps
from roadbench.protocols import isotp, obd2

ALLOWED = frozenset((0x01, 0x02, 0x03, 0x04, 0x06, 0x07, 0x09, 0x0A))
SEARCH_SECONDS, ANSWER_SECONDS = 40.0, 12.0


@dataclass(frozen=True)
class Bus:
    name: str
    kind: str  # can11, can29, kwp or old


BUSES = {
    "1": Bus("SAE J1850 PWM, 41.6 kbit/s", "old"),
    "2": Bus("SAE J1850 VPW, 10.4 kbit/s", "old"),
    "3": Bus("ISO 9141-2", "old"),
    "4": Bus("ISO 14230-4 KWP, slow start", "kwp"),
    "5": Bus("ISO 14230-4 KWP, fast start", "kwp"),
    "6": Bus("CAN 11-bit, 500 kbit/s", "can11"),
    "7": Bus("CAN 29-bit, 500 kbit/s", "can29"),
    "8": Bus("CAN 11-bit, 250 kbit/s", "can11"),
    "9": Bus("CAN 29-bit, 250 kbit/s", "can29"),
}
NO_ANSWER = ("NO DATA", "UNABLE TO CONNECT", "BUS INIT: ERROR", "BUS INIT: ...ERROR")
FAULTS = ("CAN ERROR", "BUS ERROR", "BUS BUSY", "FB ERROR", "BUFFER FULL", "STOPPED", "ACT ALERT",
          "LV RESET", "LP ALERT")
_HEX = re.compile(r"(?:[0-9A-F]{2})+")


class Elm:
    """One command at a time. An empty line is never sent: it would repeat the last command."""

    def __init__(self, port: Port) -> None:
        self._port = port

    def ask(self, command: str, seconds: float = 2.0) -> list[str]:
        while self._port.read(0):
            pass  # leftovers
        self._port.write(command.encode("ascii") + b"\r")
        raw = bytearray()
        end = time.monotonic() + seconds
        while b">" not in raw:
            left = end - time.monotonic()
            if left <= 0:
                raise LinkError("the OBD adapter did not answer; plug it into the car")
            raw += self._port.read(left)
        text = raw.split(b">")[0].replace(b"\0", b"").decode("ascii", "replace")
        lines = [x.strip() for x in re.split(r"[\r\n]+", text)]
        return [x for x in lines if x and x != command]

    def close(self) -> None:
        self._port.close()


def frames(lines: list[str], bus: Bus) -> list[tuple[int, bytes]]:
    """Sender and data for each line the adapter printed."""
    found = []
    for line in lines:
        text = line.replace(" ", "")
        if bus.kind.startswith("can"):
            digits = 3 if bus.kind == "can11" else 8
            head, body = text[:digits], text[digits:]
            if re.fullmatch(f"[0-9A-F]{{{digits}}}", head) and _HEX.fullmatch(body):
                found.append((int(head, 16), bytes.fromhex(body)))
        elif _HEX.fullmatch(text):
            raw = bytes.fromhex(text)
            size = 4 if bus.kind == "kwp" and not raw[0] & 0x3F else 3
            if len(raw) > size + 1:
                found.append((raw[2], raw[size:-1]))  # the last byte is a checksum
    return found


def join_old(request: bytes, parts: list[bytes]) -> bytes | None:
    """Turn the separate messages of a non-CAN reply into one CAN-shaped reply."""
    service, item = request[0], request[1] if len(request) > 1 else None
    if service in (0x03, 0x07, 0x0A):
        pairs = [p[i:i + 2] for p in parts for i in range(1, len(p) - 1, 2)]
        real = [x for x in pairs if x != b"\0\0"]
        return bytes((service + 0x40, len(real))) + b"".join(real)
    if service == 0x09 and item in (0x02, 0x04, 0x06, 0x0A):
        by_number = {p[2]: p[3:] for p in parts if len(p) == 7 and p[1] == item}
        if sorted(by_number) != list(range(1, len(by_number) + 1)):
            return None  # a message was lost
        data = b"".join(by_number[n] for n in sorted(by_number))
        size = {0x02: 20, 0x04: 16, 0x06: 4, 0x0A: 20}[item]
        if not data or len(data) % size:
            return None
        head = bytes((0x49, item, len(data) // size))
        return head + (data[3:] if item == 0x02 else data)  # a VIN is padded to 20
    return parts[0]


def replies(request: bytes, lines: list[str], bus: Bus) -> list[EcuReply]:
    """Complete answers only. A damaged or unfinished one is left out, never guessed."""
    ready: list[EcuReply] = []
    boxes: dict[int, isotp.Reassembler] = {}
    parts: dict[int, list[bytes]] = {}
    for sender, data in frames(lines, bus):
        if bus.kind.startswith("can"):
            if not data or isotp.is_flow_control(data):
                continue
            try:
                done, _ = boxes.setdefault(sender, isotp.Reassembler()).feed(data)
            except DecodeError:
                continue
        else:
            done = data
        if not done or done[0] not in (0x7F, request[0] + 0x40):
            continue
        if done[0] == 0x7F:
            if done[-1] != 0x78:  # 78 only means the answer is still coming
                ready.append(EcuReply(sender, done))
        elif bus.kind.startswith("can"):
            ready.append(EcuReply(sender, done))
        elif done not in parts.setdefault(sender, []):
            parts[sender].append(done)
    for sender, group in parts.items():
        joined = join_old(request, group)
        if joined is not None:
            ready.append(EcuReply(sender, joined))
    return ready


class ObdLinkTransport:
    def __init__(self, open_port: Callable[[], Port]) -> None:
        self._open_port = open_port
        self._elm: Elm | None = None
        self._bus: Bus | None = None
        self._engine = 0
        self._name = "OBD adapter"

    @property
    def caps(self) -> TransportCaps:
        return TransportCaps(self._name, False, frozenset(b.name for b in BUSES.values()), 7,
                             False, self._bus.name if self._bus else None, True)

    async def open(self, cfg: LinkConfig) -> None:
        if cfg.dialect is not Dialect.OBD2:
            raise LinkError("the OBDLink only speaks generic OBD-II for now")
        self._elm = Elm(await asyncio.to_thread(self._open_port))
        try:
            await asyncio.to_thread(self._start)
        except BaseException:
            await self.close()
            raise

    def _start(self) -> None:
        elm = self._link()
        for attempt in range(3):  # the first may land in the middle of something
            try:
                elm.ask("ATE0", 1.5)
                break
            except LinkError:
                if attempt == 2:
                    raise
        elm.ask("ATWS", 4)
        # Echo, line feeds and spaces off; headers and long messages on; do not store anything.
        for command in ("ATE0", "ATL0", "ATS0", "ATH1", "ATAL", "ATM0"):
            if "OK" not in elm.ask(command):
                raise LinkError(f"the OBD adapter refused {command}")
        for command in ("STDI", "ATI"):
            answer = elm.ask(command)
            if answer and answer[0] != "?":
                self._name = answer[0]
                break
        volts = self._volts()
        if volts is not None and volts < 6:
            raise LinkError(f"nothing on the car's network heard the cable; the OBD plug has "
                            f"{volts:.1f} V")
        elm.ask("ATSP0")
        lines = self._send(b"\x01\x00", SEARCH_SECONDS)
        number = "".join(elm.ask("ATDPN")).lstrip("A")
        bus = BUSES.get(number)
        found = [] if bus is None else [r for r in replies(b"\x01\x00", lines, bus)
                                        if r.payload[0] == 0x41]
        if not found:
            raise LinkError("no ECU answered; check the ignition and the connector")
        self._bus = bus
        self._engine = obd2.pick_engine([r.rx_id for r in found])

    async def close(self) -> None:
        elm, self._elm, self._bus = self._elm, None, None
        if elm is not None:
            await asyncio.to_thread(self._end, elm)

    @staticmethod
    def _end(elm: Elm) -> None:
        try:
            elm.ask("ATPC", 1)  # let go of the car's network
        except LinkError:
            pass  # already unplugged
        finally:
            elm.close()

    def _link(self) -> Elm:
        if self._elm is None:
            raise LinkError("link is not open")
        return self._elm

    def _volts(self) -> float | None:
        found = re.search(r"\d+\.\d+", " ".join(self._link().ask("ATRV")))
        return float(found[0]) if found else None

    def _send(self, payload: bytes, seconds: float) -> list[str]:
        if not 1 <= len(payload) <= 7 or payload[0] not in ALLOWED:
            raise LinkError("the OBDLink only accepts generic OBD-II requests")
        lines = []
        for line in self._link().ask(payload.hex().upper(), seconds):
            text = line.removeprefix("SEARCHING...").strip()
            if text.endswith(NO_ANSWER):
                return []
            if any(fault in text for fault in FAULTS):
                raise LinkError(f"the car's network could not be read ({text})")
            if text == "?":
                raise LinkError("the OBD adapter did not understand a request")
            if text and "<" not in text:  # "<" marks a damaged message
                lines.append(text)
        return lines

    def _ask(self, payload: bytes) -> list[EcuReply]:
        if self._bus is None:
            raise LinkError("link is not open")
        return replies(payload, self._send(payload, ANSWER_SECONDS), self._bus)

    async def battery_voltage(self) -> float | None:
        return await asyncio.to_thread(self._volts)

    async def request(self, payload: bytes, *, timeout: float) -> bytes:
        for r in await asyncio.to_thread(self._ask, payload):
            if r.rx_id == self._engine:
                return r.payload
        raise EcuTimeout(f"no complete reply from {self._engine:02X}")

    async def functional(self, payload: bytes, *, window: float) -> list[EcuReply]:
        return await asyncio.to_thread(self._ask, payload)
