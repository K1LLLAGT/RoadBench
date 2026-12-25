"""The core service behind the touch screen: one connection, one request at a time."""

import asyncio
import csv
import os
import secrets
import subprocess
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from roadbench import profiles
from roadbench.adapters import factory
from roadbench.adapters.canboard import SocketCan, find_board
from roadbench.adapters.detect import SerialAdapter, find_adapter
from roadbench.adapters.mongoose import Cable
from roadbench.adapters.simulated import Faults, SimulatedVehicle, load_vehicle
from roadbench.core.audit import AuditLog
from roadbench.core.errors import LinkError, NotSupported, PolicyDenied
from roadbench.core.guard import ConnectorLease
from roadbench.power import published
from roadbench.protocols import obd2
from roadbench.session import LOW_VOLTAGE, Report, Session, save

FAULTS = {
    "none": Faults(), "slow": Faults(pending=3), "silent": Faults(silent=True),
    "unplugged": Faults(unplugged=True), "lost-frame": Faults(lose_frame=1),
    "low-voltage": Faults(voltage=10.4), "driving": Faults(speed=48),
}
CONFIRM_SECONDS = 60
SPEED = 0x0D
MOVING_KMH = 8  # about 5 mph


class App:
    def __init__(self, root: Path, usb_fd: int | None = None) -> None:
        self._root = root
        self._usb_fd = usb_fd
        self._audit = AuditLog(root / "audit" / "audit.jsonl")
        self._lease = ConnectorLease()
        self._lock = asyncio.Lock()
        self._session: Session | None = None
        self._report: Report | None = None
        self._vehicle = ""
        self._supported: set[int] = set()
        self._confirm: tuple[str, float] | None = None
        self._recording: Path | None = None
        self._started = 0.0

    def vehicles(self) -> dict[str, Path]:
        folder = self._root / "vehicles"
        return {p.stem: p for p in (*sorted(folder.glob("local/*.toml")),
                                    *sorted(folder.glob("*.toml")))}

    def cable(self) -> Cable | SerialAdapter:
        return find_adapter(self._root, self._usb_fd)

    async def state(self) -> dict[str, Any]:
        names = {k: load_vehicle(p).name for k, p in self.vehicles().items()}
        return {
            "connected": self._session is not None, "vehicle": self._vehicle,
            "simulated": self._session is None or self._session.simulated,
            "problems": {"simulated": None, "cable": self.cable().problem,
                         "can": find_board().problem},
            "power": published(), "device": "ROADBENCH_DEVICE" in os.environ,
            "vehicles": names, "faults": list(FAULTS), "report": self._view(self._report),
            "pids": self._pids(), "recording": self._recording and self._recording.name,
            "can_clear": self._can_clear(), "low_voltage": LOW_VOLTAGE, "moving_kmh": MOVING_KMH,
        }

    def _can_clear(self) -> bool:
        if self._session is None or self._report is None:
            return False
        return self._session.simulated or (self._report.vin is not None and profiles.is_proved(
            self._root, self._report.vin, self._session.adapter))

    def _pids(self) -> list[dict[str, Any]]:
        return [{"pid": p.pid, "name": p.name, "unit": p.unit} for p in obd2.PIDS.values()
                if p.pid in self._supported]

    @staticmethod
    def _view(report: Report | None) -> dict[str, Any] | None:
        return None if report is None else asdict(report)

    async def connect(self, link: str, vehicle: str = "", fault: str = "none") -> dict[str, Any]:
        async with self._lock:
            await self._close()
            if link == "cable":
                guarded = factory.adapter(self.cable(), self._audit, self._lease)
            elif link == "can":
                board = find_board()
                if board.interface is None or board.problem:
                    raise LinkError(board.problem or "no CAN board")
                guarded = factory.can_board(SocketCan(board.interface), self._audit, self._lease)
            elif link == "simulated":
                path = self.vehicles().get(vehicle)
                if path is None or fault not in FAULTS:
                    raise NotSupported("unknown vehicle or test condition")
                car = SimulatedVehicle(load_vehicle(path), FAULTS[fault])
                guarded = factory.simulated(car, self._audit, self._lease)
            else:
                raise NotSupported("unknown connection")
            session = Session(guarded)
            await session.open()
            try:
                self._report = await session.report()
                found = await session.supported()
                self._supported = found[obd2.pick_engine(found)]
                profiles.learn(self._root, self._report)
            except BaseException:
                await session.close()
                self._report = None
                raise
            self._session, self._vehicle = session, self._name(self._report)
        return await self.state()

    def _name(self, report: Report) -> str:
        """Recognise a car by its VIN."""
        for path in self.vehicles().values():
            spec = load_vehicle(path)
            if spec.vin == report.vin:
                return spec.name
        return report.identity.label if report.identity else "Unknown car"

    async def disconnect(self) -> dict[str, Any]:
        async with self._lock:
            await self._close()
        return await self.state()

    async def _close(self) -> None:
        self._confirm = self._recording = self._report = None
        self._vehicle, self._supported = "", set()
        if self._session is not None:
            session, self._session = self._session, None
            await session.close()

    def _open(self) -> Session:
        if self._session is None:
            raise LinkError("not connected to a vehicle")
        return self._session

    async def scan(self) -> dict[str, Any]:
        async with self._lock:
            self._report = await self._open().report()
        return await self.state()

    async def live(self, pids: list[int]) -> dict[str, Any]:
        """Read some values. Vehicle speed is always included, for the moving lockout."""
        wanted = [p for p in dict.fromkeys([SPEED, *pids]) if p in self._supported]
        async with self._lock:
            session = self._open()
            volts = await session.voltage()
            found = {p: await session.read(p) for p in wanted}
            if self._recording is not None:
                self._write_row(self._recording, volts, found)
        return {"voltage": volts, "values": found, "recording": self._recording is not None,
                "power": published()}

    def _write_row(self, path: Path, volts: float | None, found: dict[int, float]) -> None:
        with path.open("a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([f"{time.monotonic() - self._started:.3f}", volts,
                                    *(found.get(p["pid"], "") for p in self._pids())])

    async def record(self, on: bool) -> dict[str, Any]:
        async with self._lock:
            self._open()
            self._recording = None
            if on:
                folder = self._root / "recordings"
                folder.mkdir(exist_ok=True)
                path = folder / f"live-{datetime.now(UTC):%Y%m%dT%H%M%S%f}Z.csv"
                heads = [f"{p['name']} ({p['unit']})" for p in self._pids()]
                with path.open("w", newline="", encoding="utf-8") as f:
                    csv.writer(f).writerow(["Seconds", "Battery (V)", *heads])
                self._started, self._recording = time.monotonic(), path
        return {"recording": self._recording and self._recording.name}

    async def prepare_clear(self) -> dict[str, Any]:
        """First of two steps. The answer is only good for one minute and one use."""
        self._open()
        token = secrets.token_hex(16)
        self._confirm = (token, time.monotonic() + CONFIRM_SECONDS)
        return {"confirm": token}

    async def clear(self, confirm: str) -> dict[str, Any]:
        expected, self._confirm = self._confirm, None
        if (expected is None or not secrets.compare_digest(expected[0], confirm)
                or time.monotonic() > expected[1]):
            raise PolicyDenied("the confirmation expired; start again")
        async with self._lock:
            session = self._open()
            await session.clear_codes(lambda _: True, self._root / "reports",
                                      lambda vin, name: profiles.is_proved(self._root, vin, name))
            self._report = await session.report()
        return await self.state()

    async def power_off(self) -> dict[str, Any]:
        """Only on the assembled handheld, and only after the car is released."""
        if "ROADBENCH_DEVICE" not in os.environ:
            raise NotSupported("this only works on the handheld")
        async with self._lock:
            await self._close()
        done = await asyncio.to_thread(subprocess.run, ["sudo", "-n", "systemctl", "poweroff"],
                                       capture_output=True, timeout=20)
        if done.returncode:
            raise NotSupported("power-off was refused; use the power button")
        return {}

    async def save_report(self) -> dict[str, Any]:
        if self._report is None:
            raise LinkError("nothing has been scanned yet")
        return {"name": save(self._report, self._root / "reports").name}

    async def saved(self) -> dict[str, Any]:
        reports = sorted((self._root / "reports").glob("report-*.json"), reverse=True)
        live = sorted((self._root / "recordings").glob("live-*.csv"), reverse=True)
        return {"files": [{"name": p.name, "bytes": p.stat().st_size, "saved": p.stat().st_mtime}
                          for p in (*reports, *live)]}


