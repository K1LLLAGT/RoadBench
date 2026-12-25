"""ISO 15765-2 segmentation and reassembly, classic CAN, normal addressing."""

from roadbench.core.errors import DecodeError

MAX_PAYLOAD = 4095
FLOW_CONTROL = bytes((0x30, 0, 0, 0, 0, 0, 0, 0))


def segment(payload: bytes) -> list[bytes]:
    """Split a payload into padded 8-byte frames."""
    if not 1 <= len(payload) <= MAX_PAYLOAD:
        raise ValueError(f"payload must be 1 to {MAX_PAYLOAD} bytes")
    if len(payload) <= 7:
        return [(bytes((len(payload),)) + payload).ljust(8, b"\0")]
    frames = [bytes((0x10 | len(payload) >> 8, len(payload) & 0xFF)) + payload[:6]]
    for n, start in enumerate(range(6, len(payload), 7), start=1):
        frames.append((bytes((0x20 | n & 0x0F,)) + payload[start:start + 7]).ljust(8, b"\0"))
    return frames


def is_flow_control(frame: bytes) -> bool:
    return bool(frame) and frame[0] >> 4 == 3


class Reassembler:
    """Feeds on frames from one sender."""

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._size = 0
        self._next = 0
        self._data = bytearray()

    @property
    def busy(self) -> bool:
        return self._size > 0

    def feed(self, frame: bytes) -> tuple[bytes | None, bool]:
        """Return (finished payload or None, whether to send flow control now)."""
        if not frame:
            raise DecodeError("empty CAN frame")
        kind = frame[0] >> 4
        if kind == 0:
            size = frame[0] & 0x0F
            self._reset()
            if not 1 <= size <= 7 or len(frame) < size + 1:
                raise DecodeError("bad single-frame length")
            return bytes(frame[1:size + 1]), False
        if kind == 1:
            self._reset()
            if len(frame) != 8:
                raise DecodeError("short first frame")
            size = (frame[0] & 0x0F) << 8 | frame[1]
            if size < 8:
                raise DecodeError("bad first-frame length")
            self._size, self._next = size, 1
            self._data += frame[2:]
            return None, True
        if kind == 2:
            if not self.busy:
                raise DecodeError("consecutive frame without a first frame")
            if frame[0] & 0x0F != self._next:
                self._reset()
                raise DecodeError("lost or repeated frame")
            self._next = (self._next + 1) & 0x0F
            self._data += frame[1:]
            if len(self._data) < self._size:
                if len(frame) != 8:
                    self._reset()
                    raise DecodeError("short consecutive frame")
                return None, False
            done = bytes(self._data[:self._size])
            self._reset()
            return done, False
        raise DecodeError(f"unexpected frame type {kind}")
