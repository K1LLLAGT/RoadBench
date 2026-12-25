"""A stand-in OBDLink SX. It talks like the adapter on five kinds of car network."""

from roadbench.protocols import isotp, obd2

VIN = b"1HGCM82633A004352"  # the example VIN used in public documentation
CODES = ["P0420", "P0301", "P0171", "P0442"]


class FakeElm:
    def __init__(self, number="6", volts="12.4", codes=CODES, rpm=0, silent=False, dead=False,
                 lose=None, chip="OBDLink SX r4.2", vin=VIN):
        self.number, self.volts, self.codes, self.rpm = number, volts, list(codes), rpm
        self.silent, self.dead, self.lose, self.chip, self.vin = silent, dead, lose, chip, vin
        self.out, self.sent, self.echo, self.searched, self.closed = b"", [], True, False, False

    def write(self, data):
        assert data.endswith(b"\r") and data != b"\r", "a bare return repeats the last command"
        text = data[:-1].decode()
        self.sent.append(text)
        if self.dead:
            return
        reply = self.answer(text)
        self.out += ((text + "\r") if self.echo else "").encode() + reply.encode() + b"\r\r>"
        if text == "ATE0":
            self.echo = False

    def read(self, seconds):
        some, self.out = self.out[:7], self.out[7:]  # small pieces, like real USB
        return some

    def close(self):
        self.closed = True

    def answer(self, text):
        if text == "ATWS":
            self.echo = True
            return "\r\rELM327 v1.3a"
        if text == "ATRV":
            return self.volts + "V"
        if text == "STDI":
            return self.chip
        if text == "ATI":
            return "ELM327 v1.5"
        if text == "ATDPN":
            return "A" + self.number if self.searched else "0"
        if text.startswith(("AT", "ST")):
            return "OK"
        if self.silent:
            return "SEARCHING...\rUNABLE TO CONNECT"
        lines = self.lines(bytes.fromhex(text))
        head = "" if self.searched else "SEARCHING...\r"
        self.searched = True
        return head + ("\r".join(lines) or "NO DATA")

    def data(self, q):
        """Payloads, as CAN sends them."""
        if q == b"\x01\x00":
            return b"\x41\x00" + obd2.encode_bitmap(0, {1, 5, 0x0C, 0x0D})
        if q[0] == 1:
            return {1: b"\x41\x01\x84\x07\x65\x04", 5: b"\x41\x05\x7b", 13: b"\x41\x0d\x00",
                    12: b"\x41\x0c" + (self.rpm * 4).to_bytes(2, "big")}.get(q[1])
        if q == b"\x03":
            return bytes((0x43, len(self.codes))) + b"".join(map(obd2.encode_dtc, self.codes))
        if q == b"\x07":
            return b"\x47\x00"
        if q == b"\x04":
            self.codes = []
            return b"\x44"
        if q == b"\x09\x02" and self.vin:
            return b"\x49\x02\x01" + self.vin
        if q == b"\x09\x04":
            return b"\x49\x04\x01" + b"37805-RAD-A560".ljust(16, b"\0")
        if q == b"\x09\x06":
            return b"\x49\x06\x01\x17\x91\xbc\x82"
        return None

    def lines(self, q):
        p = self.data(q)
        if p is None:
            return []
        if self.number in "6789":
            head = "7E8" if self.number in "68" else "18DAF110"
            found = [head + f.hex().upper() for f in isotp.segment(p)]
        else:
            if q[0] in (3, 7):
                pairs = p[2:] or b"\0\0"
                parts = [p[:1] + pairs[i:i + 6].ljust(6, b"\0") for i in range(0, len(pairs), 6)]
            elif q[0] == 9:
                raw = p[3:].rjust(20, b"\0") if q[1] == 2 else p[3:]
                parts = [p[:2] + bytes((n + 1,)) + raw[i:i + 4]
                         for n, i in enumerate(range(0, len(raw), 4))]
            else:
                parts = [p]
            heads = {"1": "416B10", "2": "486B10", "3": "486B10"}
            found = [heads.get(self.number, f"{0x80 | len(x):02X}F110") + x.hex().upper() + "AA"
                     for x in parts]
        return [x for n, x in enumerate(found) if n != self.lose or len(found) == 1]
