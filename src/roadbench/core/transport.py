"""The contract every vehicle adapter implements."""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class Dialect(Enum):
    """Diagnostic language on a link. The same service byte differs between dialects."""

    OBD2 = "obd2"
    UDS = "uds"
    GMLAN = "gmlan"


@dataclass(frozen=True)
class LinkConfig:
    dialect: Dialect
    tx_id: int
    rx_id: int
    functional_id: int = 0x7DF


@dataclass(frozen=True)
class TransportCaps:
    name: str
    simulated: bool
    protocols: frozenset[str]
    max_payload: int
    can_listen_only: bool
    protocol: str | None = None  # in use now
    can_clear: bool = False


@dataclass(frozen=True)
class EcuReply:
    rx_id: int
    payload: bytes


class Transport(Protocol):
    """A request/response link to one ECU address on one bus."""

    @property
    def caps(self) -> TransportCaps: ...
    async def open(self, cfg: LinkConfig) -> None: ...
    async def request(self, payload: bytes, *, timeout: float) -> bytes: ...
    async def functional(self, payload: bytes, *, window: float) -> list[EcuReply]: ...
    async def battery_voltage(self) -> float | None: ...
    async def close(self) -> None: ...
