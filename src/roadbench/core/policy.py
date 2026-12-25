"""Decides whether a request may reach the vehicle. Default answer: no.

Service bytes are looked up per dialect, because the same byte can be a harmless
read in one diagnostic language and a write in another.
"""

import secrets
from dataclasses import dataclass
from enum import IntEnum

from roadbench.core.errors import PolicyDenied
from roadbench.core.transport import Dialect


class Tier(IntEnum):
    READ = 0
    REVERSIBLE = 1
    ACTUATE = 2
    WRITE = 3


_OBD2 = {
    **dict.fromkeys((0x01, 0x02, 0x03, 0x06, 0x07, 0x09, 0x0A), Tier.READ),
    0x04: Tier.REVERSIBLE,
    0x08: Tier.ACTUATE,
}
_UDS = {
    **dict.fromkeys((0x19, 0x22), Tier.READ),
    **dict.fromkeys((0x14, 0x3E), Tier.REVERSIBLE),
    **dict.fromkeys((0x11, 0x28, 0x2F, 0x31, 0x85), Tier.ACTUATE),
    **dict.fromkeys((0x2E, 0x34, 0x36, 0x37, 0x3D), Tier.WRITE),
}
_HARMLESS_SESSIONS = (0x01, 0x03)  # default, extended


@dataclass(frozen=True)
class Grant:
    """One operator confirmation, for one exact request, usable once."""

    payload: bytes
    token: str


def classify(dialect: Dialect, payload: bytes) -> Tier | None:
    """Return the tier, or None when the request is unknown."""
    if not payload:
        return None
    service = payload[0]
    if dialect is Dialect.OBD2:
        return _OBD2.get(service)
    if dialect is Dialect.UDS:
        if service == 0x10:
            if len(payload) != 2:
                return None
            # A programming session stops normal ECU operation, so it counts as a write.
            harmless = payload[1] & 0x7F in _HARMLESS_SESSIONS
            return Tier.REVERSIBLE if harmless else Tier.WRITE
        return _UDS.get(service)
    return None  # GMLAN has no sourced table yet


class PolicyEngine:
    def __init__(self) -> None:
        self._open_grants: set[str] = set()

    def confirm(self, dialect: Dialect, payload: bytes) -> Grant:
        """Record that the operator confirmed this exact request."""
        if classify(dialect, payload) is not Tier.REVERSIBLE:
            raise PolicyDenied("only reversible requests can be confirmed in this version")
        grant = Grant(payload, secrets.token_hex(16))
        self._open_grants.add(grant.token)
        return grant

    def authorise(self, dialect: Dialect, payload: bytes, grant: Grant | None = None) -> Tier:
        """Return the tier when allowed, otherwise raise PolicyDenied."""
        tier = classify(dialect, payload)
        if tier is None:
            raise PolicyDenied(f"unknown {dialect.value} request {payload[:2].hex() or '(empty)'}")
        if tier is Tier.READ:
            return tier
        if tier is Tier.REVERSIBLE:
            if grant is None or grant.payload != payload or grant.token not in self._open_grants:
                raise PolicyDenied("needs a fresh confirmation for this exact request")
            self._open_grants.discard(grant.token)
            return tier
        raise PolicyDenied(f"tier {int(tier)} ({tier.name}) is not enabled in this version")
