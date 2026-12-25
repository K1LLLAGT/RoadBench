"""The only place adapters are created. Everything returned is guarded."""

from roadbench.adapters.canboard import CanBoardTransport, CanBus
from roadbench.adapters.detect import SerialAdapter
from roadbench.adapters.mongoose import Cable, MongooseTransport
from roadbench.adapters.obdlink import ObdLinkTransport
from roadbench.adapters.simulated import SimulatedTransport, SimulatedVehicle
from roadbench.core.audit import AuditLog
from roadbench.core.errors import LinkError
from roadbench.core.guard import ConnectorLease, GuardedTransport
from roadbench.core.policy import PolicyEngine


def simulated(vehicle: SimulatedVehicle, audit: AuditLog, lease: ConnectorLease
              ) -> GuardedTransport:
    return GuardedTransport(SimulatedTransport(vehicle), PolicyEngine(), audit, lease)


def mongoose(cable: Cable, audit: AuditLog, lease: ConnectorLease) -> GuardedTransport:
    return GuardedTransport(MongooseTransport(cable), PolicyEngine(), audit, lease)


def adapter(found: Cable | SerialAdapter, audit: AuditLog, lease: ConnectorLease
            ) -> GuardedTransport:
    """Whichever cable was found."""
    if isinstance(found, Cable):
        return mongoose(found, audit, lease)
    if found.problem:
        raise LinkError(found.problem)
    return GuardedTransport(ObdLinkTransport(found.open_port), PolicyEngine(), audit, lease)


def can_board(bus: CanBus, audit: AuditLog, lease: ConnectorLease) -> GuardedTransport:
    return GuardedTransport(CanBoardTransport(bus), PolicyEngine(), audit, lease)
