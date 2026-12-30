"""The Vantage Diagnostics integration, adding diagnostics to the stock Vantage one."""

from typing import Any

from homeassistant.core import HomeAssistant
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .config_entry import VantageDiagnosticsConfigEntry
from .const import CONF_VANTAGE_ENTRY_ID, DOMAIN, PLATFORMS
from .helpers import STORAGE_VERSION, storage_key
from .setup import async_register_services, async_start_entry

# The integration is only set up from config entries, never from YAML
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType] - cv.config_entry_only_config_schema uses bare dict


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the response-only diagnostic services."""
    async_register_services(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> bool:
    """Set up Vantage Diagnostics from a config entry."""
    await async_start_entry(hass, entry)
    return True


async def async_migrate_entry(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> bool:
    """Identify a version 1 entry by its controller, leaving its setup to ask for the login."""
    # The stock entry's unique ID is the serial number of the controller it connects to.
    # Setup reports a stock entry that is gone.
    stock = hass.config_entries.async_get_entry(entry.data[CONF_VANTAGE_ENTRY_ID])
    hass.config_entries.async_update_entry(  # pyright: ignore[reportUnknownMemberType] - Home Assistant's async_update_entry has a partly unknown Undefined default
        entry, unique_id=stock.unique_id if stock else entry.unique_id, version=2
    )
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> bool:
    """Unload a config entry."""
    # The platforms first, so no sensor listens and nothing polls.
    # The unload callbacks then refuse new requests, stop the coordinator and the stream, and close the client once requests already sent have finished.
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> None:
    """Remove the fault reports a deleted entry kept, since a new entry never reads them."""
    await Store[dict[str, Any]](
        hass, STORAGE_VERSION, storage_key(entry.entry_id)
    ).async_remove()
