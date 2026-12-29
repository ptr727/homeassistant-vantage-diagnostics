"""The diagnostics download, for attaching to a bug report."""

from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics.util import async_redact_data  # pyright: ignore[reportUnknownVariableType] - Home Assistant's async_redact_data has an overload taking a bare Mapping
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .helpers import parent_vid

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
    status = data.module_status.data
    modules: list[dict[str, Any]] = []
    for module in data.client.modules:
        info = data.module_status.last_info.get(module.vid)
        modules.append(
            {
                "module_id": module.vid,
                "type": type(module).__name__,
                "enclosure": parent_vid(module),
                "master": module.master,
                # None when the module's enclosure couldn't be read
                "online": status.is_online(module),
                # As last read, so a module off its bus still tells its hardware
                "address": info.address if info else None,
                "model": info.model if info else None,
                "revision": info.revision if info else None,
                "version": info.version if info else None,
                "errors": info.errors if info else None,
            }
        )
    return modules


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
    status = data.module_status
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
        "bus": {
            "last_read_succeeded": status.last_update_success,
            "enclosures_read": sorted(status.data.enclosures),
            "enclosures_failed": sorted(status.data.failed),
        },
        "modules": _modules(data),
        "fault_reports": async_redact_data(data.fault_tracker.reports(), TO_REDACT),
    }
