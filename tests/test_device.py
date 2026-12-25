"""The handheld's own parts: battery board, CAN board and installer. No hardware used."""

import getpass
import json
import os
import shutil
import subprocess
import time
from collections import deque
from pathlib import Path

import pytest

from roadbench import power
from roadbench.adapters import factory
from roadbench.adapters.canboard import BusError, find_board
from roadbench.adapters.simulated import Faults, SimulatedVehicle, load_vehicle
from roadbench.adapters.ups import CUT_POWER, read_battery
from roadbench.core.audit import AuditLog
from roadbench.core.errors import LinkError
from roadbench.core.guard import ConnectorLease
from roadbench.session import Session

from .helpers import VEHICLES, run

ROOT = Path(__file__).parents[1]


class FakeUps:
    def __init__(self, percent=80, cell=3900, plugged=False, ok=True):
        self.percent, self.cell, self.plugged, self.ok = percent, cell, plugged, ok
        self.written, self.broken = [], False

    def read(self, register, size):
        if self.broken:
            raise OSError("gone")
        if register == 0x02:
            return bytes((0x20 if self.plugged else 0, 0x03 if self.ok else 0))
        words = {0x20: [self.cell * 4, 900 if self.plugged else 65536 - 1500, self.percent,
                        4000, 160, 0], 0x30: [self.cell] * 4}[register]
        return b"".join(w.to_bytes(2, "little") for w in words)[:size]

    def write(self, register, value):
        self.written.append((register, value))


def test_battery_values():
    b = read_battery(FakeUps())
    assert (b.percent, b.volts, b.lowest_cell, b.milliamps, b.plugged_in, b.minutes_left) == (
        80, 15.6, 3.9, -1500, False, 160)
    assert read_battery(FakeUps(plugged=True)).minutes_left is None


@pytest.mark.parametrize("bad", [{"percent": 255}, {"cell": 0}, {"cell": 9000}, {"ok": False}])
def test_impossible_battery_values_are_ignored(tmp_path, bad):
    board = FakeUps(**{"percent": 1, **bad})
    assert read_battery(board) is None
    watcher = power.Watcher(board, tmp_path / "level.json")
    assert not any(watcher.step() for _ in range(10))


def test_shutdown_needs_three_low_reads_in_a_row(tmp_path):
    board = FakeUps(percent=9)
    watcher = power.Watcher(board, tmp_path / "level.json")
    assert [watcher.step(), watcher.step()] == [False, False]
    board.percent = 11
    assert not watcher.step()
    board.percent = 9
    assert [watcher.step() for _ in range(3)] == [False, False, True]


@pytest.mark.parametrize("board", [FakeUps(percent=2, plugged=True), FakeUps(percent=50)])
def test_no_shutdown_when_charging_or_fine(tmp_path, board):
    watcher = power.Watcher(board, tmp_path / "level.json")
    assert not any(watcher.step() for _ in range(5))


def test_one_weak_cell_is_enough(tmp_path):
    watcher = power.Watcher(FakeUps(percent=50, cell=3050), tmp_path / "level.json")
    assert [watcher.step() for _ in range(3)][-1]


def test_unreadable_board_never_shuts_down(tmp_path):
    board = FakeUps()
    board.broken = True
    watcher = power.Watcher(board, tmp_path / "level.json")
    assert not any(watcher.step() for _ in range(5))
    assert power.published(tmp_path / "level.json") is None


def test_published_level_expires(tmp_path):
    path = tmp_path / "level.json"
    power.Watcher(FakeUps(), path).step()
    assert power.published(path)["percent"] == 80
    path.write_text(json.dumps(json.loads(path.read_text()) | {"at": time.time() - 120}))
    assert power.published(path) is None
    path.write_text("[]")
    assert power.published(path) is None


def test_power_is_only_cut_on_battery():
    board, charging = FakeUps(), FakeUps(plugged=True)
    assert power.cut(board) and board.written == [CUT_POWER]
    assert not power.cut(charging) and charging.written == []


class FakeCan:
    """Joins the CAN board code to the simulated car."""

    def __init__(self, car, noisy=False, chatter=()):
        self.car, self.noisy = car, noisy
        self.modes, self.sent, self.extra = [], [], deque(chatter)

    def listen_only(self, on):
        self.modes.append(on)

    def send(self, can_id, data):
        assert self.modes[-1] is False, "talked while it should only listen"
        self.sent.append((can_id, data))
        self.car.send(can_id, data, 0x7DF)

    def receive(self, seconds):
        if self.modes[-1] and self.noisy:
            raise BusError("damaged")
        if self.extra:
            return self.extra.popleft()
        if self.car.bus:
            return self.car.bus.popleft()
        time.sleep(min(seconds, 0.02))
        return None

    def close(self):
        pass


def can_session(tmp_path, bus):
    return Session(factory.can_board(bus, AuditLog(tmp_path / "a"), ConnectorLease()))


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("roadbench.adapters.canboard.LISTEN_SECONDS", 0.05)


def simulated(**faults):
    return SimulatedVehicle(load_vehicle(VEHICLES["example"]), Faults(**faults), lambda: 0.0)


@pytest.mark.parametrize("faults", [{}, {"pending": 3}])
def test_can_board_reads_a_car(tmp_path, faults):
    traffic = [(0x123, b"\1\2"), (0x7E8, b""), (0x7E8, b"\x25junk123")]
    bus = FakeCan(simulated(**faults), chatter=traffic)

    async def go():
        s = can_session(tmp_path, bus)
        await s.open()
        r = await s.report()
        assert await s.read(0x05) == 20
        await s.close()
        return r
    r = run(go())
    assert r.vin and r.voltage is None and not r.simulated
    assert r.ecus["7E8"].stored == ["P0171", "P0300", "P0420"]
    assert bus.modes == [True, False, True]  # listens first, and again afterwards


def test_can_board_stays_silent_on_a_bus_it_cannot_read(tmp_path):
    bus = FakeCan(simulated(), noisy=True)
    with pytest.raises(LinkError, match="stayed silent"):
        run(can_session(tmp_path, bus).open())
    assert bus.sent == [] and bus.modes == [True]


def test_can_board_lost_frame_is_no_reply(tmp_path):
    async def go():
        s = can_session(tmp_path, FakeCan(simulated(lose_frame=1)))
        await s.open()
        return await s.vin()
    assert run(go()) is None


def test_can_board_refuses_writes_by_itself(tmp_path):
    from roadbench.adapters.canboard import CanBoardTransport
    from roadbench.session import OBD_CAN
    bus = FakeCan(simulated())
    link = CanBoardTransport(bus)

    async def go():
        await link.open(OBD_CAN)
        for service in set(range(256)) - {1, 2, 3, 6, 7, 9, 10}:
            with pytest.raises(LinkError, match="read-only"):
                await link.functional(bytes((service,)), window=0.01)
    run(go())
    assert bus.sent == []


def test_can_board_is_found_by_its_wiring(tmp_path):
    for name, port in (("can0", "spi1.0"), ("can1", "spi0.0")):  # swapped, as can happen
        (tmp_path / "devices" / port).mkdir(parents=True)
        (tmp_path / "net" / name).mkdir(parents=True)
        (tmp_path / "net" / name / "device").symlink_to(tmp_path / "devices" / port)
    helper = tmp_path / "helper"
    assert "install.sh" in find_board(tmp_path / "net", helper).problem
    helper.touch()
    assert find_board(tmp_path / "net", helper) .interface == "can1"
    assert find_board(tmp_path / "none", helper).problem


def install(tmp_path, *options):
    done = subprocess.run(["bash", str(ROOT / "system/install.sh"), *options], text=True,
                          capture_output=True, timeout=60,
                          env={**os.environ, "DESTDIR": str(tmp_path),
                               "ROADBENCH_USER": getpass.getuser()})
    assert done.returncode == 0, done.stdout + done.stderr


STOCK = "dtparam=audio=on\n#dtparam=i2c_arm=on\ndtoverlay=vc4-kms-v3d\n\n[cm5]\ndtoverlay=dwc2\n"


@pytest.fixture
def pi(tmp_path):
    config = tmp_path / "boot/firmware/config.txt"
    config.parent.mkdir(parents=True)
    config.write_text(STOCK)
    return tmp_path


@pytest.mark.skipif(shutil.which("bash") is None or "com.termux" in os.environ.get("PREFIX", ""),
                    reason="needs a normal Linux system")
def test_installer(pi):
    install(pi)
    config = pi / "boot/firmware/config.txt"
    text = config.read_text()
    assert text.count("dtoverlay=vc4-kms-v3d") == 1
    assert "7_0_inch_c" in text and "mcp251xfd" not in text and "usb_max_current" not in text
    assert not (pi / "etc/systemd/system/roadbench-power.service").exists()

    install(pi, "--with-ups", "--with-can")
    text = config.read_text()
    install(pi, "--with-ups", "--with-can")
    assert config.read_text() == text, "running it again must change nothing"
    assert text.count("7_0_inch_c") == 1 and text.count("mcp251xfd") == 2
    assert "\ndtparam=i2c_arm=on\n" in text and "usb_max_current_enable=1" in text
    assert text.index("[cm5]") < text.index("[all]") < text.index("7_0_inch_c")
    assert (pi / "boot/firmware/config.txt.before-roadbench").read_text() == STOCK
    unit = (pi / "etc/systemd/system/roadbench.service").read_text()
    assert f"User={getpass.getuser()}" in unit
    rules = (pi / "etc/sudoers.d/roadbench").read_text()
    assert "NOPASSWD: ALL" not in rules and "*" not in rules
    for script in ("usr/local/bin/roadbench-screen", "usr/local/sbin/roadbench-can",
                   "usr/lib/systemd/system-shutdown/roadbench"):
        subprocess.run(["sh", "-n", str(pi / script)], check=True)
    if shutil.which("systemd-analyze"):
        for name in ("roadbench", "roadbench-power"):
            subprocess.run(["systemd-analyze", "verify",
                            str(pi / f"etc/systemd/system/{name}.service")], check=False)

    # An installed car survives an update, and removal puts the boot file back.
    mine = pi / "var/lib/roadbench/vehicles/example.toml"
    mine.write_text(mine.read_text() + "# mine\n")
    install(pi)
    assert mine.read_text().endswith("# mine\n")
    install(pi, "--uninstall")
    assert config.read_text().strip() == STOCK.strip()
    assert not (pi / "opt/roadbench").exists() and mine.exists()


@pytest.mark.skipif("com.termux" in os.environ.get("PREFIX", ""), reason="needs normal Linux")
def test_installed_app_starts_from_its_own_folders(pi):
    install(pi)
    url = pi / "url"
    app = subprocess.Popen(
        ["python3", "-m", "roadbench", "ui", "--port", "0", "--url-file", str(url)],
        env={**os.environ, "PYTHONPATH": str(pi / "opt/roadbench/src"),
             "ROADBENCH_HOME": str(pi / "var/lib/roadbench")}, stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if url.exists():
                break
            time.sleep(0.1)
        assert url.read_text().startswith("http://127.0.0.1:")
        assert url.stat().st_mode & 0o777 == 0o600
    finally:
        app.terminate()
        assert app.wait(15) == 0
