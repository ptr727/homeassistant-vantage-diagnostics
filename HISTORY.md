# homeassistant-vantage-diagnostics

Home Assistant integration adding controller diagnostics to the Vantage InFusion integration.

## Release History

- **Version 0.2**:
  - **Breaking**: every event takes this integration's own prefix, so an automation, script or dashboard that listens for one needs the new name.
    - `vantage_trigger` is `vantage_diagnostics_trigger`.
    - `vantage_system_log` is `vantage_diagnostics_system_log`.
    - `vantage_module_fault` is `vantage_diagnostics_module_fault`.
    - `vantage_module_recovered` is `vantage_diagnostics_module_recovered`.
  - **Breaking**: re-import the **Vantage module fault** blueprint, since the earlier version listens for the old names.
  - A diagnostics download for bug reports, without the controller's address or the names in your Vantage project.
  - Home Assistant 2026.11 is the minimum version.
  - Adding this integration before the Vantage InFusion one says to set that one up first, where it failed with an unknown error.
  - The logbook no longer describes trigger and system log events recorded under the old names.
- **Version 0.1**:
  - Initial repository standup from the fleet baseline.
  - `vantage_trigger` events for each task a controller object starts, and `vantage_system_log` events for notable system log entries.
  - Logbook entries for the trigger and system log events, with a trigger also shown on its source's stock entity where it has one.
  - Module connectivity, hardware model, hardware revision, firmware version and bus error sensors, attached to the stock module devices.
  - Event stream, host and IP address sensors on the controller device.
  - The `get_trigger_history`, `get_system_log` and `get_module_status` response-only services.
  - A module fault report, fired as a `vantage_module_fault` event when a module loses a line feed or drops off its bus. A `vantage_module_recovered` event, a **Last fault** sensor per module and the `get_fault_report` service go with it.
  - A `side_effect` flag on each out-of-range and back-in-range trigger, telling a trip's side effects from genuine readings.
  - A `module_id` on each out-of-range and back-in-range trigger, naming the module its sensor sits on.
  - The **Vantage module fault** blueprint, which notifies on module faults, recoveries and genuine range readings.
