import json

import pytest

from roadbench import cli
from roadbench.adapters.simulated import load_vehicle
from roadbench.core.errors import EcuTimeout, LinkError, PolicyDenied
from roadbench.session import OBD_CAN, Session, save

from .helpers import VEHICLES, make, run, sent_by_tester

yes, no = (lambda _: True), (lambda _: False)


def report(link):
    async def go():
        s = Session(link)
        await s.open()
        try:
            return await s.report()
        finally:
            await s.close()
    return run(go())


@pytest.mark.parametrize("name", sorted(VEHICLES))
def test_gate_codes_vin_and_multi_frame(tmp_path, name):
    """Phase 0 gate: the simulator serves codes, VIN and multi-frame replies."""
    car, link = make(tmp_path, name)
    r = report(link)
    assert r.simulated
    assert r.vin == load_vehicle(VEHICLES[name]).vin and r.vin_check_digit_ok
    engine = r.ecus["7E8"]
    assert engine.stored == ["P0171", "P0300", "P0420"]
    assert engine.pending == ["P0442"]
    assert engine.freeze_code == "P0171"
    assert engine.readiness.warning_light and engine.readiness.code_count == 3
    assert engine.live["Coolant temperature"] == "20 C"
    assert r.ecus["7E9"].stored == []
    assert sum(f[0] >> 4 == 1 for _, _, f in car.log) >= 2  # first frames: codes and VIN


def test_a_report_only_reads(tmp_path):
    car, link = make(tmp_path)
    report(link)
    assert {f[1] for f in sent_by_tester(car)} <= {1, 2, 3, 7, 9, 0x0A}
    assert not (tmp_path / "audit.jsonl").exists()


def test_physical_request(tmp_path):
    _, link = make(tmp_path)

    async def go():
        await link.open(OBD_CAN)
        assert (await link.request(b"\x09\x02")).startswith(b"\x49\x02\x01")
        assert await link.request(b"\x0a") == b"\x7f\x0a\x11"
        assert await link.request(b"\x01\xf0") == b"\x7f\x01\x12"
    run(go())


def test_clear_codes(tmp_path):
    _, link = make(tmp_path)

    async def go():
        s = Session(link)
        await s.open()
        with pytest.raises(PolicyDenied):
            await s.clear_codes(no, tmp_path / "r")
        assert (await s.report()).ecus["7E8"].stored
        path = await s.clear_codes(yes, tmp_path / "r")
        assert json.loads(path.read_text())["ecus"]["7E8"]["stored"][0] == "P0171"
        after = (await s.report()).ecus["7E8"]
        assert after.stored == [] and after.freeze_code is None
        assert not after.readiness.warning_light
        assert not after.readiness.monitors["Catalyst"]
    run(go())


@pytest.mark.parametrize("faults", [{"voltage": 10.4}, {"lose_frame": 1}])
def test_clear_is_refused_when_unsafe(tmp_path, faults):
    car, link = make(tmp_path, **faults)

    async def go():
        s = Session(link)
        await s.open()
        with pytest.raises(PolicyDenied):
            await s.clear_codes(yes, tmp_path)
    run(go())
    assert all(f[1] != 0x04 for f in sent_by_tester(car))


def test_lost_frame_is_never_reported_as_no_codes(tmp_path):
    _, link = make(tmp_path, lose_frame=1)
    r = report(link)
    assert r.ecus["7E8"].stored is None and r.vin is None
    assert r.ecus["7E9"].stored == []


def test_slow_ecu(tmp_path):
    _, link = make(tmp_path, pending=5)
    assert report(link).ecus["7E8"].stored[0] == "P0171"


def test_ecu_that_never_finishes(tmp_path):
    _, link = make(tmp_path, pending=50)
    with pytest.raises(EcuTimeout):
        report(link)


@pytest.mark.parametrize("fault", ["silent", "unplugged"])
def test_no_connection(tmp_path, fault):
    _, link = make(tmp_path, **{fault: True})
    with pytest.raises(LinkError):
        report(link)


def test_unplugged_mid_session(tmp_path):
    car, link = make(tmp_path)

    async def go():
        s = Session(link)
        await s.open()
        car.faults.unplugged = True
        with pytest.raises(LinkError):
            await s.report()
        await s.close()
        car.faults.unplugged = False
        await s.open()
        assert (await s.report()).vin
    run(go())


def test_saved_reports_mask_the_vin(tmp_path):
    _, link = make(tmp_path)
    r = report(link)
    assert r.vin not in save(r, tmp_path).read_text()
    assert r.vin in save(r, tmp_path, full_vin=True).read_text()


@pytest.mark.parametrize("change", [("1RBSA", "1RBSO"), ("0x0D]", "0xFE]"), ("P0300", "P03")])
def test_bad_vehicle_files_are_rejected(tmp_path, change):
    path = tmp_path / "bad.toml"
    path.write_text(VEHICLES["example"].read_text().replace(*change))
    with pytest.raises(ValueError):
        load_vehicle(path)


def test_cli(capsys, monkeypatch, tmp_path):
    example = VEHICLES["example"]
    monkeypatch.setattr(cli, "vehicle_files", lambda: {"example": example})
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    assert cli.main(["scan"]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED" in out and "P0171" in out
    assert cli.main(["scan", "--fault", "silent"]) == 1
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert cli.main(["clear"]) == 1
    monkeypatch.setattr("builtins.input", lambda _: "CLEAR")
    assert cli.main(["clear"]) == 0
