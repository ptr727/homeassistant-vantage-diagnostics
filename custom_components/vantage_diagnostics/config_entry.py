"""Vantage Diagnostics config entry."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from aiovantage import Vantage
from aiovantage.command_client import EventStream

from homeassistant.config_entries import ConfigEntry

from .const import DOMAIN
from .module_status import ModuleStatusCoordinator
from .names import ObjectNames
from .rpc import SharedRpc

# The fault tracker reads the trigger history through a service module, which needs this one
if TYPE_CHECKING:
    from .fault_report import FaultTracker

type VantageDiagnosticsConfigEntry = ConfigEntry[VantageDiagnosticsData]


@dataclass
class VantageDiagnosticsData:
    """Runtime data for a Vantage Diagnostics config entry."""

    client: Vantage
    """This integration's own client, holding the project."""

    stream: EventStream
    """The event stream of the trigger and system logs, apart from the client's."""

    entry_id: str
    """The ID of this config entry."""

    vantage_entry_id: str
    """The ID of the stock config entry whose devices the entities sit on."""

    object_names: ObjectNames
    rpc: SharedRpc
    module_status: ModuleStatusCoordinator
    fault_tracker: FaultTracker
    connected: bool = True
    enhanced_log: bool = False
    """Whether the controller's firmware streams the trigger and system log events."""

    ip_address: str | None = None
    """The address the event stream's socket connects to, kept while the stream is down."""

    @property
    def signal_connection_changed(self) -> str:
        """Dispatcher signal sent when the event stream is lost or restored."""
        return f"{DOMAIN}_connection_changed_{self.entry_id}"
