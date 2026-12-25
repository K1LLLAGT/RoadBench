"""Runs the Mongoose driver in its own process, so a driver crash cannot stop the app.

Reads one JSON command per line and writes one JSON answer per line. Requests are limited
here to read-only OBD-II services, whatever the caller asks for.
"""

import ctypes as C
import fcntl
import json
import os
import signal
import sys
import time
from typing import Any

READ_ONLY = frozenset((0x01, 0x02, 0x03, 0x06, 0x07, 0x09, 0x0A))
ISO15765, BAUD = 6, 500_000
PAD, FLOW_CONTROL, READ_VBATT = 0x40, 3, 3
TX_ECHO, FIRST_FRAME, TX_DONE = 0x01, 0x02, 0x08
OK, TIMEOUT, NOT_CONNECTED, EMPTY = 0x00, 0x09, 0x08, 0x10
ECUS = 8
MAX_PENDING = 20
USB_RELEASE, USB_REAP = 0x80045510, 0x4008550D


class Msg(C.Structure):
    """PASSTHRU_MSG. This driver uses 32-bit fields even on 64-bit Linux."""

    _fields_ = [("protocol", C.c_uint32), ("rx_status", C.c_uint32), ("tx_flags", C.c_uint32),
                ("timestamp", C.c_uint32), ("size", C.c_uint32), ("extra", C.c_uint32),
                ("data", C.c_uint8 * 4128)]


assert C.sizeof(Msg) == 4152


class Failure(Exception):
    pass


def message(can_id: int, payload: bytes = b"", flags: int = PAD) -> Msg:
    raw = can_id.to_bytes(4, "big") + payload
    m = Msg(protocol=ISO15765, tx_flags=flags, size=len(raw))
    m.data[:len(raw)] = raw
    return m


class Cable:
    def __init__(self, path: str) -> None:
        self.lib = lib = C.CDLL(path)
        u32, ptr = C.c_uint32, C.c_void_p
        for name, args in {
            "Open": (ptr, ptr), "Close": (u32,), "Connect": (u32, u32, u32, u32, ptr),
            "Disconnect": (u32,), "ReadMsgs": (u32, ptr, ptr, u32),
            "WriteMsgs": (u32, ptr, ptr, u32), "StartMsgFilter": (u32, u32, ptr, ptr, ptr, ptr),
            "ReadVersion": (u32, ptr, ptr, ptr), "GetLastError": (ptr,),
            "Ioctl": (u32, u32, ptr, ptr),
        }.items():
            f = getattr(lib, "PassThru" + name)
            f.argtypes, f.restype = args, C.c_int32
        self.device, self.channel = C.c_uint32(), C.c_uint32()
        self.spare_fd: int | None = None

    def check(self, code: int) -> None:
        if code != OK:
            text = C.create_string_buffer(256)
            self.lib.PassThruGetLastError(text)
            why = text.value.decode(errors="replace")
            if "no voltage" in why:
                why = "the cable has no power from the car; push it fully into the OBD port"
            raise Failure(why or f"driver error {code:#x}")

    def open(self, usb_fd: int | None) -> dict[str, Any]:
        port = None
        if usb_fd is not None:
            self.spare_fd = os.dup(usb_fd)
            port = C.create_string_buffer(f"usbfd:{usb_fd}".encode())
        try:
            self.check(self.lib.PassThruOpen(port, C.byref(self.device)))
        except Failure:
            self.release_usb()
            raise
        try:
            self.check(self.lib.PassThruConnect(self.device, ISO15765, 0, BAUD,
                                                C.byref(self.channel)))
            for n in range(ECUS):  # without these, long replies never complete
                mask, reply, flow = message(0xFFFFFFFF), message(0x7E8 + n), message(0x7E0 + n)
                self.check(self.lib.PassThruStartMsgFilter(
                    self.channel, FLOW_CONTROL, C.byref(mask), C.byref(reply), C.byref(flow),
                    C.byref(C.c_uint32())))
            firmware, driver, api = (C.create_string_buffer(256) for _ in range(3))
            self.check(self.lib.PassThruReadVersion(self.device, firmware, driver, api))
        except Failure:
            self.close()
            raise
        return {"firmware": firmware.value.decode(errors="replace"),
                "driver": driver.value.decode(errors="replace")}

    def close(self) -> None:
        self.lib.PassThruClose(self.device)
        self.release_usb()

    def release_usb(self) -> None:
        """Take back unfinished USB reads while this process still owns their memory."""
        if self.spare_fd is None:
            return
        for interface in range(4):
            try:
                fcntl.ioctl(self.spare_fd, USB_RELEASE, interface.to_bytes(4, sys.byteorder))
            except OSError:
                pass  # not claimed
        try:
            while True:
                fcntl.ioctl(self.spare_fd, USB_REAP, bytes(8))
        except OSError:
            pass  # nothing left
        os.close(self.spare_fd)
        self.spare_fd = None

    def volts(self) -> float:
        millivolts = C.c_uint32()
        self.check(self.lib.PassThruIoctl(self.device, READ_VBATT, None, C.byref(millivolts)))
        return millivolts.value / 1000

    def read(self, wait_ms: int) -> Msg | None:
        m, count = Msg(), C.c_uint32(1)
        code = self.lib.PassThruReadMsgs(self.channel, C.byref(m), C.byref(count), wait_ms)
        if count.value == 1:
            return m
        if code not in (OK, EMPTY, TIMEOUT):
            self.check(code)
        return None

    def ask(self, can_id: int, payload: bytes, window: float, only: int | None
            ) -> list[tuple[int, str]]:
        """Send one short request and collect complete replies."""
        if not 1 <= len(payload) <= 7 or payload[0] not in READ_ONLY:
            raise Failure("the cable only accepts read-only OBD-II requests for now")
        while self.read(0) is not None:
            pass  # late answers to an earlier request
        out, count = message(can_id, payload), C.c_uint32(1)
        try:
            self.check(self.lib.PassThruWriteMsgs(self.channel, C.byref(out), C.byref(count),
                                                  250))
        except Failure as e:
            if "only sent" not in str(e):
                raise
            # A CAN request only counts as sent once another module acknowledges it.
            raise Failure(f"nothing on the car's network heard the cable; the OBD plug has "
                          f"{self.volts():.1f} V ({e})") from e
        replies: list[tuple[int, str]] = []
        waits = 0
        end = time.monotonic() + window
        unfinished: dict[int, float] = {}  # ECUs that have started, and how long to wait
        while (left := max(end, *unfinished.values(), 0) - time.monotonic()) > 0:
            m = self.read(max(1, int(left * 1000)))
            if m is None or m.rx_status & (TX_ECHO | TX_DONE) or m.size < 4:
                continue
            sender = int.from_bytes(bytes(m.data[:4]), "big")
            if m.rx_status & FIRST_FRAME:
                unfinished[sender] = time.monotonic() + 1  # a long reply has started
                continue
            data = bytes(m.data[4:m.size])
            if len(data) == 3 and data[0] == 0x7F and data[2] == 0x78:
                waits += 1
                if waits > MAX_PENDING:
                    raise Failure("the ECU kept asking for more time")
                unfinished[sender] = time.monotonic() + 5
                continue
            unfinished.pop(sender, None)
            if only is None or sender == only:
                replies.append((sender, data.hex()))
                if only is not None:
                    break
        return replies


def main() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is for the app, which closes us
    # The driver may print to stdout; keep the answer channel separate from it.
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    cable: Cable | None = None
    for line in sys.stdin:
        job = json.loads(line)
        try:
            result: Any = None
            if job["op"] == "open":
                fresh = Cable(job["library"])
                result = fresh.open(job["usb_fd"])
                cable = fresh
            elif cable is None:
                raise Failure("the cable is not open")
            elif job["op"] == "volts":
                result = cable.volts()
            elif job["op"] == "ask":
                result = cable.ask(job["id"], bytes.fromhex(job["data"]), job["window"],
                                   job["only"])
            elif job["op"] == "close":
                cable.close()
                cable = None
            answer = {"result": result}
        except (Failure, OSError, AttributeError) as e:
            answer = {"error": str(e)}
        answers.write(json.dumps(answer) + "\n")
        answers.flush()
    if cable is not None:
        cable.close()


if __name__ == "__main__":
    main()
