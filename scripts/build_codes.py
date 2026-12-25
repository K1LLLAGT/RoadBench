"""Rebuild ui/codes.json from an OBDex checkout: python scripts/build_codes.py /path/to/OBDex

Needs PyYAML. Only the English titles are kept.
"""

import json
import re
import sys
from pathlib import Path

import yaml

out: dict[str, str] = {}
for path in sorted((Path(sys.argv[1]) / "data" / "generic").glob("*.yaml")):
    for item in yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.CSafeLoader):
        if not re.fullmatch(r"[PCBU][0-3][0-9A-F]{3}", item["code"]):
            raise SystemExit(f"bad code {item['code']!r}")
        out[item["code"]] = item["title"]["en"].strip()
target = Path(__file__).parents[1] / "src/roadbench/ui/codes.json"
target.write_text(json.dumps(out, sort_keys=True, separators=(",", ":")), encoding="utf-8")
print(len(out), "codes,", target.stat().st_size, "bytes")
