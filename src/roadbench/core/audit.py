"""Append-only log of every request above the read tier, allowed or denied."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path


class AuditLog:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, *, dialect: str, payload: bytes, outcome: str, detail: str) -> None:
        """Write and sync one line. An error here must stop the request."""
        line = json.dumps({
            "utc": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "dialect": dialect,
            "service": payload[:1].hex(),
            "length": len(payload),
            "outcome": outcome,
            "detail": detail,
        })
        with self._path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())
