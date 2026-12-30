"""The controller's diagnostic protocol, which aiovantage does not cover.

It extends aiovantage's config client and event stream, and is maintained here.
"""

from .diagnostic import DiagnosticInterface, EventLogEntry, ModuleInfo, SysLogEntry
from .events import (
    SystemLogReceived,
    TriggerReceived,
    subscribe_system_log,
    subscribe_triggers,
)
from .log_types import SysLogType, TriggerType

__all__ = [
    "DiagnosticInterface",
    "EventLogEntry",
    "ModuleInfo",
    "SysLogEntry",
    "SysLogType",
    "SystemLogReceived",
    "TriggerReceived",
    "TriggerType",
    "subscribe_system_log",
    "subscribe_triggers",
]
