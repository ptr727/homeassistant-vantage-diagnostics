"""Tests for the controller's diagnostic protocol."""

from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from aiovantage.events import EnhancedLogReceived
import pytest

from custom_components.vantage_diagnostics.aiovantage_diag.diagnostic import (
    DiagnosticInterface,
    EventLogEntry,
    GetEventLog,
    GetModules,
    GetSysLog,
    IDiagnostic,
    NoParams,
)
from custom_components.vantage_diagnostics.aiovantage_diag.events import (
    SystemLogReceived,
    TriggerReceived,
    subscribe_system_log,
    subscribe_triggers,
)
from custom_components.vantage_diagnostics.aiovantage_diag.log_types import TriggerType


@pytest.fixture(autouse=True)
def modules_read() -> None:
    """Leave the bus read unpatched, since these tests call the interface itself."""


def test_trigger_parse() -> None:
    """Test parsing trigger lines, and rejecting lines of another shape."""
    trigger = TriggerReceived.parse("110 120 1 0 5")
    assert trigger == TriggerReceived(110, 120, 1, 0, 5)
    assert trigger
    assert trigger.trigger_type is TriggerType.BUTTON_DOWN
    assert TriggerReceived(1, 2, 99, 0, 0).trigger_type is None

    assert TriggerReceived.parse("110 120 1 0") is None
    assert TriggerReceived.parse("110 120 1 0 x") is None


def test_system_log_parse() -> None:
    """Test parsing system log lines, and rejecting lines of another shape."""
    log = SystemLogReceived.parse("3 Controller Overload (VID:102)  ")
    assert log == SystemLogReceived(3, "Controller", "Overload (VID:102)")
    assert log

    assert SystemLogReceived.parse("3 Controller") is None
    assert SystemLogReceived.parse("x Controller Hello") is None
    assert SystemLogReceived.parse("110 120 1 0 0") is None
    assert SystemLogReceived.parse("3 Object.Method status") is None


@pytest.mark.parametrize(
    ("subscribe", "log_type", "line", "parsed"),
    [
        (
            subscribe_triggers,
            "EVENT",
            "110 120 1 0 0",
            TriggerReceived(110, 120, 1, 0, 0),
        ),
        (
            subscribe_system_log,
            "SYSTEM",
            "2 Controller Task done",
            SystemLogReceived(2, "Controller", "Task done"),
        ),
    ],
)
def test_subscribe_passes_only_matching_lines(
    subscribe: Callable[..., object], log_type: str, line: str, parsed: object
) -> None:
    """Test that a subscription turns on its log type and filters what it passes."""
    stream = MagicMock()
    callback = MagicMock()

    unsubscribe = subscribe(stream, callback, peers=[2])

    args = stream.subscribe_enhanced_log.call_args
    assert args.args[1] == log_type
    assert args.kwargs == {"peers": [2]}
    assert unsubscribe is stream.subscribe_enhanced_log.return_value
    on_log = args.args[0]
    on_log(EnhancedLogReceived("not a matching line at all here"))
    callback.assert_not_called()
    on_log(EnhancedLogReceived(line))
    callback.assert_called_once_with(parsed)


def test_entry_timestamp() -> None:
    """Test reading the time of a trigger history entry."""
    assert EventLogEntry(time_stamp="2026-01-02T03:04:05").timestamp is not None
    assert EventLogEntry().timestamp is None
    assert EventLogEntry(time_stamp="bad").timestamp is None


async def test_interface_calls() -> None:
    """Test that each wrapper sends its request through the config client."""
    client = MagicMock()
    reply: list[Any] = ["reply"]
    client.rpc = AsyncMock(return_value=reply)

    assert await DiagnosticInterface.get_event_log(client, master=2) == reply
    client.rpc.assert_awaited_with(IDiagnostic, GetEventLog, NoParams(), master=2)

    assert await DiagnosticInterface.get_sys_log(client) == reply
    client.rpc.assert_awaited_with(IDiagnostic, GetSysLog, NoParams(), master=None)

    assert await DiagnosticInterface.get_modules(client, 3, master=2) == reply
    client.rpc.assert_awaited_with(IDiagnostic, GetModules, 3, master=2)
