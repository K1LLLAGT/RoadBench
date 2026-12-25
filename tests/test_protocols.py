import pytest
from hypothesis import given
from hypothesis import strategies as st

from roadbench.core import vin
from roadbench.core.errors import DecodeError, NegativeResponse
from roadbench.protocols import isotp, obd2


def reassemble(frames):
    box, done = isotp.Reassembler(), None
    for f in frames:
        done, _ = box.feed(f)
    return done


@given(st.binary(min_size=1, max_size=4095))
def test_isotp_round_trip(payload):
    frames = isotp.segment(payload)
    assert all(len(f) == 8 for f in frames)
    assert reassemble(frames) == payload


@given(st.binary(min_size=20, max_size=300), st.data())
def test_isotp_lost_frame_never_gives_wrong_data(payload, data):
    frames = isotp.segment(payload)
    del frames[data.draw(st.integers(1, len(frames) - 1))]
    try:
        assert reassemble(frames) is None
    except DecodeError:
        pass


@given(st.lists(st.binary(max_size=8), max_size=20))
def test_isotp_garbage_only_raises_decode_error(frames):
    box = isotp.Reassembler()
    for f in frames:
        try:
            box.feed(f)
        except DecodeError:
            pass


@given(st.binary(min_size=2, max_size=2))
def test_dtc_round_trip(raw):
    assert obd2.encode_dtc(obd2.decode_dtc(raw)) == raw


@given(st.binary(max_size=40))
def test_dtc_list_garbage(raw):
    try:
        assert len(obd2.decode_dtc_list(raw)) == raw[0]
    except DecodeError:
        pass


def test_dtc_known_values():
    assert obd2.decode_dtc(b"\x01\x71") == "P0171"
    assert obd2.decode_dtc(b"\xc1\x00") == "U0100"
    for bad in ("", "P017", "X0171", "P4171", "P017G", "P01711"):
        with pytest.raises(ValueError):
            obd2.encode_dtc(bad)


def test_pid_known_values():
    assert obd2.PIDS[0x0C].decode(b"\x1a\xf8") == 1726
    assert obd2.PIDS[0x05].decode(b"\x7b") == 83
    assert obd2.PIDS[0x42].decode(b"\x37\x14") == pytest.approx(14.1)
    with pytest.raises(DecodeError):
        obd2.PIDS[0x0C].decode(b"\x1a")


@given(st.sampled_from(sorted(obd2.PIDS)), st.data())
def test_pid_round_trip(pid, data):
    item = obd2.PIDS[pid]
    raw = data.draw(st.binary(min_size=item.size, max_size=item.size))
    assert item.encode(item.decode(raw)) == raw


@given(st.sets(st.integers(1, 32)))
def test_bitmap_round_trip(pids):
    assert obd2.decode_bitmap(0, obd2.encode_bitmap(0, pids)) == pids


def test_readiness():
    r = obd2.decode_readiness(bytes((0x83, 0x07, 0x65, 0x04)))
    assert r.warning_light and r.code_count == 3
    assert [k for k, done in r.monitors.items() if not done] == ["Evaporative system"]
    assert obd2.decode_readiness(bytes((0, 0x0F, 0, 0))).monitors is None


def test_replies_are_checked():
    assert obd2.expect(b"\x41\x0c\x1a\xf8", 0x01, 0x0C) == b"\x1a\xf8"
    with pytest.raises(NegativeResponse):
        obd2.expect(b"\x7f\x01\x12", 0x01, 0x0C)
    with pytest.raises(DecodeError):
        obd2.expect(b"\x41\x0d\x1a", 0x01, 0x0C)


def test_vin():
    assert vin.check_digit_ok("1M8GDM9AXKP042788")
    assert not vin.check_digit_ok("1M8GDM9A1KP042788")
    assert not vin.is_well_formed("1M8GDM9AXKPO42788")  # letter O is not allowed
    assert vin.mask("1M8GDM9AXKP042788") == "1M8GDM9A*********"
