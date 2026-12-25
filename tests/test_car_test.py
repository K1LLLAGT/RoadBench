"""The guided car test, including its practice mode."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from roadbench.cli import advice

from .test_mongoose import CC

ROOT = Path(__file__).parents[1]


def test_every_cable_problem_has_advice():
    for text in ("The USB device is not a MongoosePro GM II.",
                 "the cable has no power from the car; push it fully into the OBD port",
                 "nothing on the car's network heard the cable; the OBD plug has 0.0 V",
                 "no ECU answered; check the ignition and the connector",
                 "the cable driver stopped; unplug the cable and start again",
                 "The cable driver crashed. Unplug the cable",
                 "No Mongoose cable found. Plug it into the car and this device."):
        assert advice(text)
    assert advice("something else") is None


@pytest.mark.skipif(CC is None or shutil.which("bash") is None, reason="needs bash and cc")
def test_practice_mode_passes_and_leaves_no_evidence():
    before = set((ROOT / "docs/evidence").rglob("*"))
    done = subprocess.run(["bash", str(ROOT / "scripts/car_test.sh"), "practice"], text=True,
                          capture_output=True, timeout=180, env={**os.environ, "PYTHONPATH": ""})
    assert done.returncode == 0, done.stdout + done.stderr
    assert "0 failed" in done.stdout and "FAIL" not in done.stdout
    assert set((ROOT / "docs/evidence").rglob("*")) == before
