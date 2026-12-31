"""Setup of the services and of a config entry."""

import asyncio

from aiovantage import Vantage
from aiovantage.command_client import EventStream
from aiovantage.discovery import get_controller_details
from aiovantage.errors import LoginFailedError, LoginRequiredError
from aiovantage.events import Connected, Disconnected, ObjectUpdated, Reconnected
from aiovantage.objects import Master

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_SSL, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.util.ssl import get_default_no_verify_context

from .config_entry import VantageDiagnosticsConfigEntry, VantageDiagnosticsData
from .const import CONF_VANTAGE_ENTRY_ID, DOMAIN, LOGGER, PLATFORMS, VANTAGE_DOMAIN
from .diagnostic_services import async_register_diagnostic_services
from .fault_report import FaultTracker
from .fault_report_service import async_register_fault_report_service
from .helpers import error_text, peer_address
from .module_status import ModuleStatusCoordinator
from .module_status_service import async_register_module_status_service
from .names import ObjectNames
from .rpc import SharedRpc
from .system_log import async_setup_system_log
from .triggers import async_setup_triggers

# A controller announces the start of a reprogram but not its end.
# Wait as long as the stock integration does before reading the project again.
REPROGRAM_DELAY = 30

# How often to look for the controller while the event stream is down
STREAM_CHECK_INTERVAL = 300


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the response-only diagnostic services."""
    async_register_diagnostic_services(hass)
    async_register_module_status_service(hass)
    async_register_fault_report_service(hass)


async def _load_project(client: Vantage) -> None:
    """Read the parts of the project this integration needs, and follow the states it uses."""
    # One at a time, since a failure in client.initialize() leaves its other reads running, and those open the connection again once it is closed

    # The masters announce a reprogram
    await client.masters.initialize(fetch_state=False)

    # A fault report holds the levels of the loads and sensors
    await client.loads.initialize()
    await client.omni_sensors.initialize()

    # The modules, and the usual sources of a trigger.
    # Any other object is looked up when it is named.
    for controller in (
        client.modules,
        client.stations,
        client.buttons,
        client.dry_contacts,
        client.light_sensors,
        client.temperatures,
        client.anemo_sensors,
        client.tasks,
    ):
        await controller.initialize(fetch_state=False, enable_state_monitoring=False)


async def async_start_entry(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> None:
    """Connect to the controller, and set up the platforms."""
    # The entities sit on the stock entry's devices, so without it retrying would never succeed
    vantage_entry_id: str = entry.data[CONF_VANTAGE_ENTRY_ID]
    vantage_entry = hass.config_entries.async_get_entry(vantage_entry_id)
    if vantage_entry is None or vantage_entry.domain != VANTAGE_DOMAIN:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="vantage_entry_removed"
        )

    # An entry from version 1 has none, while a controller without a login has an empty one
    if CONF_USERNAME not in entry.data:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="login_missing"
        )

    host = entry.data[CONF_HOST]
    login = (entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
    ssl = entry.data[CONF_SSL]
    client = Vantage(
        host, *login, ssl=ssl, ssl_context_factory=get_default_no_verify_context
    )
    # A stream apart from the client's, whose state handlers raise on the trigger and system log lines these subscriptions turn on
    stream = EventStream(
        host, *login, ssl=ssl, ssl_context_factory=get_default_no_verify_context
    )
    rpc = SharedRpc(client.config_client.close)
    names = ObjectNames(hass, entry, client, rpc)

    async def shutdown() -> None:
        await rpc.async_shutdown()
        client.close()

    # Home Assistant runs the unload callbacks last in, first out, and also does so if setup fails.
    # It starts each one without waiting for the one before, then waits for them all together.
    # The shutdown is registered after the stream and the coordinator, so it refuses new requests before those stop.
    entry.async_on_unload(stream.stop)
    module_status = ModuleStatusCoordinator(hass, entry, client, names, rpc)
    entry.async_on_unload(shutdown)
    fault_tracker = FaultTracker(hass, entry, client, module_status)
    await fault_tracker.async_load()
    entry.runtime_data = VantageDiagnosticsData(
        client=client,
        stream=stream,
        entry_id=entry.entry_id,
        vantage_entry_id=vantage_entry_id,
        object_names=names,
        rpc=rpc,
        module_status=module_status,
        fault_tracker=fault_tracker,
    )

    try:
        await _load_project(client)
        connection = await stream.start()
    except (LoginFailedError, LoginRequiredError) as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="login_refused"
        ) from err
    except Exception as err:
        # Any error, since aiovantage can also raise decode or XML errors, which a later read may not hit
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="connection_failed",
            translation_placeholders={"error": error_text(err)},
        ) from err

    entry.runtime_data.ip_address = peer_address(connection)
    entry.runtime_data.enhanced_log = connection.supports_enhanced_log
    fault_tracker.async_start()

    # Both are only streamed through the enhanced log
    if connection.supports_enhanced_log:
        async_setup_triggers(hass, entry)
        async_setup_system_log(hass, entry)
    else:
        LOGGER.info(
            "Controller firmware has no enhanced log, so no trigger or system log "
            "events will fire"
        )

    # The stream reconnects by itself, but gives up without an event once the controller refuses its login.
    # A controller that answers while the stream stays down needs a new setup, which asks for the login or says what is wrong.
    async def watch_stream() -> None:
        while True:
            await asyncio.sleep(STREAM_CHECK_INTERVAL)
            # A reload closes an open login form, and submitting that form reloads anyway
            if any(entry.async_get_active_flows(hass, {SOURCE_REAUTH})):
                continue
            if await get_controller_details(
                host, ssl_context_factory=get_default_no_verify_context
            ):
                LOGGER.info("The event stream has not reconnected, reloading")
                hass.config_entries.async_schedule_reload(entry.entry_id)
                return

    watcher: asyncio.Task[None] | None = None

    # Mark the module entities unavailable while the event stream is down
    def on_connection_changed(event: object) -> None:
        nonlocal watcher
        connected = not isinstance(event, Disconnected)
        entry.runtime_data.connected = connected
        if watcher is not None:
            watcher.cancel()
            watcher = None
        if not connected:
            watcher = entry.async_create_background_task(
                hass, watch_stream(), "vantage_watch_stream"
            )
        # The stream reopens the same connection, perhaps to a new address after a DHCP or DNS change
        if connected:
            entry.runtime_data.ip_address = peer_address(connection)
        async_dispatcher_send(hass, entry.runtime_data.signal_connection_changed)

    for event_type in (Connected, Reconnected, Disconnected):
        entry.async_on_unload(stream.subscribe(event_type, on_connection_changed))

    async def reload_project() -> None:
        await asyncio.sleep(REPROGRAM_DELAY)
        try:
            await rpc.run(lambda: _load_project(client))
        except Exception as err:  # noqa: BLE001
            # Not a ClientError, since aiovantage can also raise decode or XML errors
            LOGGER.warning(
                "Failed to read the reprogrammed controller, reloading: %s",
                error_text(err),
            )
            hass.config_entries.async_schedule_reload(entry.entry_id)
            return

        # Names looked up apart from the project may have changed too
        names.clear()

    def on_master_updated(event: ObjectUpdated[Master]) -> None:
        if "m_time" in event.attrs_changed:
            entry.async_create_background_task(
                hass, reload_project(), "vantage_reload_project"
            )

    entry.async_on_unload(client.masters.subscribe(ObjectUpdated, on_master_updated))

    # The entities lose their devices with the stock entry, so reload to report that at once
    @callback
    def on_entry_changed(change: ConfigEntryChange, changed: ConfigEntry) -> None:
        if change is ConfigEntryChange.REMOVED and changed.entry_id == vantage_entry_id:
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, on_entry_changed)
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
