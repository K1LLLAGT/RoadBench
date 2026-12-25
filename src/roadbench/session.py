"""One diagnostic visit to a vehicle, using generic OBD-II."""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from roadbench.core import vin as vinlib
from roadbench.core.errors import DecodeError, LinkError, NegativeResponse, PolicyDenied
from roadbench.core.guard import GuardedTransport
from roadbench.core.identify import Identity, identify
from roadbench.core.transport import Dialect, LinkConfig
from roadbench.protocols import obd2

LOW_VOLTAGE = 11.0
OBD_CAN = LinkConfig(Dialect.OBD2, tx_id=0x7E0, rx_id=0x7E8)


@dataclass
class EcuReport:
    name: str | None = None
    # None means the module did not answer. It must never be shown as "no codes".
    stored: list[str] | None = None
    pending: list[str] | None = None
    permanent: list[str] | None = None
    readiness: obd2.Readiness | None = None
    freeze_code: str | None = None
    live: dict[str, str] = field(default_factory=dict)
    calibrations: list[str] = field(default_factory=list)  # software versions
    checksums: list[str] = field(default_factory=list)
    pids: list[int] = field(default_factory=list)


@dataclass
class Report:
    utc: str
    simulated: bool
    voltage: float | None
    vin: str | None
    vin_check_digit_ok: bool | None
    ecus: dict[str, EcuReport]
    adapter: str = ""
    protocol: str | None = None
    identity: Identity | None = None


class Session:
    def __init__(self, link: GuardedTransport) -> None:
        self._link = link

    @property
    def simulated(self) -> bool:
        return self._link.caps.simulated

    @property
    def adapter(self) -> str:
        return self._link.caps.name

    async def open(self) -> None:
        await self._link.open(OBD_CAN)

    async def close(self) -> None:
        await self._link.close()

    async def _all(self, service: int, *args: int) -> dict[int, bytes]:
        replies = await self._link.functional(bytes((service, *args)))
        return {r.rx_id: obd2.expect(r.payload, service, *args) for r in replies}

    async def supported(self) -> dict[int, set[int]]:
        """PIDs offered by each ECU."""
        found: dict[int, set[int]] = {}
        for base in range(0, 0x100, 0x20):
            for ecu, raw in (await self._all(0x01, base)).items():
                found.setdefault(ecu, set()).update(obd2.decode_bitmap(base, raw))
            if not any(base + 0x20 in pids for pids in found.values()):
                break
        return found

    async def vin(self) -> str | None:
        for body in (await self._all(0x09, 0x02)).values():
            return obd2.decode_text(body)
        return None

    async def voltage(self) -> float | None:
        return await self._link.battery_voltage()

    async def live(self, pid: int) -> dict[int, float]:
        item = obd2.PIDS[pid]
        return {ecu: item.decode(raw) for ecu, raw in (await self._all(0x01, pid)).items()}

    async def stored(self) -> dict[int, list[str]]:
        return {ecu: obd2.decode_dtc_list(body) for ecu, body in (await self._all(0x03)).items()}

    async def read(self, pid: int) -> float:
        """Read one value from the engine only. Much quicker than asking every module."""
        reply = await self._link.request(bytes((0x01, pid)), timeout=0.5)
        return obd2.PIDS[pid].decode(obd2.expect(reply, 0x01, pid))

    async def report(self) -> Report:
        """Read everything. Sends only read-tier requests."""
        volts = await self._link.battery_voltage()
        supported = await self.supported()
        if not supported:
            raise LinkError("no ECU answered; check the ignition and the connector")
        ecus = {ecu: EcuReport(pids=sorted(pids)) for ecu, pids in supported.items()}

        for service, name in ((0x03, "stored"), (0x07, "pending"), (0x0A, "permanent")):
            for ecu, body in (await self._all(service)).items():
                setattr(ecus.setdefault(ecu, EcuReport()), name, obd2.decode_dtc_list(body))
        for ecu, body in (await self._all(0x09, 0x0A)).items():
            ecus.setdefault(ecu, EcuReport()).name = obd2.decode_text(body)
        for ecu, raw in (await self._all(0x01, 0x01)).items():
            ecus.setdefault(ecu, EcuReport()).readiness = obd2.decode_readiness(raw)
        for ecu, raw in (await self._all(0x02, 0x02, 0x00)).items():
            if raw != b"\0\0":  # zero means no freeze frame
                ecus.setdefault(ecu, EcuReport()).freeze_code = obd2.decode_dtc(raw)
        for pid in sorted(set().union(*supported.values()) & obd2.PIDS.keys()):
            item = obd2.PIDS[pid]
            for ecu, value in (await self.live(pid)).items():
                ecus.setdefault(ecu, EcuReport()).live[item.name] = f"{value:.4g} {item.unit}"

        for number, size, name in ((0x04, 16, "calibrations"), (0x06, 4, "checksums")):
            for ecu, values in (await self._items(number, size)).items():
                texts = [v.hex().upper() if size == 4 else
                         v.strip(b"\0 ").decode("ascii", "replace") for v in values]
                setattr(ecus.setdefault(ecu, EcuReport()), name, texts)

        vin = await self.vin()
        caps = self._link.caps
        return Report(datetime.now(UTC).isoformat(timespec="seconds"), self._link.caps.simulated,
                      volts, vin, None if vin is None else vinlib.check_digit_ok(vin),
                      {f"{k:02X}": v for k, v in sorted(ecus.items())},
                      caps.name, caps.protocol, identify(vin))

    async def _items(self, item: int, size: int) -> dict[int, list[bytes]]:
        """An optional service 09 list. Modules that refuse it or garble it are left out."""
        found = {}
        for r in await self._link.functional(bytes((0x09, item))):
            try:
                found[r.rx_id] = obd2.decode_items(obd2.expect(r.payload, 0x09, item), size)
            except (DecodeError, NegativeResponse):
                continue
        return found

    async def clear_codes(self, ask: Callable[[str], bool], reports: Path,
                          proved: Callable[[str, str], bool] = lambda vin, adapter: False
                          ) -> Path:
        """Save a report, ask the operator, then clear. Returns the saved report's path."""
        real = not self._link.caps.simulated
        if real and not self._link.caps.can_clear:
            raise PolicyDenied("this cable only reads; clearing real cars needs the OBDLink")
        before = await self.report()
        if real and (before.vin is None or not proved(before.vin, self.adapter)):
            raise PolicyDenied("clearing codes on a real car stays off until this car and cable "
                               "have passed the 100-reading test (prove)")
        if real and await self.read(0x0C) != 0:
            raise PolicyDenied("the engine is running; turn it off, then the ignition back on")
        if before.voltage is None or before.voltage < LOW_VOLTAGE:
            raise PolicyDenied("vehicle voltage is low or unknown; staying read-only")
        if any(e.stored is None for e in before.ecus.values()):
            raise PolicyDenied("a module did not report its codes; nothing was cleared")
        path = save(before, reports)
        if not ask("Clearing codes also resets the readiness monitors. The car may fail an "
                   "emissions test until they finish again. Clear now?"):
            raise PolicyDenied("operator said no")
        payload = b"\x04"
        replies = await self._link.functional(payload, grant=self._link.confirm(payload))
        if not replies:
            raise LinkError("no ECU confirmed the clear")
        for r in replies:
            obd2.expect(r.payload, 0x04)
        return path


def save(report: Report, folder: Path, *, full_vin: bool = False) -> Path:
    """Write a JSON report. The VIN is masked unless full_vin is set."""
    data = asdict(report)
    if report.vin and not full_vin:
        data["vin"] = vinlib.mask(report.vin)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"report-{datetime.now(UTC):%Y%m%dT%H%M%S%f}Z.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path
