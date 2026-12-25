"""Generic OBD-II encoding and decoding. Sources: data/SOURCES.md."""

from collections.abc import Iterable
from dataclasses import dataclass

from roadbench.core.errors import DecodeError, NegativeResponse


@dataclass(frozen=True)
class Pid:
    pid: int
    name: str
    size: int
    unit: str
    scale: float = 1.0
    offset: float = 0.0

    def decode(self, raw: bytes) -> float:
        if len(raw) != self.size:
            raise DecodeError(f"PID {self.pid:02X}: expected {self.size} bytes, got {len(raw)}")
        return int.from_bytes(raw, "big") * self.scale + self.offset

    def encode(self, value: float) -> bytes:
        raw = round((value - self.offset) / self.scale)
        return min(max(raw, 0), 256**self.size - 1).to_bytes(self.size, "big")


PIDS = {p.pid: p for p in (
    Pid(0x04, "Engine load", 1, "%", 100 / 255),
    Pid(0x05, "Coolant temperature", 1, "C", 1, -40),
    Pid(0x0B, "Intake manifold pressure", 1, "kPa"),
    Pid(0x0C, "Engine speed", 2, "rpm", 1 / 4),
    Pid(0x0D, "Vehicle speed", 1, "km/h"),
    Pid(0x0F, "Intake air temperature", 1, "C", 1, -40),
    Pid(0x10, "Mass air flow", 2, "g/s", 1 / 100),
    Pid(0x11, "Throttle position", 1, "%", 100 / 255),
    Pid(0x1F, "Run time", 2, "s"),
    Pid(0x21, "Distance with warning light on", 2, "km"),
    Pid(0x2F, "Fuel level", 1, "%", 100 / 255),
    Pid(0x42, "Module voltage", 2, "V", 1 / 1000),
    Pid(0x46, "Outside temperature", 1, "C", 1, -40),
)}


def expect(reply: bytes, service: int, *echo: int) -> bytes:
    """Check a positive reply and return the bytes after its header."""
    if len(reply) >= 3 and reply[0] == 0x7F:
        raise NegativeResponse(reply[1], reply[2])
    head = bytes((service + 0x40, *echo))
    if not reply.startswith(head):
        raise DecodeError(f"expected {head.hex()}, got {reply[:len(head)].hex() or '(empty)'}")
    return reply[len(head):]


def encode_bitmap(base: int, pids: set[int]) -> bytes:
    """Support bitmap for PIDs base+1 to base+32, first PID in the top bit."""
    return sum(1 << (32 - (p - base)) for p in pids if 1 <= p - base <= 32).to_bytes(4, "big")


def decode_bitmap(base: int, raw: bytes) -> set[int]:
    if len(raw) != 4:
        raise DecodeError("support bitmap must be 4 bytes")
    bits = int.from_bytes(raw, "big")
    return {base + n for n in range(1, 33) if bits >> (32 - n) & 1}


def decode_dtc(raw: bytes) -> str:
    if len(raw) != 2:
        raise DecodeError("trouble code must be 2 bytes")
    return f"{'PCBU'[raw[0] >> 6]}{raw[0] >> 4 & 3}{raw[0] & 15:X}{raw[1]:02X}"


def encode_dtc(code: str) -> bytes:
    try:
        first = "PCBU".index(code[0]) << 6 | int(code[1], 4) << 4 | int(code[2], 16)
        if len(code) != 5:
            raise ValueError(code)
        return bytes((first, int(code[3:], 16)))
    except (ValueError, IndexError) as e:
        raise ValueError(f"not a trouble code: {code!r}") from e


def decode_dtc_list(body: bytes) -> list[str]:
    """Body of a service 03, 07 or 0A reply on CAN: a count, then 2 bytes per code."""
    if not body or len(body) != 1 + 2 * body[0]:
        raise DecodeError("trouble-code count does not match the data")
    return [decode_dtc(body[i:i + 2]) for i in range(1, len(body), 2)]


_CONTINUOUS = ("Misfire", "Fuel system", "Components")
_SPARK = {0: "Catalyst", 1: "Heated catalyst", 2: "Evaporative system", 3: "Secondary air",
          5: "Oxygen sensor", 6: "Oxygen sensor heater", 7: "EGR or variable valve timing"}


@dataclass(frozen=True)
class Readiness:
    warning_light: bool
    code_count: int
    monitors: dict[str, bool] | None  # True means complete; None for diesel


def decode_readiness(raw: bytes) -> Readiness:
    if len(raw) != 4:
        raise DecodeError("readiness must be 4 bytes")
    a, b, c, d = raw
    if b & 0x08:  # compression ignition uses other monitor names
        return Readiness(bool(a & 0x80), a & 0x7F, None)
    monitors = {n: not b >> (i + 4) & 1 for i, n in enumerate(_CONTINUOUS) if b >> i & 1}
    monitors |= {n: not d >> i & 1 for i, n in _SPARK.items() if c >> i & 1}
    return Readiness(bool(a & 0x80), a & 0x7F, monitors)


def pick_engine(senders: Iterable[int]) -> int:
    """The engine's usual address on each kind of bus, or else the lowest one heard."""
    heard = set(senders)
    return next((a for a in (0x7E8, 0x18DAF110, 0x10, 0x11) if a in heard), min(heard))


def decode_items(body: bytes, size: int) -> list[bytes]:
    """Service 09 list: a count byte, then items of one size."""
    if not body or len(body) != 1 + size * body[0]:
        raise DecodeError("vehicle information count does not match the data")
    return [body[i:i + size] for i in range(1, len(body), size)]


def decode_text(body: bytes) -> str:
    """Service 09 text item: a count byte, then ASCII padded with zeros."""
    if len(body) < 2:
        raise DecodeError("vehicle information reply is too short")
    try:
        return body[1:].strip(b"\0").decode("ascii")
    except UnicodeDecodeError as e:
        raise DecodeError("vehicle information is not text") from e
