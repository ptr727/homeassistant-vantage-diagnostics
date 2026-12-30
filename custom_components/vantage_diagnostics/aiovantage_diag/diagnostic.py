"""The IDiagnostic RPC interface, as InFusion Diagnostics uses it."""

from dataclasses import dataclass, field
import datetime as dt

from aiovantage.config_client import ConfigClient


@dataclass
class EventLogEntry:
    """A trigger history entry: a source object starting a task."""

    # Kept as text, since it is the controller's local time with no offset, which the datetime converter would mark as UTC
    time_stamp: str | None = field(default=None, metadata={"name": "TimeStamp"})
    source: int | None = field(default=None, metadata={"name": "Source"})
    destination: int | None = field(default=None, metadata={"name": "Destination"})
    event: int | None = field(default=None, metadata={"name": "Event"})
    param1: int | None = field(default=None, metadata={"name": "Param1"})
    param2: int | None = field(default=None, metadata={"name": "Param2"})

    @property
    def timestamp(self) -> dt.datetime | None:
        """The time of the entry, in the controller's local time."""
        if self.time_stamp is None:
            return None

        try:
            return dt.datetime.fromisoformat(self.time_stamp)
        except ValueError:
            return None


@dataclass
class SysLogEntry:
    """A system log entry."""

    type: int | None = field(default=None, metadata={"name": "Type"})
    # Month, day and time only, eg. "01-02T03:04:05"
    time: str | None = field(default=None, metadata={"name": "Time"})
    src: str | None = field(default=None, metadata={"name": "Src"})
    msg: str | None = field(default=None, metadata={"name": "Msg"})


@dataclass
class ModuleInfo:
    """Status of a module on an enclosure's bus."""

    @dataclass
    class Status:
        """Status bytes reported by the module's processors."""

        proc0: str | None = field(default=None, metadata={"name": "Proc0"})
        proc1: str | None = field(default=None, metadata={"name": "Proc1"})

    address: int | None = field(default=None, metadata={"name": "Address"})
    vid: int | None = field(default=None, metadata={"name": "VID"})
    revision: int | None = field(default=None, metadata={"name": "Revision"})
    type: int | None = field(default=None, metadata={"name": "Type"})
    version: str | None = field(default=None, metadata={"name": "Version"})
    status: Status | None = field(default=None, metadata={"name": "Status"})
    errors: int | None = field(default=None, metadata={"name": "Errors"})
    model: str | None = field(default=None, metadata={"name": "Model"})


@dataclass
class NoParams:
    """The empty call element of a method that takes no parameters."""


@dataclass
class GetEventLog:
    """The whole trigger history."""

    # The controller only answers when an (empty) call element is sent
    call: NoParams | None = field(
        default=None, metadata={"name": "call", "type": "Element"}
    )
    result: list[EventLogEntry] | None = field(
        default_factory=list[EventLogEntry],
        metadata={"wrapper": "return", "name": "Entry", "type": "Element"},
    )


@dataclass
class GetSysLog:
    """The whole system log."""

    # The controller only answers when an (empty) call element is sent
    call: NoParams | None = field(
        default=None, metadata={"name": "call", "type": "Element"}
    )
    result: list[SysLogEntry] | None = field(
        default_factory=list[SysLogEntry],
        metadata={"wrapper": "return", "name": "Entry", "type": "Element"},
    )


@dataclass
class GetModules:
    """The modules on an enclosure's bus, by enclosure number."""

    call: int | None = field(default=None, metadata={"name": "call", "type": "Element"})
    result: list[ModuleInfo] | None = field(
        default_factory=list[ModuleInfo],
        metadata={"wrapper": "return", "name": "Module", "type": "Element"},
    )


@dataclass(kw_only=True)
class IDiagnostic:
    """The interface's methods, one of which a request carries."""

    get_event_log: GetEventLog | None = None
    get_sys_log: GetSysLog | None = None
    get_modules: GetModules | None = None


class DiagnosticInterface:
    """Wrapper for the `IDiagnostic` RPC interface.

    This is the interface InFusion Diagnostics uses for its "History" (trigger
    history) and "Log" (system log) views. Only read-only methods are wrapped.
    """

    @staticmethod
    async def get_event_log(
        client: ConfigClient, master: int | None = None
    ) -> list[EventLogEntry]:
        """Get the trigger history, oldest entry first.

        Each entry records an object (a button, timer, sensor, etc.) starting a task.

        Args:
            client: A config client instance
            master: The master number to address, defaults to the connected master

        Returns:
            A list of trigger history entries.
        """
        return await client.rpc(IDiagnostic, GetEventLog, NoParams(), master=master)

    @staticmethod
    async def get_sys_log(
        client: ConfigClient, master: int | None = None
    ) -> list[SysLogEntry]:
        """Get the system log, oldest entry first.

        Args:
            client: A config client instance
            master: The master number to address, defaults to the connected master

        Returns:
            A list of system log entries.
        """
        return await client.rpc(IDiagnostic, GetSysLog, NoParams(), master=master)

    @staticmethod
    async def get_modules(
        client: ConfigClient, enclosure: int = 1, master: int | None = None
    ) -> list[ModuleInfo]:
        """Get the status of the modules that respond on an enclosure's bus.

        Args:
            client: A config client instance
            enclosure: The enclosure number, 1 on a single enclosure system
            master: The master number to address, defaults to the connected master

        Returns:
            A list of module status objects.
        """
        return await client.rpc(IDiagnostic, GetModules, enclosure, master=master)
