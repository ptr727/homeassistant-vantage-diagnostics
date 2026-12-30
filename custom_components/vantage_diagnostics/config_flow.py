"""Config flow for the Vantage Diagnostics integration."""

from collections.abc import Mapping
from typing import Any, override

from aiovantage.discovery import (
    VantageControllerDetails,
    get_controller_details,
    get_serial_from_controller,
    get_serial_from_hostname,
    validate_credentials,
)
from aiovantage.errors import ClientConnectionError
import probatio as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_SSL, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.selector import (
    TextSelector,  # pyright: ignore[reportUnknownVariableType] - Home Assistant's selector.SELECTORS registry returns a bare Selector
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from homeassistant.util.ssl import get_default_no_verify_context

from .const import CONF_VANTAGE_ENTRY_ID, DOMAIN, VANTAGE_DOMAIN

HOST_SCHEMA = vol.Schema({vol.Required(CONF_HOST): str})

AUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)

DEFAULT_USERNAME = "administrator"


@callback
def _stock_entry(hass: HomeAssistant, serial_number: str) -> ConfigEntry[Any] | None:
    """Return the stock entry of the controller, if there is one."""
    # The entry's unique ID is the serial number of the master it connects to.
    # The other masters of the system are known by their devices.
    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(
        VANTAGE_DOMAIN, include_ignore=False
    ):
        if entry.unique_id == serial_number or any(
            device.serial_number == serial_number
            for device in dr.async_entries_for_config_entry(registry, entry.entry_id)
        ):
            return entry
    return None


class VantageDiagnosticsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Sign in to a controller the stock Vantage integration has set up."""

    VERSION = 2

    _controller: VantageControllerDetails
    _username: str | None = None
    _password: str | None = None

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the controller's host."""
        if not self.hass.config_entries.async_entries(
            VANTAGE_DOMAIN, include_ignore=False
        ):
            return self.async_abort(reason="no_vantage_entry")

        return await self._async_step_host("user", user_input)

    @override
    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Offer a discovered controller the stock integration has set up."""
        serial_number = get_serial_from_hostname(discovery_info.hostname)
        if serial_number is None:
            return self.async_abort(reason="unknown")

        # Follow a known controller to its new address
        await self.async_set_unique_id(serial_number)
        self._abort_if_unique_id_configured(updates={CONF_HOST: discovery_info.host})

        self._free_stock_entry(serial_number)

        controller = await get_controller_details(
            discovery_info.host, ssl_context_factory=get_default_no_verify_context
        )
        if controller is None:
            return self.async_abort(reason="cannot_connect")

        self._controller = controller
        if controller.requires_auth:
            return await self.async_step_auth()
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm a discovered controller that needs no login."""
        if user_input is None:
            return self.async_show_form(
                step_id="zeroconf_confirm",
                description_placeholders={"host": self._controller.host},
            )

        return await self._async_finish()

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Ask for the login again, or for the first time after an update from version 1."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the controller's host, which an entry from version 1 lacks."""
        return await self._async_step_host("reauth_confirm", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the controller's host and login."""
        return await self._async_step_host("reconfigure", user_input)

    async def _async_step_host(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Ask for the host, then for the login if the controller there needs one."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if self.source == SOURCE_USER:
                self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})

            controller = await get_controller_details(
                user_input[CONF_HOST], ssl_context_factory=get_default_no_verify_context
            )
            if controller is not None:
                self._controller = controller
                if controller.requires_auth:
                    return await self.async_step_auth()
                return await self._async_finish()

            errors["base"] = "cannot_connect"

        entry = self._existing_entry()
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                HOST_SCHEMA, user_input or (entry.data if entry else {})
            ),
            errors=errors,
        )

    async def async_step_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the controller's login."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                valid = await validate_credentials(
                    self._controller.host,
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                    ssl=self._controller.supports_ssl,
                    ssl_context_factory=get_default_no_verify_context,
                )
            except ClientConnectionError:
                errors["base"] = "cannot_connect"
            else:
                if valid:
                    self._username = user_input[CONF_USERNAME]
                    self._password = user_input[CONF_PASSWORD]
                    return await self._async_finish()

                errors["base"] = "invalid_auth"

        # The username only, so a password never goes back into the form
        entry = self._existing_entry()
        username = (user_input or (entry.data if entry else {})).get(CONF_USERNAME)
        return self.async_show_form(
            step_id="auth",
            data_schema=self.add_suggested_values_to_schema(
                AUTH_SCHEMA, {CONF_USERNAME: username or DEFAULT_USERNAME}
            ),
            errors=errors,
            description_placeholders={"host": self._controller.host},
        )

    async def _async_finish(self) -> ConfigFlowResult:
        """Identify the controller by its serial number, then save the entry."""
        serial = await get_serial_from_controller(
            self._controller.host,
            self._username,
            self._password,
            ssl=self._controller.supports_ssl,
            ssl_context_factory=get_default_no_verify_context,
        )
        if serial is None:
            return self.async_abort(reason="cannot_connect")

        serial_number = str(serial)
        data = {
            CONF_HOST: self._controller.host,
            CONF_SSL: self._controller.supports_ssl,
            CONF_USERNAME: self._username,
            CONF_PASSWORD: self._password,
        }
        await self.async_set_unique_id(serial_number, raise_on_progress=False)

        if (entry := self._existing_entry()) is not None:
            self._abort_if_unique_id_mismatch()
            return self.async_update_reload_and_abort(  # pyright: ignore[reportUnknownMemberType] - Home Assistant's async_update_reload_and_abort has partly unknown Undefined defaults
                entry, data_updates=data
            )

        self._abort_if_unique_id_configured(updates={CONF_HOST: self._controller.host})
        vantage_entry = self._free_stock_entry(serial_number)
        return self.async_create_entry(
            title=f"{vantage_entry.title} Diagnostics",
            data={CONF_VANTAGE_ENTRY_ID: vantage_entry.entry_id, **data},
        )

    @callback
    def _existing_entry(self) -> ConfigEntry[Any] | None:
        """Return the entry being signed in again or reconfigured, if any."""
        if self.source == SOURCE_REAUTH:
            return self._get_reauth_entry()
        if self.source == SOURCE_RECONFIGURE:
            return self._get_reconfigure_entry()
        return None

    @callback
    def _free_stock_entry(self, serial_number: str) -> ConfigEntry[Any]:
        """Return the controller's stock entry, or abort if it has none or it has diagnostics already."""
        vantage_entry = _stock_entry(self.hass, serial_number)
        if vantage_entry is None:
            raise AbortFlow("no_vantage_entry")

        # Every master of a system is discovered separately, and the stock entry covers them all
        self._async_abort_entries_match({CONF_VANTAGE_ENTRY_ID: vantage_entry.entry_id})
        return vantage_entry
