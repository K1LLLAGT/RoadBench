"""The OBDLink SX against a stand-in. Real hardware is only proven by `prove`."""

import json
import os
import pty
import struct
import threading
import tty

import pytest

from roadbench import profiles
from roadbench.adapters import detect, factory, serialport
from roadbench.adapters.detect import SerialAdapter, find_adapter
from roadbench.adapters.mongoose import Cable
from roadbench.adapters.obdlink import BUSES, join_old
from roadbench.app import App
from roadbench.core import vin as vinlib
from roadbench.core.audit import AuditLog
from roadbench.core.errors import LinkError, PolicyDenied
from roadbench.core.guard import ConnectorLease
from roadbench.core.identify import MAKES, identify
from roadbench.prove import prove
from roadbench.session import Session

from .fake_elm import CODES, VIN, FakeElm
from .helpers import run


def with_car(tmp_path, car, work):
    async def go():
        link = factory.adapter(SerialAdapter(lambda: car), AuditLog(tmp_path / "a.jsonl"),
                               ConnectorLease())
        s = Session(link)
        await s.open()
        try:
            return await work(s)
        finally:
            await s.close()
    return run(go())


@pytest.mark.parametrize("number", BUSES)
def test_every_kind_of_car_reads_the_same(tmp_path, number):
    car = FakeElm(number)
    r = with_car(tmp_path, car, lambda s: s.report())
    [(_, ecu)] = r.ecus.items()
    assert r.vin == VIN.decode() and r.protocol == BUSES[number].name
    assert ecu.stored == CODES and ecu.pending == [] and ecu.permanent is None
    assert ecu.live["Coolant temperature"] == "83 C" and ecu.readiness.warning_light
    assert ecu.calibrations == ["37805-RAD-A560"] and ecu.checksums == ["1791BC82"]
    assert r.adapter == "OBDLink SX r4.2" and r.voltage == 12.4 and not r.simulated
    assert r.identity.label == "2003 Honda" and r.identity.region == "North America"
    assert car.closed and car.sent[-1] == "ATPC"


@pytest.mark.parametrize("number", ["2", "4", "6", "7"])
@pytest.mark.parametrize("lose", [1, 2])
def test_a_lost_message_means_no_vin_not_a_wrong_one(tmp_path, number, lose):
    assert with_car(tmp_path, FakeElm(number, lose=lose), lambda s: s.vin()) is None


def test_lost_last_message_of_an_old_car(tmp_path):
    assert with_car(tmp_path, FakeElm("3", lose=4), lambda s: s.vin()) is None


@pytest.mark.parametrize("car,text", [
    (FakeElm(volts="0.0"), "0.0 V"), (FakeElm(silent=True), "no ECU answered")])
def test_problems_are_explained(tmp_path, car, text):
    with pytest.raises(LinkError, match=text):
        with_car(tmp_path, car, lambda s: s.report())
    assert car.closed


def test_dead_adapter(tmp_path, monkeypatch):
    clock = iter(range(0, 10000, 5))
    monkeypatch.setattr("roadbench.adapters.obdlink.time.monotonic", lambda: next(clock))
    with pytest.raises(LinkError, match="did not answer"):
        with_car(tmp_path, FakeElm(dead=True), lambda s: s.report())


def test_plain_elm327_works(tmp_path):
    r = with_car(tmp_path, FakeElm(chip="?"), lambda s: s.report())
    assert r.adapter == "ELM327 v1.5" and r.vin


def clear(tmp_path, car, proved=True, yes=True):
    return with_car(tmp_path, car, lambda s: s.clear_codes(
        lambda _: yes, tmp_path, lambda vin, name: proved))


@pytest.mark.parametrize("car,proved,yes,text", [
    (FakeElm(), False, True, "100-reading"), (FakeElm(rpm=800), True, True, "running"),
    (FakeElm(volts="10.1"), True, True, "voltage"), (FakeElm(), True, False, "said no"),
    (FakeElm(vin=None), True, True, "100-reading")])
def test_clear_is_refused(tmp_path, car, proved, yes, text):
    with pytest.raises(PolicyDenied, match=text):
        clear(tmp_path, car, proved, yes)
    assert "04" not in car.sent


@pytest.mark.parametrize("number", ["2", "6"])
def test_clear_after_the_test_passed(tmp_path, number):
    car = FakeElm(number)
    assert clear(tmp_path, car).exists() and car.sent.count("04") == 1 and car.codes == []


def test_only_generic_requests_leave_the_adapter(tmp_path):
    car = FakeElm()

    async def go(s):
        inner = s._link._GuardedTransport__inner
        for service in set(range(256)) - {1, 2, 3, 4, 6, 7, 9, 10}:
            with pytest.raises(LinkError):
                await inner.functional(bytes((service, 0)), window=0.1)
    with_car(tmp_path, car, go)
    assert [x for x in car.sent if not x.startswith(("AT", "ST"))] == ["0100"]


def test_prove_unlocks_only_this_car_and_cable(tmp_path):
    assert prove(tmp_path, SerialAdapter(FakeElm), 100) == 0
    assert profiles.is_proved(tmp_path, VIN.decode(), "OBDLink SX r4.2")
    assert not profiles.is_proved(tmp_path, VIN.decode(), "MongoosePro GM II")
    assert not profiles.is_proved(tmp_path, "1RBSA00008S000001", "OBDLink SX r4.2")
    [text] = [p.read_text() for p in (tmp_path / "docs/evidence/phase1").iterdir()]
    assert VIN.decode() not in text and json.loads(text)["adapter"] == "OBDLink SX r4.2"


def test_short_prove_unlocks_nothing(tmp_path):
    assert prove(tmp_path, SerialAdapter(FakeElm), 5) == 1
    assert not profiles.is_proved(tmp_path, VIN.decode(), "OBDLink SX r4.2")


def test_app_on_a_29_bit_car(tmp_path, monkeypatch):
    monkeypatch.setattr("roadbench.app.find_adapter", lambda *_: SerialAdapter(FakeElm))
    monkeypatch.setattr(FakeElm.__init__, "__defaults__", ("7", *FakeElm.__init__.__defaults__[1:]))

    async def go():
        app = App(tmp_path)
        state = await app.connect("cable")
        assert state["vehicle"] == "2003 Honda" and not state["can_clear"]
        assert (await app.live([0x0C]))["values"] == {0x0D: 0, 0x0C: 0}
        profiles.mark_proved(tmp_path, VIN.decode(), "OBDLink SX r4.2")
        assert (await app.state())["can_clear"]
        await app.disconnect()
    run(go())
    saved = profiles.load(tmp_path, VIN.decode())
    assert saved["protocol"] == BUSES["7"].name and saved["modules"]["18DAF110"]["pids"]


def test_cable_is_recognised_by_usb_number(tmp_path):
    device = tmp_path / "device"
    for ids, kind in ((b"\x03\x04\x15\x60", SerialAdapter), (b"\xe1\x18\x07\x01", Cable)):
        device.write_bytes(bytes(8) + ids + bytes(6))
        fd = os.open(device, os.O_RDONLY)
        assert isinstance(find_adapter(tmp_path, fd), kind)
        os.close(fd)
    links = tmp_path / "serial"
    links.mkdir()
    (links / "usb-ScanTool.net_LLC_OBDLink_SX_1130-if00-port0").touch()
    assert isinstance(find_adapter(tmp_path, serial=links), SerialAdapter)


def test_real_serial_port_path(tmp_path, monkeypatch):
    """The whole way through a kernel serial port, with the stand-in at the far end."""
    far, near = pty.openpty()
    tty.setraw(near)
    car = FakeElm("3")

    def serve():
        pending = b""
        try:
            while True:
                pending += os.read(far, 100)
                while b"\r" in pending:
                    line, pending = pending.split(b"\r", 1)
                    car.write(line + b"\r")
                    while piece := car.read(0):
                        os.write(far, piece)
        except OSError:
            pass
    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setenv("ROADBENCH_OBD_PORT", os.ttyname(near))
    port = detect.find_adapter(tmp_path).open_port()
    assert with_car(tmp_path, port, lambda s: s.report()).vin == VIN.decode()
    os.close(near)


class FakeUsb:
    """The kernel's USB calls, with an FTDI chip behind them."""

    def __init__(self):
        self.setup, self.car, self.calls = [], FakeElm("6"), []

    def __call__(self, fd, code, argument):
        import ctypes as C
        self.calls.append(code)
        if code == serialport.CONTROL:
            assert argument.kind == 0x40 and argument.size == 0
            self.setup.append((argument.request, argument.value))
        elif code == serialport.BULK and argument.endpoint == 2:
            self.car.write(C.string_at(argument.data, argument.size))
        elif code == serialport.BULK:
            assert argument.endpoint == 0x81 and argument.size == 512
            raw = b"".join(b"\x01\x60" + p for p in
                           (lambda d: [d[i:i + 62] for i in range(0, len(d), 62)] or [b""])
                           (b"".join(iter(lambda: self.car.read(0), b""))[:496]))
            C.memmove(argument.data, raw, len(raw))
            return len(raw)
        elif code == serialport.COMMAND:
            raise OSError(61, "no driver")
        return 0


def test_ftdi_chip_over_raw_usb(tmp_path, monkeypatch):
    usb = FakeUsb()
    monkeypatch.setattr(serialport.fcntl, "ioctl", usb)
    device = tmp_path / "device"
    device.write_bytes(bytes(18))
    fd = os.open(device, os.O_RDONLY)
    r = with_car(tmp_path, serialport.FtdiUsb(fd), lambda s: s.report())
    os.close(fd)
    assert r.vin == VIN.decode()
    assert (3, 26) in usb.setup and (4, 8) in usb.setup and usb.calls[-1] == serialport.RELEASE


def test_usb_call_numbers_match_the_kernel():
    if struct.calcsize("P") == 8:
        assert (serialport.CONTROL, serialport.BULK, serialport.COMMAND) == (
            0xC0185500, 0xC0185502, 0xC0105512)
    assert (serialport.CLAIM, serialport.RELEASE, serialport.DISCONNECT) == (
        0x8004550F, 0x80045510, 0x5516)


def test_identity():
    assert identify("YS3FH42R881151902").label == "2008 Saab"
    assert identify(None) is None and identify("SHORT") is None
    odd = "WVWZZZ1KZ8W000001"
    assert not vinlib.check_digit_ok(odd) and identify(odd).label == "Volkswagen"
    assert all(len(c) == 3 for c in MAKES)


def test_old_reply_with_wrong_size_is_dropped():
    assert join_old(b"\x09\x02", [b"\x49\x02\x01" + b"1HGC"]) is None
