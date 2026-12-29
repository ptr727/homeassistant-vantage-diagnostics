"""Describe the Vantage trigger and system log events in the logbook."""

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook.const import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, EVENT_SYSTEM_LOG, EVENT_TRIGGER, VANTAGE_DOMAIN


def trigger_message(data: dict[str, Any]) -> str:
    """Build the logbook message for a trigger, eg. "Button 2 on Hall Keypad started task Hall Lights (button down)"."""
    source = data["source_name"]
    if parents := data["source_path"][1:]:
        source = f"{source} on {parents[0]}"

    message = f"{source} started task {data['task_name']}"
    if (trigger_type := data["trigger_type"]) != "unknown":
        message = f"{message} ({trigger_type.replace('_', ' ')})"
    return message


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[
        [str, str, Callable[[Event[Any]], dict[str, str]]], None
    ],
) -> None:
    """Describe triggers and notable system logs, eg. "Warning: Overload (VID:120)"."""

    @callback
    def describe_trigger(event: Event[Any]) -> dict[str, str]:
        described = {
            LOGBOOK_ENTRY_NAME: "Vantage",
            LOGBOOK_ENTRY_MESSAGE: trigger_message(event.data),
        }
        if entity_id := event.data.get("entity_id"):
            described[LOGBOOK_ENTRY_ENTITY_ID] = str(entity_id)
        return described

    @callback
    def describe_system_log(event: Event[Any]) -> dict[str, str]:
        data = event.data
        return {
            LOGBOOK_ENTRY_NAME: "Vantage",
            LOGBOOK_ENTRY_MESSAGE: f"{data['type'].capitalize()}: {data['message']}",
        }

    # An entity's logbook only asks for the events of its own entry's domain, and the source entity is the stock one's
    async_describe_event(VANTAGE_DOMAIN, EVENT_TRIGGER, describe_trigger)
    async_describe_event(DOMAIN, EVENT_SYSTEM_LOG, describe_system_log)
