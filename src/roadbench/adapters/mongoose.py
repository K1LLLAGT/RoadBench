"""MongoosePro GM II on Linux and Android, through libj2534_mongoose."""

import asyncio
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from roadbench.core.errors import EcuTimeout, LinkError
from roadbench.core.transport import Dialect, EcuReply, LinkConfig, TransportCaps

NAME = "libj2534_mongoose.so"
USB_ID = (0x18E1, 0x0107)
_unsafe_fds: set[int] = set()  # Android handles left behind by a crashed driver
SPARE_SECONDS = 30.0  # longer than the worker's own limits


@dataclass(frozen=True)
class Cable:
    """Where the driver and the cable are, or why they cannot be used."""

    library: Path | None
    usb_fd: int | None
    problem: str | None


def usb_id(fd: int) -> tuple[int, int]:
    """Vendor and product number of an open USB device."""
    try:
        raw = os.pread(fd, 18, 0)
    except OSError:
        raw = b""
    return int.from_bytes(raw[8:10], "little"), int.from_bytes(raw[10:12], "little")


def find_cable(root: Path, usb_fd: int | None = None) -> Cable:
    override = os.environ.get("ROADBENCH_MONGOOSE_LIB")
    places = [Path(override)] if override else [
        Path.home() / ".passthru" / NAME, root / "third_party/build/libj2534_mongoose" / NAME]
    library = next((p for p in places if p.is_file()), None)
    if library is None:
        return Cable(None, usb_fd, "The Mongoose driver is not installed. "
                                   "Run make install in the libj2534_mongoose folder.")
    if usb_fd in _unsafe_fds:
        return Cable(library, usb_fd, "The cable driver crashed. Unplug the cable, stop roadbench "
                                      "and start again.")
    if usb_fd is not None:
        problem = None if usb_id(usb_fd) == USB_ID else (
            "The USB device is not a MongoosePro GM II or an OBDLink SX.")
        return Cable(library, usb_fd, problem)
    if os.environ.get("MONGOOSE_PORT"):
        return Cable(library, None, None)
    serial = Path("/dev/serial/by-id")
    names = [p.name.lower() for p in serial.iterdir()] if serial.is_dir() else []
    if any("mongoose" in n or "drew" in n for n in names):
        return Cable(library, None, None)
    if "com.termux" in os.environ.get("PREFIX", ""):
        return Cable(library, None, "On Android, start with: bash scripts/android_cable.sh")
    return Cable(library, None, "No OBD cable found. Plug it into the car and this device.")


class MongooseTransport:
    def __init__(self, cable: Cable) -> None:
        self._cable = cable
        self._cfg: LinkConfig | None = None
        self._worker: asyncio.subprocess.Process | None = None
        self.versions: dict[str, str] = {}

    @property
    def caps(self) -> TransportCaps:
        return TransportCaps("MongoosePro GM II", False, frozenset({"ISO15765"}), 7, False,
                             "CAN 11-bit, 500 kbit/s")

    async def open(self, cfg: LinkConfig) -> None:
        if cfg.dialect is not Dialect.OBD2:
            raise LinkError("the Mongoose link only speaks generic OBD-II for now")
        if self._cable.problem or self._cable.library is None:
            raise LinkError(self._cable.problem or "the driver is missing")
        source = str(Path(__file__).parents[2])
        path = os.pathsep.join(filter(None, (source, os.environ.get("PYTHONPATH"))))
        fd = self._cable.usb_fd
        self._worker = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "roadbench.adapters.j2534_worker",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            env={**os.environ, "PYTHONPATH": path}, pass_fds=() if fd is None else (fd,))
        try:
            self.versions = await self._call(op="open", library=str(self._cable.library),
                                             usb_fd=fd)
        except BaseException:
            await self._stop()
            raise
        self._cfg = cfg

    async def close(self) -> None:
        self._cfg = None
        if self._worker is None:
            return
        try:
            await self._call(op="close")
        except LinkError:
            pass  # already gone
        finally:
            await self._stop()

    async def battery_voltage(self) -> float | None:
        return float(await self._call(op="volts"))

    async def request(self, payload: bytes, *, timeout: float) -> bytes:
        cfg = self._link()
        found = await self._call(op="ask", id=cfg.tx_id, data=payload.hex(), window=timeout,
                                 only=cfg.rx_id)
        if not found:
            raise EcuTimeout(f"no complete reply from {cfg.rx_id:03X}")
        return bytes.fromhex(found[0][1])

    async def functional(self, payload: bytes, *, window: float) -> list[EcuReply]:
        found = await self._call(op="ask", id=self._link().functional_id, data=payload.hex(),
                                 window=window, only=None)
        return [EcuReply(sender, bytes.fromhex(data)) for sender, data in found]

    def _link(self) -> LinkConfig:
        if self._cfg is None:
            raise LinkError("link is not open")
        return self._cfg

    async def _call(self, **job: Any) -> Any:
        worker = self._worker
        if worker is None or worker.stdin is None or worker.stdout is None:
            raise LinkError("the cable is not open")
        try:
            worker.stdin.write(json.dumps(job).encode() + b"\n")
            await worker.stdin.drain()
            line = await asyncio.wait_for(worker.stdout.readline(), SPARE_SECONDS)
        except (ConnectionError, TimeoutError) as e:
            await self._stop()
            raise LinkError(self._gone()) from e
        if not line:
            await self._stop()
            raise LinkError(self._gone())
        answer = json.loads(line)
        if "error" in answer:
            raise LinkError(answer["error"])
        return answer["result"]

    def _gone(self) -> str:
        """After a crash, Android's USB handle is not safe to use again."""
        again = "unplug the cable and start again" if self._cable.usb_fd is not None \
            else "disconnect and connect again"
        return f"the cable driver stopped; {again}"

    async def _stop(self) -> None:
        worker, self._worker = self._worker, None
        if worker is None:
            return
        if worker.stdin is not None:
            worker.stdin.close()
        try:
            await asyncio.wait_for(worker.wait(), 5)
        except TimeoutError:
            worker.kill()
            await worker.wait()
        if worker.returncode != 0 and self._cable.usb_fd is not None:
            _unsafe_fds.add(self._cable.usb_fd)
