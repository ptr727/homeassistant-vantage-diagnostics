"""Track which modules respond on each controller's enclosure bus."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import partial
import time
from typing import Any, override

from aiovantage import Vantage
from aiovantage.errors import ClientError, LoginFailedError, LoginRequiredError
from aiovantage.objects import SystemObject

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .aiovantage_diag import DiagnosticInterface, ModuleInfo
from .const import DOMAIN, LOGGER, UNLOADED
from .helpers import error_text, parent_vid
from .names import ObjectNames
from .rpc import SharedRpc

# Polled as a fallback while a sensor listens, "Module Offline/Online" system logs trigger a refresh at once
MODULE_STATUS_INTERVAL = timedelta(seconds=60)

# A program write re-announces the modules one at a time, each with a "Module Online" log.
# The read the first log triggers misses the modules not yet announced.
# The coordinator's default 10 s cooldown then held off the read the next logs asked for.
# So those modules showed off the bus for 10 s.
# Refresh soon after a log instead.
REFRESH_COOLDOWN = 1.0

# A module that answered the last read and is missing from this one is held online.
# It is read again after this delay, and reported off the bus only if it is still missing.
# A module that really lost power stays off the bus.
# A "Module Offline" log reports it at once anyway.
MISSING_CONFIRM_DELAY = 5.0

# Called with the module, whether it was last known online, None before it was first known, and whether it is online now
type TransitionListener = Callable[[SystemObject, bool | None, bool], None]


@dataclass
class ModuleStatus:
    """The modules responding on the bus, and the enclosures that could be read."""

    modules: dict[int, ModuleInfo] = field(default_factory=dict[int, ModuleInfo])
    """Responding modules, keyed by module VID."""

    enclosures: set[int] = field(default_factory=set[int])
    """VIDs of the enclosures whose bus was read."""

    failed: dict[int, str] = field(default_factory=dict[int, str])
    """Enclosures whose bus couldn't be read, keyed by VID, with the error."""

    overrides: dict[int, bool] = field(default_factory=dict[int, bool])
    """Modules whose state isn't the read's, keyed by VID, with whether they're online.

    A "Module Online/Offline" log newer than the read sets it, and so does a module held
    online while a confirming read is pending.
    """

    login_error: ClientError | None = None
    """The error of a login the controller refused, which only a new login fixes."""

    def is_online(self, module: SystemObject) -> bool | None:
        """Return whether a module responds, or None if its bus couldn't be read."""
        if (online := self.overrides.get(module.vid)) is not None:
            return online

        if parent_vid(module) not in self.enclosures:
            return None

        return module.vid in self.modules


async def read_module_status(
    vantage: Vantage, names: ObjectNames, rpc: SharedRpc
) -> ModuleStatus:
    """Read the modules responding on the bus of each enclosure holding modules."""
    # Each enclosure is addressed by its position on its master
    enclosures: dict[int, int] = {}
    for module in vantage.modules:
        if (vid := parent_vid(module)) is not None:
            enclosures[vid] = module.master

    status = ModuleStatus()
    for vid, master in enclosures.items():
        # No other enclosure can be read either once the login is refused
        if status.login_error is not None:
            status.failed[vid] = error_text(status.login_error)
            continue

        # Read each enclosure separately, so one failure doesn't hide the others
        address = None if master == vantage.master_number else master
        try:
            number = await names.position(vid)

            # The entry may have unloaded mid-read.
            # Checked after the lookup, which an unload can land in, and right before the read.
            if not rpc.usable:
                status.failed[vid] = UNLOADED
                continue

            if number is None:
                LOGGER.debug("Enclosure %d has no position, skipping", vid)
                status.failed[vid] = "Enclosure position could not be read"
                continue

            found = await rpc.run(
                partial(
                    DiagnosticInterface.get_modules,
                    vantage.config_client,
                    number,
                    master=address,
                )
            )
        except (LoginFailedError, LoginRequiredError) as err:
            status.login_error = err
            status.failed[vid] = error_text(err)
            continue
        except Exception as err:  # noqa: BLE001
            # Not a ClientError, since aiovantage can also raise decode or XML errors
            LOGGER.debug("Failed to read modules in enclosure %d: %s", vid, err)
            status.failed[vid] = UNLOADED if not rpc.usable else error_text(err)
            continue

        status.enclosures.add(vid)
        status.modules |= {info.vid: info for info in found if info.vid is not None}

    return status


class ModuleStatusCoordinator(DataUpdateCoordinator[ModuleStatus]):
    """Poll the modules that respond on the bus.

    A module missing from the bus has lost power, eg. its breaker tripped. This
    coordinator only reads the bus while a module entity listens, and the connectivity
    and bus error sensors start enabled.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry[Any],
        vantage: Vantage,
        names: ObjectNames,
        rpc: SharedRpc,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(  # pyright: ignore[reportUnknownMemberType] - Home Assistant's DataUpdateCoordinator.__init__ has a partly unknown Undefined default
            hass,
            LOGGER,
            config_entry=entry,
            name="Vantage module status",
            update_interval=MODULE_STATUS_INTERVAL,
            request_refresh_debouncer=Debouncer(
                hass, LOGGER, cooldown=REFRESH_COOLDOWN, immediate=True
            ),
        )
        self._entry = entry
        self._vantage = vantage
        self._names = names
        self._rpc = rpc

        # No bus read yet, so every module's connectivity is unknown
        self.data = ModuleStatus()

        # The last "Module Online/Offline" log of each module, keyed by VID, with whether it came online and the monotonic time it arrived
        self._logs: dict[int, tuple[bool, float]] = {}

        # Modules held online while a confirming read is pending, keyed by VID.
        # Each value is the monotonic time the read that first missed it started.
        # The confirming read has a timer of its own.
        self._held: dict[int, float] = {}
        self._cancel_confirm: CALLBACK_TYPE | None = None

        # Whether each module was last known online, keyed by VID.
        # An enclosure that can't be read leaves the last known state in place.
        self._known: dict[int, bool] = {}
        self._transition_listeners: list[TransitionListener] = []

        # The last bus status each module reported, kept while it is off the bus
        self.last_info: dict[int, ModuleInfo] = {}

    @callback
    @override
    def async_add_listener(
        self, update_callback: CALLBACK_TYPE, context: Any = None
    ) -> Callable[[], None]:
        first = not self._listeners
        remove = super().async_add_listener(update_callback, context)

        # The first sensor enabled reads the bus at once, rather than at the first poll.
        # It skips the debouncer's cooldown, so a module log soon after still refreshes.
        if first:
            self._entry.async_create_background_task(
                self.hass, self.async_refresh(), "vantage_module_status"
            )

        return remove

    @callback
    def async_add_transition_listener(
        self, listener: TransitionListener
    ) -> CALLBACK_TYPE:
        """Call a listener each time a module joins or leaves the bus.

        It is also called when a module's state is first known.
        A transition listener doesn't count as a listener, so it never makes the coordinator read the bus.
        """
        self._transition_listeners.append(listener)

        @callback
        def remove() -> None:
            self._transition_listeners.remove(listener)

        return remove

    @callback
    @override
    def async_update_listeners(self) -> None:
        self.last_info |= self.data.modules
        for module in self._vantage.modules:
            if (online := self.data.is_online(module)) is None:
                continue

            previous = self._known.get(module.vid)
            if online == previous:
                continue

            self._known[module.vid] = online
            for listener in list(self._transition_listeners):
                listener(module, previous, online)

        super().async_update_listeners()

    @callback
    def async_refresh_if_listened(self) -> None:
        """Refresh at once, but only while a sensor listens."""
        if self._listeners:
            self._entry.async_create_background_task(
                self.hass, self.async_request_refresh(), "vantage_module_status"
            )

    @callback
    def async_module_logged(self, vid: int | None, online: bool) -> None:
        """Apply a "Module Online/Offline" log at once, then read the bus."""
        if not self._listeners:
            return

        if vid is not None:
            self._logs[vid] = (online, time.monotonic())
            self._held.pop(vid, None)
            self.data = replace(
                self.data, overrides=self.data.overrides | {vid: online}
            )
            self.async_update_listeners()

        self.async_refresh_if_listened()

    @override
    async def async_shutdown(self) -> None:
        self._cancel_confirm_read()
        await super().async_shutdown()

    def _cancel_confirm_read(self) -> None:
        if self._cancel_confirm is not None:
            self._cancel_confirm()
            self._cancel_confirm = None

    @callback
    def _confirm_read(self, _now: Any) -> None:
        self._cancel_confirm = None
        self.async_refresh_if_listened()

    def _reconcile(self, status: ModuleStatus, started: float) -> ModuleStatus:
        """Apply the logs newer than a read, and hold modules it newly misses."""
        # A log that arrived after the read started is newer than what it found
        status.overrides = {
            vid: online for vid, (online, at) in self._logs.items() if at >= started
        }

        previous = self.data
        held: dict[int, float] = {}
        for module in self._vantage.modules:
            vid = module.vid
            if (
                vid in status.modules
                or vid in status.overrides
                or parent_vid(module) not in status.enclosures
            ):
                continue

            # Missing from a read when it was online, so hold it.
            # Only a read that started the full delay after the first miss confirms it.
            # A read in between, such as one the next module's log asks for, keeps holding it.
            if (since := self._held.get(vid)) is None:
                if previous.is_online(module):
                    held[vid] = started
            elif started < since + MISSING_CONFIRM_DELAY:
                held[vid] = since

        for vid in held:
            status.overrides[vid] = True

        self._held = held
        self._cancel_confirm_read()
        if held:
            LOGGER.debug("Modules %s missing from the bus, reading it again", set(held))
            delay = min(held.values()) + MISSING_CONFIRM_DELAY - time.monotonic()
            self._cancel_confirm = async_call_later(
                self.hass, max(delay, 0), self._confirm_read
            )

        return status

    async def _async_update_data(self) -> ModuleStatus:
        started = time.monotonic()
        try:
            status = await read_module_status(self._vantage, self._names, self._rpc)
        except ClientError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="module_status_failed",
                translation_placeholders={"error": error_text(err)},
            ) from err

        if status.login_error is not None:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="login_refused"
            ) from status.login_error

        # Fail the update when no enclosure could be read at all.
        # Not when the entry was unloaded mid-read, which is no failure worth an error.
        if status.failed and not status.enclosures and self._rpc.usable:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="no_enclosure_read",
                translation_placeholders={
                    "errors": "; ".join(
                        f"enclosure {vid}: {error}"
                        for vid, error in status.failed.items()
                    )
                },
            )

        return self._reconcile(status, started)
