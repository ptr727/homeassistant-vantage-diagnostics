"""Re-export the Home Assistant test helpers from one place."""

from typing import Any

from pytest_homeassistant.common import (  # pyright: ignore[reportMissingTypeStubs] - pytest_homeassistant.common ships no type information
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    mock_component,
)
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType] - pytest_homeassistant ships no type information

from homeassistant.core import HomeAssistant

__all__ = [
    "MockConfigEntry",
    "async_capture_events",
    "async_fire_time_changed",
    "get_diagnostics",
    "mock_component",
]


async def get_diagnostics(
    hass: HomeAssistant, hass_client: Any, entry: MockConfigEntry
) -> dict[str, Any]:
    """Return what the integration adds to an entry's diagnostics download."""
    data: dict[str, Any] = await get_diagnostics_for_config_entry(
        hass, hass_client, entry
    )
    return data
