"""Tests for the diagnostics download."""

from typing import Any
from unittest.mock import AsyncMock

from aiovantage.errors import ClientError
from aiovantage.events import Disconnected
import pytest

from custom_components.vantage_diagnostics.aiovantage_diag import ModuleInfo
from homeassistant.core import HomeAssistant

from .conftest import (
    ENCLOSURE_VID,
    HOST,
    MODULE_VID,
    PASSWORD,
    USERNAME,
    FakeEventStream,
    runtime_of,
)
from .ha_common import MockConfigEntry, get_diagnostics


async def test_loaded_entry(
    hass: HomeAssistant,
    hass_client: Any,
    config_entry: MockConfigEntry,
    fake_stream: type[FakeEventStream],
    modules_read: AsyncMock,
) -> None:
    """Test the whole download of a loaded entry with no faults."""
    modules_read.return_value = [
        ModuleInfo(
            address=1,
            vid=MODULE_VID,
            errors=2,
            model="SDM12-EM",
            revision=1,
            version="2.3",
        )
    ]
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    data = await get_diagnostics(hass, hass_client, config_entry)

    text = str(data)
    assert not [secret for secret in (HOST, USERNAME, PASSWORD) if secret in text]
    assert isinstance(data.pop("aiovantage"), str)
    assert data == {
        "entry_state": "loaded",
        "event_stream": {"connected": True, "enhanced_log": True},
        "project": {"masters": 1, "peers": 0, "modules": 1, "loads": 0},
        "bus": {
            "read_attempted": True,
            "enclosures_read": [ENCLOSURE_VID],
            "enclosures_failed": [],
        },
        "modules": [
            {
                "module_id": MODULE_VID,
                "type": "SimpleNamespace",
                "enclosure": ENCLOSURE_VID,
                "master": 1,
                "online": True,
                "address": 1,
                "model": "SDM12-EM",
                "revision": 1,
                "version": "2.3",
                "errors": 2,
            }
        ],
        "fault_reports": [],
    }


@pytest.mark.parametrize("supports_enhanced_log", [False])
async def test_failures_are_shown(
    hass: HomeAssistant,
    hass_client: Any,
    config_entry: MockConfigEntry,
    fake_stream: type[FakeEventStream],
    modules_read: AsyncMock,
) -> None:
    """Test old firmware, a lost stream and an enclosure that stopped answering, which a report is most often about."""
    modules_read.return_value = [ModuleInfo(address=1, vid=MODULE_VID, model="SDM12")]
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    modules_read.side_effect = ClientError("no answer")
    await runtime_of(config_entry).module_status.async_refresh()
    fake_stream.instances[-1].emit(Disconnected())

    data = await get_diagnostics(hass, hass_client, config_entry)

    assert data["event_stream"] == {"connected": False, "enhanced_log": False}
    assert data["bus"] == {
        "read_attempted": True,
        "enclosures_read": [],
        "enclosures_failed": [ENCLOSURE_VID],
    }
    assert data["modules"][0]["online"] is None
    assert data["modules"][0]["model"] == "SDM12"


@pytest.mark.usefixtures("entity_registry_disabled_by_default")
async def test_bus_never_read(
    hass: HomeAssistant, hass_client: Any, init_integration: MockConfigEntry
) -> None:
    """Test that a bus nothing has read isn't shown as one that answered or failed."""
    data = await get_diagnostics(hass, hass_client, init_integration)

    assert data["bus"] == {
        "read_attempted": False,
        "enclosures_read": [],
        "enclosures_failed": [],
    }
    assert data["modules"][0]["online"] is None
    assert data["modules"][0]["model"] is None


@pytest.mark.parametrize("stream_start_error", [ClientError("no answer")])
async def test_entry_that_failed_setup(
    hass: HomeAssistant,
    hass_client: Any,
    init_integration: MockConfigEntry,
) -> None:
    """Test that an entry that failed setup still has a download."""
    data = await get_diagnostics(hass, hass_client, init_integration)

    assert data["entry_state"] == "setup_retry"
    assert data.keys() == {"entry_state", "aiovantage"}
