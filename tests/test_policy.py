import ast
import json
from dataclasses import replace
from pathlib import Path

import pytest

import roadbench
from roadbench.core.errors import ConnectorBusy, EcuTimeout, LinkError, PolicyDenied
from roadbench.core.guard import ConnectorLease, GuardedTransport
from roadbench.core.policy import PolicyEngine, Tier, classify
from roadbench.core.transport import Dialect, LinkConfig
from roadbench.session import OBD_CAN

from .helpers import make, run, sent_by_tester

SRC = Path(roadbench.__file__).parent


@pytest.mark.parametrize("dialect", list(Dialect))
def test_every_service_byte_is_denied_unless_it_is_a_read(dialect):
    engine = PolicyEngine()
    for service in range(256):
        for payload in (bytes((service,)), bytes((service, 1)), bytes((service, 2, 0))):
            if classify(dialect, payload) is Tier.READ:
                engine.authorise(dialect, payload)
            else:
                with pytest.raises(PolicyDenied):
                    engine.authorise(dialect, payload)


def test_read_lists_are_exactly_what_we_expect():
    reads = {d: {s for s in range(256) if classify(d, bytes((s,))) is Tier.READ} for d in Dialect}
    assert reads == {Dialect.OBD2: {1, 2, 3, 6, 7, 9, 10}, Dialect.UDS: {0x19, 0x22},
                     Dialect.GMLAN: set()}


@pytest.mark.parametrize("dialect,payload", [
    (Dialect.OBD2, b"\x08\x01"), (Dialect.UDS, b"\x2e\xf1\x90"), (Dialect.UDS, b"\x34"),
    (Dialect.UDS, b"\x31\x01"), (Dialect.UDS, b"\x27\x01"), (Dialect.UDS, b"\x10\x02"),
    (Dialect.UDS, b"\x10\x82"), (Dialect.GMLAN, b"\x3b\x90"), (Dialect.OBD2, b"")])
def test_writes_and_actuation_cannot_even_be_confirmed(dialect, payload):
    with pytest.raises(PolicyDenied):
        PolicyEngine().confirm(dialect, payload)


def test_grant_is_single_use_exact_and_cannot_be_forged():
    engine = PolicyEngine()
    grant = engine.confirm(Dialect.OBD2, b"\x04")
    with pytest.raises(PolicyDenied):
        engine.authorise(Dialect.OBD2, b"\x04", replace(grant, token="guess"))
    with pytest.raises(PolicyDenied):
        PolicyEngine().authorise(Dialect.OBD2, b"\x04", grant)
    engine.authorise(Dialect.OBD2, b"\x04", grant)
    with pytest.raises(PolicyDenied):
        engine.authorise(Dialect.OBD2, b"\x04", grant)


@pytest.mark.parametrize("entry", ["request", "functional"])
def test_denied_requests_never_reach_the_bus(tmp_path, entry):
    car, link = make(tmp_path)

    async def go():
        await link.open(OBD_CAN)
        for service in range(256):
            payload = bytes((service, 0))
            if classify(Dialect.OBD2, payload) is Tier.READ:
                continue
            with pytest.raises(PolicyDenied):
                await getattr(link, entry)(payload)
    run(go())
    assert car.log == []
    lines = [json.loads(x) for x in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert len(lines) == 249 and {x["outcome"] for x in lines} == {"denied"}


def test_nothing_is_sent_when_the_audit_log_fails(tmp_path):
    car, link = make(tmp_path)

    async def go():
        await link.open(OBD_CAN)
        (tmp_path / "audit.jsonl").mkdir()
        with pytest.raises(OSError):
            await link.functional(b"\x04", grant=link.confirm(b"\x04"))
    run(go())
    assert car.log == []


def test_one_adapter_at_a_time(tmp_path):
    class Fake:
        async def open(self, cfg): ...
        async def close(self): ...

    lease = ConnectorLease()
    a, b = (GuardedTransport(Fake(), PolicyEngine(), None, lease) for _ in range(2))

    async def go():
        await a.open(OBD_CAN)
        with pytest.raises(ConnectorBusy):
            await b.open(OBD_CAN)
        await b.close()  # must not release a lease it does not hold
        with pytest.raises(ConnectorBusy):
            await b.open(OBD_CAN)
        await a.close()
        await b.open(OBD_CAN)
    run(go())


def test_failed_open_releases_the_connector(tmp_path):
    car, link = make(tmp_path)

    async def go():
        with pytest.raises(LinkError):
            await link.open(LinkConfig(Dialect.UDS, 0x7E0, 0x7E8))
        await link.open(OBD_CAN)
    run(go())


def test_closed_link_refuses(tmp_path):
    _, link = make(tmp_path)
    with pytest.raises(LinkError):
        run(link.request(b"\x03"))


def imports(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield node.module or ""


def test_core_does_not_depend_on_outer_layers():
    for path in (SRC / "core").glob("*.py"):
        for name in imports(path):
            assert not name.startswith(("ctypes", "can", "PySide6", "roadbench.adapters",
                                        "roadbench.protocols", "roadbench.cli")), (path, name)


def test_only_the_factory_builds_raw_transports():
    for path in SRC.rglob("*.py"):
        if path.name not in ("factory.py", "simulated.py"):
            assert "SimulatedTransport" not in path.read_text(), path


def test_timeout_is_a_link_error():
    assert issubclass(EcuTimeout, LinkError)


def test_requests_were_logged_by_helper(tmp_path):
    car, link = make(tmp_path)

    async def go():
        await link.open(OBD_CAN)
        await link.functional(b"\x03")
    run(go())
    assert sent_by_tester(car) == [b"\x01\x03" + bytes(6)]
