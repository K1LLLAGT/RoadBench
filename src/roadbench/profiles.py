"""What RoadBench has learned about each car, one private file per VIN."""

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from roadbench.core import vin as vinlib
from roadbench.session import Report


def _path(root: Path, vin: str) -> Path:
    if not vinlib.is_well_formed(vin):
        raise ValueError("not a VIN")
    return root / "vehicles" / "local" / "profiles" / f"{vin}.json"


def load(root: Path, vin: str) -> dict[str, Any]:
    path = _path(root, vin)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _write(root: Path, vin: str, data: dict[str, Any]) -> Path:
    path = _path(root, vin)
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".new")
    fresh.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    fresh.replace(path)
    return path


def learn(root: Path, report: Report) -> Path | None:
    """Remember a real car. Returns None when the car gave no usable VIN."""
    if report.simulated or report.vin is None or not vinlib.is_well_formed(report.vin):
        return None
    data = load(root, report.vin)
    data |= {"vin": report.vin, "identity": report.identity and asdict(report.identity),
             "protocol": report.protocol, "last_seen": report.utc,
             "first_seen": data.get("first_seen", report.utc),
             "modules": {k: {"name": e.name, "calibrations": e.calibrations,
                             "checksums": e.checksums, "pids": e.pids}
                         for k, e in report.ecus.items()}}
    return _write(root, report.vin, data)


def mark_proved(root: Path, vin: str, adapter: str) -> None:
    data = load(root, vin)
    data.setdefault("vin", vin)
    data.setdefault("proved", {})[adapter] = datetime.now(UTC).isoformat(timespec="seconds")
    _write(root, vin, data)


def is_proved(root: Path, vin: str, adapter: str) -> bool:
    return vinlib.is_well_formed(vin) and adapter in load(root, vin).get("proved", {})
