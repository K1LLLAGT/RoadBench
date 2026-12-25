"""Typed errors. Callers never have to parse messages."""


class RoadbenchError(Exception):
    """Base class."""


class NotSupported(RoadbenchError):
    """Not built yet, or not possible with this adapter or vehicle."""


class PolicyDenied(RoadbenchError):
    """The safety policy refused a request. Nothing was transmitted."""


class LinkError(RoadbenchError):
    """The adapter or the vehicle connection failed."""


class EcuTimeout(LinkError):
    """The ECU did not answer in time."""


class ConnectorBusy(LinkError):
    """Another adapter already holds the vehicle connector."""


class DecodeError(RoadbenchError):
    """A reply was malformed."""


class NegativeResponse(RoadbenchError):
    """The ECU refused a request."""

    def __init__(self, service: int, code: int) -> None:
        super().__init__(f"service {service:02X} refused, code {code:02X}")
        self.service = service
        self.code = code
