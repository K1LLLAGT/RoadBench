"""The 100-reading test: does this cable read this car reliably?"""

import asyncio
import json
import os
import platform
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from roadbench import profiles
from roadbench.adapters import factory
from roadbench.adapters.detect import SerialAdapter
from roadbench.adapters.mongoose import Cable
from roadbench.core import vin as vinlib
from roadbench.core.audit import AuditLog
from roadbench.core.errors import RoadbenchError
from roadbench.core.guard import ConnectorLease
from roadbench.session import Session


async def _attempts(root: Path, cable: Cable | SerialAdapter, count: int
                    ) -> tuple[list[dict[str, Any]], str]:
    link = factory.adapter(cable, AuditLog(root / "audit" / "audit.jsonl"), ConnectorLease())
    session = Session(link)
    await session.open()
    rows: list[dict[str, Any]] = []
    try:
        for n in range(1, count + 1):
            start = time.monotonic()
            row: dict[str, Any] = {"n": n}
            try:
                row["volts"] = await session.voltage()
                row["vin"] = await session.vin()
                row["codes"] = await session.stored()
                row["ok"] = bool(row["vin"] and row["codes"])
            except RoadbenchError as e:
                row |= {"ok": False, "error": str(e)}
            row["seconds"] = round(time.monotonic() - start, 3)
            rows.append(row)
            print(f"\r{n} of {count}, {sum(r['ok'] for r in rows)} good", end="", flush=True)
    finally:
        print()
        name = session.adapter
        await session.close()
    return rows, name


def prove(root: Path, cable: Cable | SerialAdapter, count: int) -> int:
    rows, adapter = asyncio.run(_attempts(root, cable, count))
    vins = {r["vin"] for r in rows if r.get("vin")}
    passed = all(r["ok"] for r in rows) and len(vins) == 1 and count >= 100
    if passed and not os.environ.get("ROADBENCH_PRACTICE") and vinlib.is_well_formed(min(vins)):
        profiles.mark_proved(root, min(vins), adapter)
    for r in rows:
        if r.get("vin"):
            r["vin"] = vinlib.mask(r["vin"])
    practice = os.environ.get("ROADBENCH_PRACTICE")  # a folder; never mixed with real evidence
    folder = Path(practice) if practice else root / "docs/evidence/phase1"
    folder.mkdir(parents=True, exist_ok=True)
    kind = "mongoose" if isinstance(cable, Cable) else "obdlink"
    path = folder / f"{kind}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps({
        "practice": bool(practice), "adapter": adapter, "machine": platform.machine(),
        "system": platform.release(), "passed": passed,
        "good": sum(r["ok"] for r in rows), "attempts": count, "same_vin_every_time":
        len(vins) == 1, "rows": rows}, indent=1) + "\n", encoding="utf-8")
    print(f"{'PASSED' if passed else 'NOT PASSED'}. Details, VIN masked: {path}")
    if len(vins) > 1:
        print("The VIN changed between readings, so the data cannot be trusted.")
    if count < 100:
        print("The gate needs 100 readings.")
    return 0 if passed else 1
