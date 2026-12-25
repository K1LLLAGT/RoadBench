"""VIN check digit (49 CFR 565) and masking."""

_VALUES = dict(zip("ABCDEFGHJKLMNPRSTUVWXYZ",
                   (1, 2, 3, 4, 5, 6, 7, 8, 1, 2, 3, 4, 5, 7, 9, 2, 3, 4, 5, 6, 7, 8, 9),
                   strict=True))
_VALUES.update({str(d): d for d in range(10)})
_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)


def is_well_formed(vin: str) -> bool:
    return len(vin) == 17 and all(c in _VALUES for c in vin)


def check_digit_ok(vin: str) -> bool:
    """North American rule. Vehicles built for other markets may fail and still be genuine."""
    if not is_well_formed(vin):
        return False
    rest = sum(_VALUES[c] * w for c, w in zip(vin, _WEIGHTS, strict=True)) % 11
    return vin[8] == ("X" if rest == 10 else str(rest))


def mask(vin: str) -> str:
    """Hide the part that identifies one car."""
    return vin[:8] + "*" * max(0, len(vin) - 8)
