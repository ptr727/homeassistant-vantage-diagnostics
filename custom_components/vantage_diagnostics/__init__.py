"""The Vantage Diagnostics integration, adding diagnostics to the stock Vantage one.

The stock integration installs aiovantage, so nothing here may import it at load.
Without it the config flow would not load either, and could not ask for the stock integration.
"""

from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.importlib import async_import_module
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, LOGGER, PLATFORMS
from .helpers import STORAGE_VERSION, storage_key

if TYPE_CHECKING:
    from .config_entry import VantageDiagnosticsConfigEntry

# The integration is only set up from config entries, never from YAML
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType] - cv.config_entry_only_config_schema uses bare dict


async def _async_import_setup(hass: HomeAssistant) -> None:
    """Import the setup module outside the event loop, raising ImportError without a usable aiovantage."""
    await async_import_module(hass, f"{__package__}.setup")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the response-only diagnostic services."""
    try:
        await _async_import_setup(hass)
    except ImportError as err:
        # Any other missing import is a fault the stock integration can't fix
        if (err.name or "").partition(".")[0] != "aiovantage":
            raise

        # Each entry's own setup then fails with what to install, which a failure here would hide.
        # Logged here, since Home Assistant repeats a failed import without saying what was missing.
        LOGGER.error("Failed to load the aiovantage library: %s", err)
        return True

    from .setup import async_register_services  # noqa: PLC0415

    async_register_services(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> bool:
    """Set up Vantage Diagnostics from a config entry."""
    try:
        await _async_import_setup(hass)
    except ImportError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="aiovantage_unusable"
        ) from err

    from .setup import async_start_entry  # noqa: PLC0415

    await async_start_entry(hass, entry)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> bool:
    """Unload a config entry."""
    # The platforms first, so no sensor listens and nothing polls.
    # The unload callbacks then refuse new requests, stop the coordinator and the stream, and wait for requests already sent.
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> None:
    """Remove the fault reports a deleted entry kept, since a new entry never reads them."""
    await Store[dict[str, Any]](
        hass, STORAGE_VERSION, storage_key(entry.entry_id)
    ).async_remove()
