"""The only path from the application to a vehicle adapter."""

from roadbench.core.audit import AuditLog
from roadbench.core.errors import ConnectorBusy, LinkError, PolicyDenied
from roadbench.core.policy import Grant, PolicyEngine, Tier
from roadbench.core.transport import EcuReply, LinkConfig, Transport, TransportCaps


class ConnectorLease:
    """One adapter may use the vehicle connector at a time."""

    def __init__(self) -> None:
        self._holder: object | None = None

    def acquire(self, holder: object) -> None:
        if self._holder is not None and self._holder is not holder:
            raise ConnectorBusy("another adapter is using the vehicle connector")
        self._holder = holder

    def release(self, holder: object) -> None:
        if self._holder is holder:
            self._holder = None


class GuardedTransport:
    """Checks policy, writes the audit line, then transmits. Always in that order."""

    def __init__(self, inner: Transport, policy: PolicyEngine, audit: AuditLog,
                 lease: ConnectorLease) -> None:
        self.__inner = inner
        self._policy = policy
        self._audit = audit
        self._lease = lease
        self._cfg: LinkConfig | None = None

    @property
    def caps(self) -> TransportCaps:
        return self.__inner.caps

    async def open(self, cfg: LinkConfig) -> None:
        self._lease.acquire(self)
        try:
            await self.__inner.open(cfg)
        except BaseException:
            self._lease.release(self)
            raise
        self._cfg = cfg

    async def close(self) -> None:
        self._cfg = None
        try:
            await self.__inner.close()
        finally:
            self._lease.release(self)

    def confirm(self, payload: bytes) -> Grant:
        return self._policy.confirm(self._link().dialect, payload)

    async def request(self, payload: bytes, *, timeout: float = 1.0,
                      grant: Grant | None = None) -> bytes:
        self._check(payload, grant)
        return await self.__inner.request(payload, timeout=timeout)

    async def functional(self, payload: bytes, *, window: float = 0.2,
                         grant: Grant | None = None) -> list[EcuReply]:
        self._check(payload, grant)
        return await self.__inner.functional(payload, window=window)

    async def battery_voltage(self) -> float | None:
        self._link()
        return await self.__inner.battery_voltage()

    def _link(self) -> LinkConfig:
        if self._cfg is None:
            raise LinkError("link is not open")
        return self._cfg

    def _check(self, payload: bytes, grant: Grant | None) -> None:
        dialect = self._link().dialect
        try:
            tier = self._policy.authorise(dialect, payload, grant)
        except PolicyDenied as e:
            self._audit.record(dialect=dialect.value, payload=payload, outcome="denied",
                               detail=str(e))
            raise
        if tier is not Tier.READ:
            self._audit.record(dialect=dialect.value, payload=payload, outcome="allowed",
                               detail=tier.name)
