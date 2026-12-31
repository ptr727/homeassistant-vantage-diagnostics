"""Tests for setting up and unloading the Vantage Diagnostics integration."""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from aiovantage.discovery import VantageControllerDetails
from aiovantage.errors import (
    ClientConnectionError,
    LoginFailedError,
    LoginRequiredError,
)
from aiovantage.events import Connected, Disconnected, ObjectUpdated, Reconnected
import pytest

from custom_components.vantage_diagnostics.const import (
    CONF_VANTAGE_ENTRY_ID,
    DOMAIN,
    SERVICE_GET_MODULE_STATUS,
    SERVICE_GET_SYSTEM_LOG,
    SERVICE_GET_TRIGGER_HISTORY,
)
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.loader import IntegrationNotFound, async_get_integration
from homeassistant.setup import async_setup_component
from homeassistant.util.ssl import get_default_no_verify_context

from .conftest import (
    HOST,
    PASSWORD,
    SERIAL,
    USERNAME,
    FakeClient,
    FakeEventStream,
    add_vantage_entry,
    make_entry,
    runtime_of,
)
from .ha_common import MockConfigEntry


def state_of(entry: MockConfigEntry) -> ConfigEntryState:
    """Return the entry's state, which mypy would otherwise keep narrowed to an earlier one."""
    return entry.state


async def test_loads_without_vantage_integration(hass: HomeAssistant) -> None:
    """Test that the domain sets up with no vantage integration installed at all."""
    # Not installed, as distinct from installed but not loaded
    with pytest.raises(IntegrationNotFound):
        await async_get_integration(hass, "vantage")

    integration = await async_get_integration(hass, DOMAIN)
    assert integration.after_dependencies == ["vantage"]

    assert await async_setup_component(hass, DOMAIN, {})
    assert "vantage" not in hass.config.components
    assert hass.services.has_service(DOMAIN, SERVICE_GET_SYSTEM_LOG)


async def test_entry_without_vantage_entry(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that an entry whose stock entry is gone fails, and says why."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={CONF_VANTAGE_ENTRY_ID: "missing"},
        unique_id="missing",
    )
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "delete this entry and add it again" in (entry.reason or "")


async def test_entry_whose_vantage_entry_was_deleted(
    hass: HomeAssistant, vantage_entry: MockConfigEntry
) -> None:
    """Test that a deleted stock entry is an error, not a retry that never succeeds, for a version 1 entry too."""
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_VANTAGE_ENTRY_ID: vantage_entry.entry_id}
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_remove(vantage_entry.entry_id)

    assert not await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "delete this entry and add it again" in (entry.reason or "")


@pytest.mark.parametrize(
    "state", [ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY]
)
async def test_connects_with_its_own_login(
    hass: HomeAssistant,
    client: FakeClient,
    fake_stream: type[FakeEventStream],
    vantage_class: MagicMock,
    state: ConfigEntryState,
) -> None:
    """Test that the client and the stream use this entry's login, whatever state the stock entry is in."""
    entry = make_entry(add_vantage_entry(hass, client, state))
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)

    settings = {"ssl": True, "ssl_context_factory": get_default_no_verify_context}
    vantage_class.assert_called_once_with(HOST, USERNAME, PASSWORD, **settings)
    assert len(fake_stream.instances) == 1
    assert fake_stream.instances[0].args == (HOST, USERNAME, PASSWORD)
    assert fake_stream.instances[0].kwargs == settings


@pytest.mark.usefixtures("init_integration")
async def test_follows_only_the_states_it_needs(client: FakeClient) -> None:
    """Test that only the states a fault report and a reprogram need are read or followed."""
    client.masters.initialize.assert_awaited_once_with(fetch_state=False)
    client.loads.initialize.assert_awaited_once_with()
    client.omni_sensors.initialize.assert_awaited_once_with()
    for controller in (client.modules, client.buttons, client.tasks):
        controller.initialize.assert_awaited_once_with(
            fetch_state=False, enable_state_monitoring=False
        )


async def test_failed_read_stops_the_others(
    hass: HomeAssistant, config_entry: MockConfigEntry, client: FakeClient
) -> None:
    """Test that nothing is read once a read fails, which would connect again after the close."""
    client.loads.initialize.side_effect = ClientConnectionError("Timeout")
    config_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(config_entry.entry_id)

    client.masters.initialize.assert_awaited_once()
    client.omni_sensors.initialize.assert_not_called()
    client.modules.initialize.assert_not_called()


@pytest.mark.parametrize("fails", ["project", "stream"])
@pytest.mark.parametrize(
    ("error", "state", "reason"),
    [
        (
            ClientConnectionError("Refused"),
            ConfigEntryState.SETUP_RETRY,
            "Failed to connect to the controller: Refused",
        ),
        (
            ValueError("Bad XML"),
            ConfigEntryState.SETUP_RETRY,
            "Failed to connect to the controller: Bad XML",
        ),
        (
            LoginFailedError("Bad login"),
            ConfigEntryState.SETUP_ERROR,
            "The controller refused the login",
        ),
        (
            LoginRequiredError("Login first"),
            ConfigEntryState.SETUP_ERROR,
            "The controller refused the login",
        ),
    ],
)
async def test_connection_failure(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    client: FakeClient,
    fake_stream: type[FakeEventStream],
    fails: str,
    error: Exception,
    state: ConfigEntryState,
    reason: str,
) -> None:
    """Test that a failed connection retries, a refused login asks for it again, and both close everything."""
    if fails == "project":
        client.masters.initialize.side_effect = error
    else:
        fake_stream.start_error = error
    config_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is state
    assert config_entry.reason == reason
    client.close.assert_called_once_with()
    fake_stream.instances[0].stop.assert_called_once()
    reauth = any(config_entry.async_get_active_flows(hass, {SOURCE_REAUTH}))
    assert reauth is (state is ConfigEntryState.SETUP_ERROR)


async def test_loads_with_a_replaced_login(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_stream: type[FakeEventStream],
    vantage_class: MagicMock,
) -> None:
    """Test that the entry loads once the login the controller refused is replaced."""
    fake_stream.start_error = LoginFailedError("Bad login")
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    fake_stream.start_error = None
    (form,) = config_entry.async_get_active_flows(hass, {SOURCE_REAUTH})
    controller = VantageControllerDetails(HOST, supports_ssl=True, requires_auth=True)
    flow = "custom_components.vantage_diagnostics.config_flow"
    with (
        patch(f"{flow}.get_controller_details", return_value=controller),
        patch(f"{flow}.validate_credentials", return_value=True),
        patch(f"{flow}.get_serial_from_controller", return_value=SERIAL),
    ):
        for user_input in (
            {CONF_HOST: HOST},
            {CONF_USERNAME: "guest", CONF_PASSWORD: "new-password"},
        ):
            await hass.config_entries.flow.async_configure(form["flow_id"], user_input)  # pyright: ignore[reportUnknownMemberType] - Home Assistant's FlowManager.async_configure takes a bare dict
        await hass.async_block_till_done()

    assert state_of(config_entry) is ConfigEntryState.LOADED
    assert vantage_class.call_args.args[:3] == (HOST, "guest", "new-password")
    assert not any(config_entry.async_get_active_flows(hass, {SOURCE_REAUTH}))


async def test_version_1_entry_asks_for_the_login(
    hass: HomeAssistant, vantage_entry: MockConfigEntry, vantage_class: MagicMock
) -> None:
    """Test that an entry from version 1 keeps its ID and link, and connects only once signed in."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        data={CONF_VANTAGE_ENTRY_ID: vantage_entry.entry_id},
        unique_id=vantage_entry.entry_id,
    )
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 2
    assert entry.unique_id == str(SERIAL)
    assert dict(entry.data) == {CONF_VANTAGE_ENTRY_ID: vantage_entry.entry_id}
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "Enter the controller's login" in (entry.reason or "")
    assert any(entry.async_get_active_flows(hass, {SOURCE_REAUTH}))
    vantage_class.assert_not_called()


async def test_subscribes_to_both_logs(
    init_integration: MockConfigEntry,
    fake_stream: type[FakeEventStream],
    client: FakeClient,
) -> None:
    """Test that both log types are subscribed, for the connected master and peers."""
    stream = fake_stream.instances[0]
    assert [types for _callback, types in stream.log_subscriptions] == [
        ("EVENT",),
        ("SYSTEM",),
    ]
    assert stream.peers_seen == [client.peers, client.peers]
    assert init_integration.state is ConfigEntryState.LOADED


@pytest.mark.parametrize("supports_enhanced_log", [False])
async def test_no_enhanced_log(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_stream: type[FakeEventStream],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that firmware without the enhanced log subscribes to neither log."""
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert fake_stream.instances[0].log_subscriptions == []
    assert "no enhanced log" in caplog.text
    assert config_entry.state is ConfigEntryState.LOADED


async def test_unload_closes_connections(
    hass: HomeAssistant,
    client: FakeClient,
    init_integration: MockConfigEntry,
    fake_stream: type[FakeEventStream],
) -> None:
    """Test that an unload closes the client and stream, and drops the subscriptions."""
    client.close.assert_not_called()
    stream = fake_stream.instances[0]
    rpc = runtime_of(init_integration).rpc

    assert await hass.config_entries.async_unload(init_integration.entry_id)

    assert init_integration.state is ConfigEntryState.NOT_LOADED
    stream.stop.assert_called_once()
    client.close.assert_called_once_with()
    assert stream.unsubscribe.call_count >= 2
    assert not rpc.usable


async def test_stock_entry_reload_leaves_ours_loaded(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    vantage_entry: MockConfigEntry,
    client: FakeClient,
) -> None:
    """Test that the stock entry reloading or failing leaves this one connected."""
    vantage_entry.mock_state(hass, ConfigEntryState.NOT_LOADED)
    vantage_entry.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    await hass.async_block_till_done()

    assert init_integration.state is ConfigEntryState.LOADED
    client.close.assert_not_called()


async def test_stock_entry_removed_while_loaded(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    vantage_entry: MockConfigEntry,
) -> None:
    """Test that removing the stock entry is reported at once, since the entities lose their devices."""
    await hass.config_entries.async_remove(vantage_entry.entry_id)
    await hass.async_block_till_done()

    assert init_integration.state is ConfigEntryState.SETUP_ERROR
    assert "was removed" in (init_integration.reason or "")


async def test_connection_events_set_availability(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_stream: type[FakeEventStream],
) -> None:
    """Test that the connection events of the stream update the connected flag."""
    stream = fake_stream.instances[0]
    runtime_data = runtime_of(init_integration)

    stream.emit(Disconnected())
    assert not runtime_data.connected
    stream.emit(Reconnected())
    assert runtime_data.connected
    stream.emit(Disconnected())
    stream.emit(Connected())
    assert runtime_data.connected


MODULE = "custom_components.vantage_diagnostics.setup"


async def test_login_refused_while_reconnecting(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_stream: type[FakeEventStream],
) -> None:
    """Test that a login refused after a disconnect is asked for once the controller answers again."""
    fake_stream.start_error = LoginFailedError("Bad login")
    controller = VantageControllerDetails(HOST, supports_ssl=True, requires_auth=True)
    with (
        patch(f"{MODULE}.STREAM_CHECK_INTERVAL", 0),
        patch(
            f"{MODULE}.get_controller_details", side_effect=[None, controller]
        ) as details,
    ):
        fake_stream.instances[0].emit(Disconnected())
        await hass.async_block_till_done(wait_background_tasks=True)

    assert details.await_count == 2
    assert state_of(init_integration) is ConfigEntryState.SETUP_ERROR
    assert any(init_integration.async_get_active_flows(hass, {SOURCE_REAUTH}))


async def test_open_login_form_is_left_alone(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_stream: type[FakeEventStream],
) -> None:
    """Test that the entry reloads for a lost stream only once no login form is open."""
    form = await init_integration.start_reauth_flow(hass)
    controller = VantageControllerDetails(HOST, supports_ssl=True, requires_auth=True)
    with (
        patch(f"{MODULE}.STREAM_CHECK_INTERVAL", 0),
        patch(f"{MODULE}.get_controller_details", return_value=controller) as details,
    ):
        fake_stream.instances[0].emit(Disconnected())
        for _ in range(10):
            await asyncio.sleep(0)
        details.assert_not_called()
        assert any(init_integration.async_get_active_flows(hass, {SOURCE_REAUTH}))

        hass.config_entries.flow.async_abort(form["flow_id"])
        await hass.async_block_till_done(wait_background_tasks=True)

    details.assert_awaited_once()
    assert len(fake_stream.instances) == 2


async def test_reconnected_stream_is_left_alone(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    fake_stream: type[FakeEventStream],
) -> None:
    """Test that nothing looks for the controller once the stream has reconnected."""
    with (
        patch(f"{MODULE}.STREAM_CHECK_INTERVAL", 0),
        patch(f"{MODULE}.get_controller_details") as details,
    ):
        fake_stream.instances[0].emit(Disconnected())
        fake_stream.instances[0].emit(Reconnected())
        await hass.async_block_till_done(wait_background_tasks=True)

    details.assert_not_called()
    assert len(fake_stream.instances) == 1


async def reprogram(hass: HomeAssistant, client: FakeClient) -> list[float]:
    """Announce a reprogram, and return the waits before the project was read again."""
    sleeps: list[float] = []

    async def no_sleep(delay: float) -> None:
        # The test harness itself yields with no delay
        if delay:
            sleeps.append(delay)

    with patch("custom_components.vantage_diagnostics.setup.asyncio.sleep", no_sleep):
        client.masters.fire(
            ObjectUpdated(obj=SimpleNamespace(), attrs_changed=["m_time"])
        )
        await hass.async_block_till_done(wait_background_tasks=True)
    return sleeps


async def test_project_read_again_after_reprogram(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    client: FakeClient,
) -> None:
    """Test that a reprogram reads the project again, then forgets the looked up names."""
    names = runtime_of(init_integration).object_names
    assert await names.name(201) == "Enclosure 1"
    assert 201 in names.cache

    # Another change is no reprogram
    client.masters.fire(ObjectUpdated(obj=SimpleNamespace(), attrs_changed=["name"]))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert 201 in names.cache
    assert client.masters.initialize.await_count == 1

    assert await reprogram(hass, client) == [30]

    assert client.masters.initialize.await_count == 2
    assert client.loads.initialize.await_count == 2
    assert 201 not in names.cache
    assert init_integration.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    "error", [ClientConnectionError("Lost"), ValueError("Bad XML")]
)
async def test_failed_read_after_reprogram_reloads(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    client: FakeClient,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    """Test that a project that can't be read after a reprogram reloads the entry, rather than staying out of date."""
    client.masters.initialize.side_effect = [error, None]

    await reprogram(hass, client)

    assert f"reloading: {error}" in caplog.text
    client.close.assert_called_once_with()
    assert client.masters.initialize.await_count == 3
    assert init_integration.state is ConfigEntryState.LOADED


async def test_unload_while_reading_after_reprogram(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    client: FakeClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that an unload during the read after a reprogram doesn't load the entry again."""
    stuck = asyncio.Event()

    async def wait(**_: bool) -> None:
        await stuck.wait()

    client.masters.initialize.side_effect = wait
    with (
        patch("custom_components.vantage_diagnostics.setup.REPROGRAM_DELAY", 0),
        patch("custom_components.vantage_diagnostics.rpc.SHUTDOWN_TIMEOUT", 0),
    ):
        client.masters.fire(
            ObjectUpdated(obj=SimpleNamespace(), attrs_changed=["m_time"])
        )
        for _ in range(5):
            await asyncio.sleep(0)
        assert client.masters.initialize.await_count == 2
        assert await hass.config_entries.async_unload(init_integration.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert init_integration.state is ConfigEntryState.NOT_LOADED
    assert "reloading" not in caplog.text


@pytest.mark.parametrize(
    ("service", "data"),
    [
        (SERVICE_GET_TRIGGER_HISTORY, {}),
        (SERVICE_GET_SYSTEM_LOG, {}),
        (SERVICE_GET_MODULE_STATUS, {}),
    ],
)
async def test_services_without_any_entry(
    hass: HomeAssistant, service: str, data: dict[str, int]
) -> None:
    """Test that no service crashes when no vantage entry is loaded."""
    assert await async_setup_component(hass, DOMAIN, {})

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, service, data, blocking=True, return_response=True
        )

    assert err.value.translation_key == "not_loaded"
    assert err.value.translation_domain == DOMAIN
