"""A simulated vehicle that speaks real ISO-TP frames over an in-memory CAN bus.

It is not a model of any manufacturer's software. Identity and wiring come from a
vehicle file; sensor values and trouble codes are invented for testing.
"""

import time
import tomllib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from roadbench.core import vin as vinlib
from roadbench.core.errors import DecodeError, EcuTimeout, LinkError
from roadbench.core.transport import Dialect, EcuReply, LinkConfig, TransportCaps
from roadbench.protocols import isotp, obd2

MAX_PENDING = 20


@dataclass
class Faults:
    """Problems to inject."""

    unplugged: bool = False
    silent: bool = False
    pending: int = 0  # "response pending" replies before the real one
    lose_frame: int | None = None  # drop this consecutive frame number
    voltage: float | None = None
    speed: float = 0  # km/h; any value above zero also raises engine speed


@dataclass(frozen=True)
class EcuSpec:
    name: str
    tx_id: int
    rx_id: int
    pids: frozenset[int]
    stored: tuple[str, ...]
    pending: tuple[str, ...]
    permanent: tuple[str, ...] | None


@dataclass(frozen=True)
class VehicleSpec:
    name: str
    vin: str
    notes: str
    ecus: tuple[EcuSpec, ...]


def load_vehicle(path: Path) -> VehicleSpec:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        ecus = tuple(
            EcuSpec(e["name"], e["tx_id"], e["rx_id"], frozenset(e["pids"]),
                    tuple(e.get("stored", ())), tuple(e.get("pending", ())),
                    tuple(e["permanent"]) if "permanent" in e else None)
            for e in raw["ecu"])
        spec = VehicleSpec(raw["name"], raw["vin"], raw.get("notes", ""), ecus)
    except (KeyError, TypeError, tomllib.TOMLDecodeError) as e:
        raise ValueError(f"{path.name}: bad vehicle file: {e!r}") from e
    if not vinlib.is_well_formed(spec.vin):
        raise ValueError(f"{path.name}: VIN is not valid")
    for ecu in ecus:
        if unknown := ecu.pids - obd2.PIDS.keys():
            raise ValueError(f"{path.name}: unknown PIDs {sorted(unknown)}")
        for code in (*ecu.stored, *ecu.pending, *(ecu.permanent or ())):
            obd2.encode_dtc(code)
    return spec


def engine_values(t: float, speed: float = 0) -> dict[int, float]:
    """Invented cold start and warm idle, t seconds after starting."""
    warm = min(t / 300, 1.0)
    return {
        0x04: 28 - 6 * warm, 0x05: 20 + 70 * warm, 0x0B: 42 - 8 * warm,
        0x0C: 1150 - 450 * warm + 12 * (int(t * 2) % 3 - 1) + 25 * speed, 0x0D: speed,
        0x0F: 20 + 12 * warm, 0x10: 6.2 - 1.8 * warm, 0x11: 13, 0x1F: t, 0x21: 0, 0x2F: 62,
        0x42: 14.1, 0x46: 18,
    }


@dataclass
class _Ecu:
    spec: EcuSpec
    vin: str
    stored: list[str] = field(init=False)
    pending: list[str] = field(init=False)
    ready: bool = True
    speed: float = 0
    inbox: isotp.Reassembler = field(default_factory=isotp.Reassembler)
    outbox: list[bytes] = field(default_factory=list)  # frames waiting for flow control

    def __post_init__(self) -> None:
        self.stored, self.pending = list(self.spec.stored), list(self.spec.pending)

    def answer(self, req: bytes, t: float) -> bytes:
        """Return a reply. Negative replies start with 7F."""
        service, args = req[0], req[1:]
        body: bytes | None = None
        if service == 0x01 and len(args) == 1:
            body = self._current(args[0], t)
        elif service == 0x02 and len(args) == 2:
            body = self._freeze(args[0], args[1])
        elif service in (0x03, 0x07, 0x0A) and not args:
            permanent = self.spec.permanent
            if service == 0x0A and permanent is None:
                return bytes((0x7F, service, 0x11))
            codes = {0x03: self.stored, 0x07: self.pending, 0x0A: list(permanent or ())}[service]
            body = bytes((len(codes),)) + b"".join(map(obd2.encode_dtc, codes))
        elif service == 0x04 and not args:
            self.stored, self.pending, self.ready = [], [], False
            body = b""
        elif service == 0x09 and len(args) == 1:
            body = self._info(args[0])
        elif service not in (0x01, 0x02, 0x03, 0x04, 0x07, 0x09, 0x0A):
            return bytes((0x7F, service, 0x11))
        if body is None:
            return bytes((0x7F, service, 0x12))
        return bytes((service + 0x40,)) + body

    def _supported(self, base: int) -> bytes | None:
        pids = set(self.spec.pids) | {0x01}
        pids |= {b for b in range(0x20, 0x100, 0x20) if any(p > b for p in pids)}
        if base and base not in pids:
            return None
        return obd2.encode_bitmap(base, pids)

    def _current(self, pid: int, t: float) -> bytes | None:
        if pid % 0x20 == 0:
            bits = self._supported(pid)
            return None if bits is None else bytes((pid,)) + bits
        if pid == 0x01:
            # Spark engine. Monitors: catalyst, evaporative, oxygen sensor and heater.
            support = 0b01100101
            left = 0 if self.ready else support
            light = 0x80 if self.stored else 0
            return bytes((pid, light | len(self.stored), 0x07, support, left))
        if pid not in self.spec.pids:
            return None
        return bytes((pid,)) + obd2.PIDS[pid].encode(engine_values(t, self.speed)[pid])

    def _freeze(self, pid: int, frame: int) -> bytes | None:
        if frame != 0 or not self.stored:
            return None
        if pid == 0x02:
            return bytes((pid, frame)) + obd2.encode_dtc(self.stored[0])
        if pid not in self.spec.pids:
            return None
        return bytes((pid, frame)) + obd2.PIDS[pid].encode(engine_values(120)[pid])

    def _info(self, item: int) -> bytes | None:
        is_engine = self.spec.tx_id == 0x7E0
        items = {0x0A: self.spec.name.encode().ljust(20, b"\0")}
        if is_engine:
            items |= {0x02: self.vin.encode(), 0x04: b"SIMULATED".ljust(16, b"\0")}
        if item == 0x00:
            return b"\0" + obd2.encode_bitmap(0, set(items))
        return bytes((item, 1)) + items[item] if item in items else None


class SimulatedVehicle:
    """The car side: takes tester frames, queues ECU frames."""

    def __init__(self, spec: VehicleSpec, faults: Faults | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.spec = spec
        self.faults = faults or Faults()
        self.bus: deque[tuple[int, bytes]] = deque()
        self.log: list[tuple[str, int, bytes]] = []
        self._ecus = [_Ecu(e, spec.vin) for e in spec.ecus]
        self._clock = clock
        self._start = clock()

    @property
    def voltage(self) -> float:
        return 14.1 if self.faults.voltage is None else self.faults.voltage

    def send(self, can_id: int, frame: bytes, functional_id: int) -> None:
        if self.faults.unplugged:
            raise LinkError("adapter unplugged")
        self.log.append(("tester", can_id, frame))
        if self.faults.silent:
            return
        for ecu in self._ecus:
            if can_id not in (ecu.spec.tx_id, functional_id):
                continue
            if isotp.is_flow_control(frame):
                if can_id == ecu.spec.tx_id:
                    self._put(ecu, ecu.outbox)
                    ecu.outbox = []
                continue
            request, wants_more = ecu.inbox.feed(frame)
            if wants_more:
                self._put(ecu, [isotp.FLOW_CONTROL])
            if request is not None:
                self._reply(ecu, request, broadcast=can_id == functional_id)

    def _reply(self, ecu: _Ecu, request: bytes, *, broadcast: bool) -> None:
        ecu.speed = self.faults.speed
        reply = ecu.answer(request, self._clock() - self._start)
        if broadcast and reply[0] == 0x7F:
            return  # ECUs stay quiet when a broadcast does not apply to them
        for _ in range(self.faults.pending):
            self._put(ecu, isotp.segment(bytes((0x7F, request[0], 0x78))))
        frames = isotp.segment(reply)
        self._put(ecu, frames[:1])
        ecu.outbox = [f for n, f in enumerate(frames[1:], 1) if n != self.faults.lose_frame]

    def _put(self, ecu: _Ecu, frames: list[bytes]) -> None:
        for frame in frames:
            self.bus.append((ecu.spec.rx_id, frame))
            self.log.append((ecu.spec.name, ecu.spec.rx_id, frame))


class SimulatedTransport:
    """The tester side."""

    def __init__(self, vehicle: SimulatedVehicle) -> None:
        self._car = vehicle
        self._cfg: LinkConfig | None = None

    @property
    def caps(self) -> TransportCaps:
        return TransportCaps("simulated", True, frozenset({"ISO15765"}), isotp.MAX_PAYLOAD, True)

    async def open(self, cfg: LinkConfig) -> None:
        if cfg.dialect is not Dialect.OBD2:
            raise LinkError("the simulator only speaks generic OBD-II")
        if self._car.faults.unplugged:
            raise LinkError("adapter unplugged")
        self._cfg = cfg

    async def close(self) -> None:
        self._cfg = None
        self._car.bus.clear()

    async def battery_voltage(self) -> float | None:
        if self._car.faults.unplugged:
            raise LinkError("adapter unplugged")
        return self._car.voltage

    async def request(self, payload: bytes, *, timeout: float) -> bytes:
        cfg = self._link()
        found = self._exchange(cfg.tx_id, payload)
        for reply in found:
            if reply.rx_id == cfg.rx_id:
                return reply.payload
        raise EcuTimeout(f"no complete reply from {cfg.rx_id:03X}")

    async def functional(self, payload: bytes, *, window: float) -> list[EcuReply]:
        if len(payload) > 7:
            raise ValueError("a broadcast must fit in one frame")
        return self._exchange(self._link().functional_id, payload)

    def _link(self) -> LinkConfig:
        if self._cfg is None:
            raise LinkError("link is not open")
        return self._cfg

    def _exchange(self, can_id: int, payload: bytes) -> list[EcuReply]:
        """Send, then drain the bus. An empty bus stands for the timeout expiring."""
        cfg, car = self._link(), self._car
        car.bus.clear()
        frames = isotp.segment(payload)
        car.send(can_id, frames[0], cfg.functional_id)
        rest = frames[1:]
        inbox: dict[int, isotp.Reassembler] = {}
        replies: list[EcuReply] = []
        waits = 0
        while car.bus:
            rx_id, frame = car.bus.popleft()
            if isotp.is_flow_control(frame):
                for f in rest:
                    car.send(can_id, f, cfg.functional_id)
                rest = []
                continue
            try:
                done, wants_more = inbox.setdefault(rx_id, isotp.Reassembler()).feed(frame)
            except DecodeError:
                continue  # a damaged message ends as a missing reply
            if wants_more:
                car.send(rx_id - 8, isotp.FLOW_CONTROL, cfg.functional_id)
            if done is None:
                continue
            if len(done) == 3 and done[0] == 0x7F and done[2] == 0x78:
                waits += 1
                if waits > MAX_PENDING:
                    raise EcuTimeout("the ECU kept asking for more time")
                continue
            replies.append(EcuReply(rx_id, done))
        return replies
