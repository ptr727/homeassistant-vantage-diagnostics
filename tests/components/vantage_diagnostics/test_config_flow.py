"""Tests for the Vantage Diagnostics config flow."""

from collections.abc import Generator, Mapping
from ipaddress import ip_address
from typing import Any
from unittest.mock import AsyncMock, patch

from aiovantage.discovery import VantageControllerDetails
from aiovantage.errors import ClientConnectionError
import pytest

from custom_components.vantage_diagnostics.const import (
    CONF_VANTAGE_ENTRY_ID,
    DOMAIN,
    VANTAGE_DOMAIN,
)
from homeassistant.config_entries import (
    SOURCE_IGNORE,
    SOURCE_USER,
    SOURCE_ZEROCONF,
    ConfigEntryState,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_SSL, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.selector import TextSelector  # pyright: ignore[reportUnknownVariableType] - Home Assistant's selector.SELECTORS registry returns a bare Selector
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from homeassistant.loader import async_get_integration, async_get_zeroconf

from .conftest import (
    HOST,
    PASSWORD,
    SERIAL,
    USERNAME,
    FakeClient,
    add_vantage_entry,
    make_entry,
)
from .ha_common import MockConfigEntry

pytestmark = pytest.mark.usefixtures("mock_setup_entry", "controller")

NEW_HOST = "192.0.2.30"
LOGIN = {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}


class Controller:
    """The replies of a controller to the sign-in checks."""

    def __init__(self, details: AsyncMock, valid: AsyncMock, serial: AsyncMock) -> None:
        """Hold the mocked checks."""
        self.details = details
        self.valid = valid
        self.serial = serial


@pytest.fixture
def requires_auth() -> bool:
    """Whether the controller needs a login."""
    return True


@pytest.fixture
def controller(requires_auth: bool) -> Generator[Controller]:
    """Answer the sign-in checks as a reachable controller that accepts the login."""

    async def details(host: str, **_: Any) -> VantageControllerDetails:
        return VantageControllerDetails(host, True, requires_auth)

    module = "custom_components.vantage_diagnostics.config_flow"
    with (
        patch(f"{module}.get_controller_details", side_effect=details) as get_details,
        patch(f"{module}.validate_credentials", return_value=True) as valid,
        patch(f"{module}.get_serial_from_controller", return_value=SERIAL) as serial,
    ):
        yield Controller(get_details, valid, serial)


async def configure(
    hass: HomeAssistant, result: ConfigFlowResult, user_input: dict[str, Any]
) -> ConfigFlowResult:
    """Submit a form of the flow."""
    return await hass.config_entries.flow.async_configure(  # pyright: ignore[reportUnknownMemberType] - Home Assistant's FlowManager.async_configure takes a bare dict
        result["flow_id"], user_input
    )


async def start_user(hass: HomeAssistant) -> ConfigFlowResult:
    """Start the user step."""
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def discover(
    hass: HomeAssistant, host: str = HOST, hostname: str = f"ic-ii-{SERIAL}.local."
) -> ConfigFlowResult:
    """Discover a controller on the network."""
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=ZeroconfServiceInfo(
            ip_address=ip_address(host),
            ip_addresses=[ip_address(host)],
            hostname=hostname,
            name="InFusion._secure_aci._tcp.local.",
            port=2010,
            properties={},
            type="_secure_aci._tcp.local.",
        ),
    )


def assert_form(
    result: ConfigFlowResult, step_id: str, errors: Mapping[str, str] | None = None
) -> None:
    """Check that the flow shows a form."""
    assert result.get("type") is FlowResultType.FORM
    assert result.get("step_id") == step_id
    assert (result.get("errors") or {}) == (errors or {})


def assert_abort(result: ConfigFlowResult, reason: str) -> None:
    """Check that the flow aborted."""
    assert result.get("type") is FlowResultType.ABORT
    assert result.get("reason") == reason


def suggested(result: ConfigFlowResult) -> dict[str, Any]:
    """Return the values the form is filled in with."""
    schema = result.get("data_schema")
    assert schema
    return {
        str(key): key.description["suggested_value"]
        for key in schema.schema
        if key.description
    }


def assert_created(result: ConfigFlowResult, vantage_entry: MockConfigEntry) -> None:
    """Check that the flow created an entry signed in to the stock entry's controller."""
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    assert result.get("title") == "Vantage InFusion Diagnostics"
    assert result.get("data") == {
        CONF_VANTAGE_ENTRY_ID: vantage_entry.entry_id,
        CONF_HOST: HOST,
        CONF_SSL: True,
        **LOGIN,
    }
    assert (created := result.get("result")) is not None
    assert created.unique_id == str(SERIAL)


async def test_user_flow(hass: HomeAssistant, vantage_entry: MockConfigEntry) -> None:
    """Test entering the host, then the login."""
    result = await start_user(hass)
    assert_form(result, "user")

    result = await configure(hass, result, {CONF_HOST: HOST})
    assert_form(result, "auth")
    assert suggested(result) == {CONF_USERNAME: "administrator"}

    assert_created(await configure(hass, result, LOGIN), vantage_entry)


async def test_password_is_masked_and_never_filled_in(
    hass: HomeAssistant, vantage_entry: MockConfigEntry, controller: Controller
) -> None:
    """Test that the form masks the password, and forgets it after an error."""
    controller.valid.return_value = False
    result = await configure(hass, await start_user(hass), {CONF_HOST: HOST})
    result = await configure(
        hass, result, {CONF_USERNAME: "guest", CONF_PASSWORD: PASSWORD}
    )

    assert_form(result, "auth", {"base": "invalid_auth"})
    assert suggested(result) == {CONF_USERNAME: "guest"}
    schema = result.get("data_schema")
    assert schema
    field = schema.schema[CONF_PASSWORD]
    assert isinstance(field, TextSelector)
    assert field.config["type"] == "password"  # pyright: ignore[reportUnknownMemberType] - Home Assistant's selector.SELECTORS registry returns a bare Selector


async def test_user_flow_recovers_from_errors(
    hass: HomeAssistant, vantage_entry: MockConfigEntry, controller: Controller
) -> None:
    """Test that an unreachable controller and a refused login can each be tried again."""
    answer = controller.details.side_effect
    controller.details.side_effect = [None]
    result = await configure(hass, await start_user(hass), {CONF_HOST: NEW_HOST})
    assert_form(result, "user", {"base": "cannot_connect"})
    assert suggested(result) == {CONF_HOST: NEW_HOST}

    controller.details.side_effect = answer
    result = await configure(hass, result, {CONF_HOST: HOST})
    controller.valid.side_effect = [ClientConnectionError("Lost"), False, True]
    result = await configure(hass, result, LOGIN)
    assert_form(result, "auth", {"base": "cannot_connect"})
    result = await configure(hass, result, LOGIN)
    assert_form(result, "auth", {"base": "invalid_auth"})

    assert_created(await configure(hass, result, LOGIN), vantage_entry)


async def test_serial_number_not_read(
    hass: HomeAssistant, vantage_entry: MockConfigEntry, controller: Controller
) -> None:
    """Test that a controller that can't be identified aborts the flow."""
    controller.serial.return_value = None
    result = await configure(hass, await start_user(hass), {CONF_HOST: HOST})

    assert_abort(await configure(hass, result, LOGIN), "cannot_connect")


@pytest.mark.parametrize("requires_auth", [False])
async def test_controller_without_a_login(
    hass: HomeAssistant, vantage_entry: MockConfigEntry, controller: Controller
) -> None:
    """Test that a controller that needs no login is not asked for one, and is saved with an empty one."""
    result = await configure(hass, await start_user(hass), {CONF_HOST: HOST})

    assert result.get("type") is FlowResultType.CREATE_ENTRY
    data = result.get("data")
    assert data
    assert data[CONF_USERNAME] is None
    assert data[CONF_PASSWORD] is None
    controller.valid.assert_not_called()


async def test_no_vantage_integration(hass: HomeAssistant) -> None:
    """Test that the flow asks for the stock integration before anything else."""
    assert_abort(await start_user(hass), "no_vantage_entry")


async def test_ignored_vantage_discovery(
    hass: HomeAssistant, controller: Controller
) -> None:
    """Test that a stock discovery the user ignored doesn't count as the stock integration being set up."""
    MockConfigEntry(
        domain=VANTAGE_DOMAIN, source=SOURCE_IGNORE, unique_id=str(SERIAL)
    ).add_to_hass(hass)

    assert_abort(await start_user(hass), "no_vantage_entry")
    assert_abort(await discover(hass), "no_vantage_entry")


async def test_controller_not_in_vantage(
    hass: HomeAssistant, vantage_entry: MockConfigEntry, controller: Controller
) -> None:
    """Test that a controller the stock integration doesn't have is refused."""
    controller.serial.return_value = SERIAL + 1
    result = await configure(hass, await start_user(hass), {CONF_HOST: HOST})

    assert_abort(await configure(hass, result, LOGIN), "no_vantage_entry")


async def test_stock_entry_need_not_be_loaded(
    hass: HomeAssistant, client: FakeClient
) -> None:
    """Test that a stock entry that failed to load still identifies its controller."""
    vantage_entry = add_vantage_entry(hass, client, ConfigEntryState.SETUP_RETRY)
    result = await configure(hass, await start_user(hass), {CONF_HOST: HOST})

    assert_created(await configure(hass, result, LOGIN), vantage_entry)


async def test_stock_device_without_a_serial_number(
    hass: HomeAssistant, client: FakeClient
) -> None:
    """Test that the stock entry's own ID finds a controller whose firmware gives its device no serial number."""
    vantage_entry = add_vantage_entry(hass, client)
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, vantage_entry.entry_id):
        registry.async_update_device(device.id, serial_number=None)  # pyright: ignore[reportUnknownMemberType] - Home Assistant's async_update_device has partly unknown Undefined defaults

    result = await configure(hass, await start_user(hass), {CONF_HOST: HOST})
    assert_created(await configure(hass, result, LOGIN), vantage_entry)


async def test_host_already_configured(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Test that a host that has diagnostics is refused before the login."""
    config_entry.add_to_hass(hass)

    result = await configure(hass, await start_user(hass), {CONF_HOST: HOST})

    assert_abort(result, "already_configured")


async def test_controller_already_configured(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Test that a known controller at another host is refused, and its entry takes that host."""
    config_entry.add_to_hass(hass)
    result = await configure(hass, await start_user(hass), {CONF_HOST: NEW_HOST})

    assert_abort(await configure(hass, result, LOGIN), "already_configured")
    assert config_entry.data[CONF_HOST] == NEW_HOST


async def test_system_already_configured_through_another_master(
    hass: HomeAssistant, client: FakeClient, controller: Controller
) -> None:
    """Test that a second master of a system that has diagnostics is refused."""
    second = SERIAL + 1
    client.masters.objects.append(
        type(client.masters.objects[0])(
            vid=131, name="Controller 2", number=2, serial_number=second
        )
    )
    make_entry(add_vantage_entry(hass, client)).add_to_hass(hass)

    assert_abort(
        await discover(hass, NEW_HOST, f"ic-ii-{second}.local."), "already_configured"
    )

    controller.serial.return_value = second
    result = await configure(hass, await start_user(hass), {CONF_HOST: NEW_HOST})
    assert_abort(await configure(hass, result, LOGIN), "already_configured")


async def test_discovery(hass: HomeAssistant, vantage_entry: MockConfigEntry) -> None:
    """Test that a discovered controller only asks for the login."""
    result = await discover(hass)
    assert_form(result, "auth")

    assert_created(await configure(hass, result, LOGIN), vantage_entry)


@pytest.mark.parametrize("requires_auth", [False])
async def test_discovery_without_a_login(
    hass: HomeAssistant, vantage_entry: MockConfigEntry
) -> None:
    """Test that a discovered controller that needs no login is confirmed first."""
    result = await discover(hass)
    assert_form(result, "zeroconf_confirm")

    result = await configure(hass, result, {})
    assert result.get("type") is FlowResultType.CREATE_ENTRY


async def test_discovery_of_a_controller_not_in_vantage(
    hass: HomeAssistant, controller: Controller
) -> None:
    """Test that a controller the stock integration doesn't have is not offered, nor connected to."""
    assert_abort(await discover(hass), "no_vantage_entry")
    controller.details.assert_not_called()


async def test_discovery_failures(
    hass: HomeAssistant, vantage_entry: MockConfigEntry, controller: Controller
) -> None:
    """Test that a device with no serial number, or that can't be reached, is not offered."""
    assert_abort(await discover(hass, hostname="infusion.local."), "unknown")

    controller.details.side_effect = [None]
    assert_abort(await discover(hass), "cannot_connect")


async def test_discovery_updates_the_host(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Test that a known controller found at a new address keeps its entry, which takes the address."""
    config_entry.add_to_hass(hass)

    assert_abort(await discover(hass, NEW_HOST), "already_configured")
    assert config_entry.data[CONF_HOST] == NEW_HOST


async def test_discovers_what_the_stock_integration_discovers(
    hass: HomeAssistant,
) -> None:
    """Test that Home Assistant offers both of a controller's network services to this integration."""
    integration = await async_get_integration(hass, DOMAIN)
    assert "zeroconf" in integration.dependencies

    services = await async_get_zeroconf(hass)
    for service in ("_secure_aci._tcp.local.", "_aci._tcp.local."):
        assert {"domain": DOMAIN, "name": "*infusion*"} in services[service]


async def test_reauth(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Test signing in again after the login changed, with the password left empty."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert_form(result, "reauth_confirm")
    assert suggested(result) == {CONF_HOST: HOST}

    result = await configure(hass, result, {CONF_HOST: HOST})
    assert_form(result, "auth")
    assert suggested(result) == {CONF_USERNAME: USERNAME}

    result = await configure(
        hass, result, {CONF_USERNAME: "guest", CONF_PASSWORD: "new-password"}
    )
    assert_abort(result, "reauth_successful")
    assert config_entry.data[CONF_USERNAME] == "guest"
    assert config_entry.data[CONF_PASSWORD] == "new-password"


async def test_first_login_of_a_version_1_entry(
    hass: HomeAssistant, vantage_entry: MockConfigEntry
) -> None:
    """Test that a migrated entry, which has no host or login, takes both and keeps its link."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={CONF_VANTAGE_ENTRY_ID: vantage_entry.entry_id},
        unique_id=str(SERIAL),
    )
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    assert_form(result, "reauth_confirm")
    assert suggested(result) == {}

    result = await configure(hass, result, {CONF_HOST: HOST})
    assert suggested(result) == {CONF_USERNAME: "administrator"}
    assert_abort(await configure(hass, result, LOGIN), "reauth_successful")

    assert entry.data == make_entry(vantage_entry).data


async def test_reconfigure(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Test moving an entry to a controller's new host."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    assert_form(result, "reconfigure")
    assert suggested(result) == {CONF_HOST: HOST}

    result = await configure(hass, result, {CONF_HOST: NEW_HOST})
    assert_abort(await configure(hass, result, LOGIN), "reconfigure_successful")
    assert config_entry.data[CONF_HOST] == NEW_HOST


@pytest.mark.parametrize("flow", ["reauth", "reconfigure"])
async def test_wrong_controller(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    controller: Controller,
    flow: str,
) -> None:
    """Test that an entry can't be signed in to another controller."""
    config_entry.add_to_hass(hass)
    before = dict(config_entry.data)
    start = (
        config_entry.start_reauth_flow
        if flow == "reauth"
        else config_entry.start_reconfigure_flow
    )
    controller.serial.return_value = SERIAL + 1
    result = await configure(hass, await start(hass), {CONF_HOST: NEW_HOST})

    assert_abort(await configure(hass, result, LOGIN), "unique_id_mismatch")
    assert dict(config_entry.data) == before
