import asyncio
from pathlib import Path

from roadbench.adapters import factory
from roadbench.adapters.simulated import Faults, SimulatedVehicle, load_vehicle
from roadbench.cli import vehicle_files
from roadbench.core.audit import AuditLog
from roadbench.core.guard import ConnectorLease, GuardedTransport

VEHICLES = vehicle_files()  # includes vehicles/local when present


def make(tmp_path: Path, name: str = "example", **faults) -> tuple[SimulatedVehicle,
                                                                 GuardedTransport]:
    car = SimulatedVehicle(load_vehicle(VEHICLES[name]), Faults(**faults), clock=lambda: 0.0)
    return car, factory.simulated(car, AuditLog(tmp_path / "audit.jsonl"), ConnectorLease())


def sent_by_tester(car: SimulatedVehicle) -> list[bytes]:
    """Everything the tester transmitted except flow control."""
    return [f for who, _, f in car.log if who == "tester" and f[0] >> 4 != 3]


run = asyncio.run
