# homeassistant-vantage-diagnostics

Home Assistant integration adding controller diagnostics to the Vantage InFusion integration.

## Release History

- **Version 0.2**:
  - **Breaking**: this integration has a login and connections of its own, where it used those of the Vantage InFusion integration. After updating, it asks for the controller's host and login once, and records nothing until you enter them. Entities, their history and stored fault reports stay the same.
  - Setup discovers a controller on the network, and checks that the Vantage InFusion integration has the same one.
  - An entry's host and login can be changed with **Reconfigure**, and Home Assistant asks for the login again when the controller refuses it.
  - It keeps working while the Vantage InFusion integration reloads or fails to load.
  - **Breaking**: every event takes this integration's own prefix, so an automation, script or dashboard that listens for one needs the new name. The event data is unchanged.
    - `vantage_trigger` is `vantage_diagnostics_trigger`.
    - `vantage_system_log` is `vantage_diagnostics_system_log`.
    - `vantage_module_fault` is `vantage_diagnostics_module_fault`.
    - `vantage_module_recovered` is `vantage_diagnostics_module_recovered`.
  - **Breaking**: re-import the **Vantage module fault** blueprint, since the earlier version listens for the old names. The new one needs version 0.2 or later of this integration.
  - The **Vantage module fault** blueprint's fault notification lists every load on the module that was on, since one breaker can feed several line feeds. Re-import the blueprint to get this, even if you did so for an earlier 0.2 release.
  - **Breaking**: Home Assistant 2026.11 and Vantage InFusion 0.16.0 are the minimum versions.
  - A diagnostics download for bug reports, with the event stream state, module status and stored fault reports. It leaves out the controller's address and the names in your Vantage project. After a failed setup it holds the entry's state and the `aiovantage` version.
  - Adding this integration before the Vantage InFusion one says to set that one up first, where it failed with an unknown error.
  - It declares the `aiovantage` library itself, version 0.23.5 or later. Vantage InFusion 0.16.0 is the first release to install one that new.
  - The logbook no longer describes trigger and system log events recorded under the old names.
  - Listed in the Home Assistant Marketplace. Search for **Vantage Diagnostics** there to install it.
  - Marketplace categories, so its filters find this integration.
  - The README covers requirements, example automations, known limitations, troubleshooting and removal.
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
