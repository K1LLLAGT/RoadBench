import http.client
import json
import shutil
import threading

import pytest

from roadbench import cli
from roadbench.app import App
from roadbench.server import UI, Server
from roadbench.session import OBD_CAN

from .helpers import VEHICLES
from .test_mongoose import library, needs_compiler  # noqa: F401


@pytest.fixture
def server(tmp_path):
    (tmp_path / "vehicles").mkdir()
    shutil.copy(VEHICLES["example"], tmp_path / "vehicles")
    s = Server(App(tmp_path), 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def call(server, path, body=None, key=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    headers = {"X-Key": server.key if key is None else key}
    if host:
        headers["Host"] = host
    data = None if body is None else json.dumps(body)
    c.request("GET" if body is None else "POST", path, data, headers)
    r = c.getresponse()
    raw = r.read()
    is_json = r.getheader("Content-Type") == "application/json"
    return r.status, json.loads(raw) if is_json else raw


def connect(server, fault="none"):
    return call(server, "/api/connect", {"link": "simulated", "vehicle": "example", "fault": fault})


def test_only_this_device_can_reach_it(server):
    assert server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("path,body", [("/api/state", None), ("/api/live", None),
                                       ("/api/clear", {}), ("/api/connect", {})])
def test_key_and_host_are_required(server, path, body):
    assert call(server, path, body, key="wrong")[0] == 403
    assert call(server, path, body, key="")[0] == 403
    assert call(server, path, body, host="evil.example")[0] == 403


@pytest.mark.parametrize("path", ["/../app.py", "/server.py", "/vehicles/example.toml",
                                  "/FONT-LICENSE.txt", "/%2e%2e/app.py"])
def test_only_listed_files_are_served(server, path):
    assert call(server, path)[0] == 404


def test_page_loads_without_the_key_and_holds_no_secret(server):
    status, page = call(server, "/", key="")
    assert status == 200 and server.key.encode() not in page


def test_page_only_uses_local_files():
    for name in ("index.html", "app.css", "app.js"):
        text = (UI / name).read_text().replace("http://www.w3.org/2000/svg", "")
        assert "http://" not in text and "https://" not in text
        assert "innerHTML" not in text


def test_connect_scan_live(server):
    assert call(server, "/api/live")[0] == 502
    status, state = connect(server)
    assert status == 200 and state["connected"]
    assert state["report"]["ecus"]["7E8"]["stored"] == ["P0171", "P0300", "P0420"]
    status, live = call(server, "/api/live?pids=12")
    assert status == 200 and set(live["values"]) == {"12", "13"}  # speed is always added
    assert call(server, "/api/live?pids=abc")[0] == 400
    assert call(server, "/api/connect", {})[0] == 400


def test_clear_needs_a_fresh_confirmation(server, tmp_path):
    connect(server)
    assert call(server, "/api/clear", {"confirm": "guess"})[0] == 409
    first = call(server, "/api/clear/prepare", {})[1]["confirm"]
    assert call(server, "/api/clear", {"confirm": "guess"})[0] == 409
    assert call(server, "/api/clear", {"confirm": first})[0] == 409  # one try only
    good = call(server, "/api/clear/prepare", {})[1]["confirm"]
    status, state = call(server, "/api/clear", {"confirm": good})
    assert status == 200 and state["report"]["ecus"]["7E8"]["stored"] == []
    assert call(server, "/api/clear", {"confirm": good})[0] == 409
    assert len(list((tmp_path / "reports").iterdir())) == 1


def test_confirmation_does_not_survive_a_reconnect(server):
    connect(server)
    old = call(server, "/api/clear/prepare", {})[1]["confirm"]
    connect(server)
    assert call(server, "/api/clear", {"confirm": old})[0] == 409


def test_failed_connect_leaves_nothing_open(server):
    status, body = connect(server, "silent")
    assert status == 502 and "ignition" in body["error"]
    assert not call(server, "/api/state")[1]["connected"]
    assert connect(server)[0] == 200


def test_recording(server, tmp_path):
    connect(server)
    call(server, "/api/record", {"on": True})
    for _ in range(3):
        call(server, "/api/live?pids=12")
    assert call(server, "/api/record", {"on": False})[1]["recording"] is None
    lines = next((tmp_path / "recordings").glob("*.csv")).read_text().splitlines()
    assert len(lines) == 4 and "Engine speed (rpm)" in lines[0]


def test_ui_command(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "serve", lambda _root, port, fd, _url: seen.append((port, fd)))
    assert cli.main(["ui", "--port", "9000"]) == 0 and seen == [(9000, None)]
    assert OBD_CAN.tx_id == 0x7E0


@needs_compiler
def test_cable_through_the_server(server, library, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ROADBENCH_MONGOOSE_LIB", str(library))
    monkeypatch.setenv("MONGOOSE_PORT", "/dev/fake")
    status, state = call(server, "/api/connect", {"link": "mongoose"})
    assert status == 200 and not state["simulated"] and state["problems"]["mongoose"] is None
    confirm = call(server, "/api/clear/prepare", {})[1]["confirm"]
    status, body = call(server, "/api/clear", {"confirm": confirm})
    assert status == 409 and "real car" in body["error"]
    assert call(server, "/api/disconnect", {})[0] == 200


def test_missing_cable_is_explained(server, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ROADBENCH_MONGOOSE_LIB", raising=False)
    status, body = call(server, "/api/connect", {"link": "mongoose"})
    assert status == 502 and "driver" in body["error"]
