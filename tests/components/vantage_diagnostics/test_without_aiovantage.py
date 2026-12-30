"""Tests for a Home Assistant without the stock integration, and so without aiovantage."""

from collections.abc import Generator
from importlib.metadata import PackageNotFoundError
import sys
from typing import Any
from unittest.mock import patch

import pytest

import custom_components
from custom_components.vantage_diagnostics.const import (
    CONF_VANTAGE_ENTRY_ID,
    DOMAIN,
    SERVICE_GET_MODULE_STATUS,
)
from homeassistant.config_entries import HANDLERS, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from .conftest import FakeClient, add_vantage_entry
from .ha_common import MockConfigEntry, get_diagnostics

PACKAGE = f"custom_components.{DOMAIN}"


@pytest.fixture(autouse=True)
def without_aiovantage(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """Import the integration afresh, with aiovantage not installed."""
    # The fresh import replaces the package's attribute and flow handler too, so put each back afterwards
    monkeypatch.setattr(custom_components, DOMAIN, getattr(custom_components, DOMAIN))
    # A None entry makes Python raise ModuleNotFoundError for the name
    with patch.dict(HANDLERS), patch.dict(sys.modules, {"aiovantage": None}):
        for name in list(sys.modules):
            if name.startswith("aiovantage.") or f"{name}.".startswith(f"{PACKAGE}."):
                del sys.modules[name]
        yield


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return an entry whose stock entry is still there, with its integration uninstalled."""
    vantage_entry = add_vantage_entry(hass, FakeClient(), ConfigEntryState.SETUP_ERROR)
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_VANTAGE_ENTRY_ID: vantage_entry.entry_id}
    )
    entry.add_to_hass(hass)
    return entry


async def test_flow_asks_for_the_stock_integration(hass: HomeAssistant) -> None:
    """Test that adding the integration first says to set up the stock one."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )

    assert result.get("type") is FlowResultType.ABORT
    assert result.get("reason") == "no_vantage_entry"


async def test_entry_asks_for_the_stock_integration(
    hass: HomeAssistant, entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that an entry left behind says what to install, and the log what is missing."""
    assert not await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.reason == (
        "Install or update the Vantage InFusion integration, then restart Home Assistant"
    )
    assert "Failed to load the aiovantage library: import of aiovantage" in caplog.text
    assert not hass.services.has_service(DOMAIN, SERVICE_GET_MODULE_STATUS)


async def test_entry_can_be_deleted(
    hass: HomeAssistant, entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Test that deleting a left-behind entry still deletes its stored fault reports."""
    key = f"{DOMAIN}.fault_reports.{entry.entry_id}"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": {}}

    await hass.config_entries.async_remove(entry.entry_id)

    assert key not in hass_storage


async def test_domain_sets_up(hass: HomeAssistant) -> None:
    """Test that the domain itself sets up, so its entries can say what is wrong."""
    assert await async_setup_component(hass, DOMAIN, {})


async def test_other_import_error_is_not_blamed_on_the_stock_integration(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Test that a name Home Assistant dropped fails the setup, rather than asking for aiovantage."""
    with patch(
        f"{PACKAGE}.async_import_module",
        side_effect=ImportError("cannot import name", name="homeassistant.helpers"),
    ):
        assert not await async_setup_component(hass, DOMAIN, {})

    assert "Vantage InFusion" not in (entry.reason or "")


async def test_entry_has_a_diagnostics_download(
    hass: HomeAssistant, hass_client: Any, entry: MockConfigEntry
) -> None:
    """Test that the download says aiovantage is missing, the likely cause of the report."""
    assert not await hass.config_entries.async_setup(entry.entry_id)

    # Loads the platform, which imports the name patched next
    await get_diagnostics(hass, hass_client, entry)
    with patch(f"{PACKAGE}.diagnostics.version", side_effect=PackageNotFoundError):
        data = await get_diagnostics(hass, hass_client, entry)

    assert data == {"entry_state": "setup_error", "aiovantage": None}
