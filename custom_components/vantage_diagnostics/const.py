"""Constants for the Vantage Diagnostics integration."""

import logging

from homeassistant.const import Platform

LOGGER = logging.getLogger(__package__)

DOMAIN = "vantage_diagnostics"

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]

# The stock integration, whose devices the entities sit on
VANTAGE_DOMAIN = "vantage"

# Stored in the config entry, the entry ID of the stock entry for the same controller
CONF_VANTAGE_ENTRY_ID = "vantage_entry_id"

# Services
SERVICE_GET_TRIGGER_HISTORY = "get_trigger_history"
SERVICE_GET_SYSTEM_LOG = "get_system_log"
SERVICE_GET_MODULE_STATUS = "get_module_status"
SERVICE_GET_FAULT_REPORT = "get_fault_report"

# Why a diagnostic service or the module status read left something unread
UNLOADED = "Not read, the integration was unloaded"

# Events
EVENT_TRIGGER = f"{DOMAIN}_trigger"
EVENT_SYSTEM_LOG = f"{DOMAIN}_system_log"

# A module fault, carrying the full report, and the module back on its bus
EVENT_MODULE_FAULT = f"{DOMAIN}_module_fault"
EVENT_MODULE_RECOVERED = f"{DOMAIN}_module_recovered"

# What started a module fault
SIGNAL_MODULE_ALERT = "module_alert"
SIGNAL_SYSTEM_LOG = "system_log"
SIGNAL_OFFLINE = "offline"
