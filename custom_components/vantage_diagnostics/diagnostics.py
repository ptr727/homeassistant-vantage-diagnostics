"""The diagnostics download, for attaching to a bug report."""

from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics.util import async_redact_data  # pyright: ignore[reportUnknownVariableType] - Home Assistant's async_redact_data has an overload taking a bare Mapping
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .helpers import module_fields, parent_vid

# The aiovantage library is missing when the stock integration is, and the download still has to work then
if TYPE_CHECKING:
    from .config_entry import VantageDiagnosticsConfigEntry, VantageDiagnosticsData

# Every name in the fault reports comes from the user's project, and a read's error can quote the host.
# VIDs stay, so the parts of a report can still be matched to each other.
TO_REDACT = {
    "error",
    "host",
    "line_feed_name",
    "module_name",
    "name",
    "source_name",
    "task_name",
}


def _aiovantage_version() -> str | None:
    try:
        return version("aiovantage")
    except PackageNotFoundError:
        return None


def _modules(data: VantageDiagnosticsData) -> list[dict[str, Any]]:
    status = data.module_status
    return [
        {
            "type": type(module).__name__,
            "enclosure": parent_vid(module),
            "master": module.master,
        }
        # The hardware as last read, so a module off its bus still tells it
        | module_fields(
            module,
            status.data.is_online(module) if status.last_update_success else None,
            status.last_info.get(module.vid),
        )
        for module in data.client.modules
    ]


def _bus(data: VantageDiagnosticsData) -> dict[str, Any]:
    status = data.module_status

    # A failed read keeps the data of the one before it, and only fails when no enclosure could be read
    failed = not status.last_update_success
    read: set[int] = set() if failed else status.data.enclosures
    attempted = failed or bool(read or status.data.failed)
    enclosures = {
        vid for module in data.client.modules if (vid := parent_vid(module)) is not None
    }
    return {
        # Nothing reads the bus while every module entity is disabled
        "read_attempted": attempted,
        "enclosures_read": sorted(read),
        "enclosures_failed": sorted(enclosures - read) if attempted else [],
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> dict[str, Any]:
    """Return what the integration last saw, with nothing read from the controller."""
    result: dict[str, Any] = {
        "entry_state": entry.state.value,
        "aiovantage": await hass.async_add_executor_job(_aiovantage_version),
    }
    if entry.state is not ConfigEntryState.LOADED:
        return result

    data = entry.runtime_data
    client = data.client
    return result | {
        "event_stream": {
            "connected": data.connected,
            "enhanced_log": data.enhanced_log,
        },
        "project": {
            "masters": len(list(client.masters)),
            "peers": len(client.peers),
            "modules": len(list(client.modules)),
            "loads": len(list(client.loads)),
        },
        "bus": _bus(data),
        "modules": _modules(data),
        "fault_reports": async_redact_data(data.fault_tracker.reports(), TO_REDACT),
    }
