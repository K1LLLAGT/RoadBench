"""The Mongoose adapter against a stand-in driver. The real cable is only proven by `prove`."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from roadbench.adapters import mongoose
from roadbench.adapters.factory import mongoose as connect_cable
from roadbench.adapters.mongoose import Cable, find_cable
from roadbench.app import App
from roadbench.core.audit import AuditLog
from roadbench.core.errors import LinkError, PolicyDenied
from roadbench.core.guard import ConnectorLease
from roadbench.prove import prove
from roadbench.session import Session

from .helpers import VEHICLES, run

CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
needs_compiler = pytest.mark.skipif(CC is None, reason="no C compiler")


@pytest.fixture(scope="session")
def library(tmp_path_factory):
    out = tmp_path_factory.mktemp("fake") / mongoose.NAME
    subprocess.run([CC, "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror", "-o", out,
                    Path(__file__).with_name("fake_j2534.c")], check=True)
    return out


def session(tmp_path, cable):
    return Session(connect_cable(cable, AuditLog(tmp_path / "a.jsonl"), ConnectorLease()))


def with_session(tmp_path, library, work):
    async def go():
        s = session(tmp_path, Cable(library, None, None))
        await s.open()
        try:
            return await work(s)
        finally:
            await s.close()
    return run(go())


@needs_compiler
@pytest.mark.parametrize("mode", ["", "pending", "pushy"])
def test_report(tmp_path, library, monkeypatch, mode):
    monkeypatch.setenv("FAKE_MODE", mode)
    r = with_session(tmp_path, library, lambda s: s.report())
    assert not r.simulated and r.voltage == 12.64
    assert r.vin == "1RBSA00008S000001"
    assert r.ecus["7E8"].stored == ["P0171"] and r.ecus["7E9"].stored == []
    assert r.ecus["7E8"].live["Coolant temperature"] == "83 C"


@needs_compiler
def test_single_value(tmp_path, library):
    assert with_session(tmp_path, library, lambda s: s.read(0x0C)) == 1726


@needs_compiler
@pytest.mark.parametrize("mode,text", [("novolt", "push it fully"), ("silent", "ignition"),
                                       ("noack", "12.6 V"), ("loose", "0.0 V")])
def test_no_connection(tmp_path, library, monkeypatch, mode, text):
    monkeypatch.setenv("FAKE_MODE", mode)
    with pytest.raises(LinkError, match=text):
        with_session(tmp_path, library, lambda s: s.report())


@needs_compiler
def test_unfinished_reply_is_missing_not_wrong(tmp_path, library, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "lost")
    assert with_session(tmp_path, library, lambda s: s.vin()) is None


@needs_compiler
def test_driver_crash_is_an_error_and_can_be_retried(tmp_path, library, monkeypatch):
    async def go():
        monkeypatch.setenv("FAKE_MODE", "crash")
        s = session(tmp_path, Cable(library, None, None))
        await s.open()
        with pytest.raises(LinkError, match="driver stopped"):
            await s.report()
        with pytest.raises(LinkError):
            await s.voltage()
        await s.close()
        monkeypatch.setenv("FAKE_MODE", "")
        await s.open()
        assert (await s.report()).vin
        await s.close()
    run(go())


@needs_compiler
def test_real_car_cannot_be_cleared(tmp_path, library):
    async def go(s):
        with pytest.raises(PolicyDenied):
            await s.clear_codes(lambda _: True, tmp_path)
    with_session(tmp_path, library, go)


@needs_compiler
def test_driver_process_refuses_writes_by_itself(library):
    """Even a caller that skips the policy cannot send anything but a read."""
    jobs = [{"op": "ask", "id": 0x7E0, "data": "0300", "window": 0.1, "only": None},
            {"op": "open", "library": str(library), "usb_fd": None}]
    jobs += [{"op": "ask", "id": 0x7E0, "data": f"{n:02x}", "window": 0.01, "only": None}
             for n in range(256) if n not in (1, 2, 3, 6, 7, 9, 10)]
    jobs.append({"op": "ask", "id": 0x7E0, "data": "03" * 8, "window": 0.01, "only": None})
    done = subprocess.run(
        [os.sys.executable, "-m", "roadbench.adapters.j2534_worker"], text=True, check=True,
        input="".join(json.dumps(j) + "\n" for j in jobs), capture_output=True, timeout=30)
    answers = [json.loads(x) for x in done.stdout.splitlines()]
    assert len(answers) == len(jobs)
    assert "not open" in answers[0]["error"] and "result" in answers[1]
    assert all("read-only" in a["error"] for a in answers[2:])
    assert "chatter" in done.stderr  # the driver's own output stays out of the answers


@needs_compiler
def test_app_recognises_the_car_by_vin(tmp_path, library, monkeypatch):
    monkeypatch.setenv("ROADBENCH_MONGOOSE_LIB", str(library))
    monkeypatch.setenv("MONGOOSE_PORT", "/dev/fake")
    (tmp_path / "vehicles").mkdir()
    shutil.copy(VEHICLES["example"], tmp_path / "vehicles")

    async def go():
        app = App(tmp_path)
        state = await app.connect("mongoose")
        assert state["vehicle"] == "Example car" and not state["simulated"]
        assert (await app.live([0x0C]))["values"] == {0x0D: 0, 0x0C: 1726}
        assert not (await app.disconnect())["connected"]
    run(go())


@needs_compiler
@pytest.mark.parametrize("mode,count,code", [("", 100, 0), ("", 3, 1), ("lost", 2, 1)])
def test_prove(tmp_path, library, monkeypatch, mode, count, code):
    monkeypatch.setenv("FAKE_MODE", mode)
    assert prove(tmp_path, Cable(library, None, None), count) == code
    text = next((tmp_path / "docs/evidence/phase1").iterdir()).read_text()
    assert "1RBSA00008S000001" not in text and json.loads(text)["attempts"] == count


def test_problems_are_explained(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("MONGOOSE_PORT", raising=False)
    monkeypatch.delenv("ROADBENCH_MONGOOSE_LIB", raising=False)
    assert "make install" in find_cable(tmp_path).problem
    lib = tmp_path / ".passthru" / mongoose.NAME
    lib.parent.mkdir()
    lib.touch()
    monkeypatch.setenv("PREFIX", "/data/data/com.termux/files/usr")
    assert "android_cable.sh" in find_cable(tmp_path).problem
    for ids, ok in ((b"\xe1\x18\x07\x01", True), (b"\xe1\x18\x04\x01", False)):
        device = tmp_path / "device"
        device.write_bytes(bytes(8) + ids + bytes(6))
        fd = os.open(device, os.O_RDONLY)
        assert (find_cable(tmp_path, fd).problem is None) is ok
        mongoose._unsafe_fds.add(fd)
        assert "crashed" in find_cable(tmp_path, fd).problem
        mongoose._unsafe_fds.discard(fd)
        os.close(fd)
