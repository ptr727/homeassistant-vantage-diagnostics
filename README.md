# homeassistant-vantage-diagnostics <!-- omit from toc -->

Home Assistant integration adding controller diagnostics to the Vantage InFusion integration.

**This integration requires the [Vantage InFusion][vantage-integration-link] integration by loopj to be installed and set up first.**
It adds diagnostics alongside that integration and does not replace it.
It signs in to the controller by itself, so you enter the controller's login for each of the two integrations.
It installs through the Home Assistant Marketplace.

<!-- ha-marketplace:exclude-start -->

[![Open this integration in the Marketplace][marketplace-shield]][marketplace-link]

## Build and Distribution <!-- omit from toc -->

- **Source Code**: [GitHub][github-link] for source, issues, and CI/CD pipelines.
- **Versioned Releases**: [GitHub Releases][releases-link] for version-tagged source archives and the `vantage_diagnostics.zip` integration archive that the Marketplace installs.

### Build Status <!-- omit from toc -->

[![Build Status][buildstatus-shield]][actions-link]\
[![Last Commit][lastcommit-shield]][commits-link]\
[![Coverage][coverage-shield]][coverage-link]\
[![Home Assistant][haversion-shield]][haversion-link]

### Releases <!-- omit from toc -->

Releases ship on demand.

[![GitHub Release][releaseversion-shield]][releases-link]\
[![GitHub Pre-Release][prereleaseversion-shield]][releases-link]

### Release Notes <!-- omit from toc -->

**Version 0.2**:

- **Breaking**: this integration signs in to the controller by itself. After updating, Home Assistant asks for the controller's host and login. It records nothing until you enter them.
- **Breaking**: the events have new names, which start with `vantage_diagnostics_`. Update each automation that listens for one, and re-import the **Vantage module fault** blueprint.
- The blueprint's fault notification lists every load that was on. Re-import it to get this, even if you did so for an earlier 0.2 release.
- **Breaking**: Home Assistant 2026.11 and Vantage InFusion 0.16.0 are the minimum versions.
- Added a diagnostics download for bug reports.
- Adding the integration without the Vantage InFusion one says to set that one up first.

See [Release History][history] for complete release notes and older versions.

## Table of Contents <!-- omit from toc -->

- [Overview](#overview)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Events](#events)
  - [`vantage_diagnostics_trigger`](#vantage_diagnostics_trigger)
  - [`vantage_diagnostics_system_log`](#vantage_diagnostics_system_log)
  - [`vantage_diagnostics_module_fault`](#vantage_diagnostics_module_fault)
  - [`vantage_diagnostics_module_recovered`](#vantage_diagnostics_module_recovered)
- [Entities](#entities)
- [Services](#services)
- [Blueprints](#blueprints)
- [Examples](#examples)
- [Known Limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Removal](#removal)
- [Questions or Issues](#questions-or-issues)
- [Development Environment Setup](#development-environment-setup)
- [Contributing](#contributing)
- [3rd Party Tools](#3rd-party-tools)
- [License](#license)

<!-- ha-marketplace:exclude-end -->

## Overview

This integration adds controller diagnostics to a Home Assistant instance that already runs the stock Vantage InFusion integration.
The stock integration must be installed and have the controller set up first, since the entities here join the devices it creates.
This integration has a login and connections of its own, and never reads the stock integration's.
It uses the same `aiovantage` library, and needs a version that the stock integration installs from 0.16.0 on.
The controller's diagnostic protocol, which `aiovantage` does not cover, is part of this integration, in `custom_components/vantage_diagnostics/aiovantage_diag/`.
It keeps working while the stock integration reloads or fails to load.

It adds the following, each described in its own section below:

- **Events**: `vantage_diagnostics_trigger`, `vantage_diagnostics_system_log`, `vantage_diagnostics_module_fault` and `vantage_diagnostics_module_recovered`, fired on the Home Assistant event bus.
- **Entities**: diagnostic sensors on the stock integration's module and controller devices.
- **Services**: four response-only services that read the controller's trigger history, system log and module status, and return each module's last fault report.

This repository also holds automation blueprints that use them, described under [Blueprints](#blueprints).

Use it to:

- Get a notification when a module's breaker trips, naming the line feed the controller reports lost and the loads that were on.
- Find out which keypad button, timer or sensor started a task, and when.
- Watch for warnings and errors the controller logs, without opening Design Center.
- Keep a record of each module's hardware, firmware and bus errors.

## Requirements

- Home Assistant 2026.11 or later.
- The [Vantage InFusion][vantage-integration-link] integration by loopj, version 0.16.0 or later, with your controller set up in it.
- The host and login of that Vantage InFusion controller. The login can be the one the stock integration uses.
- For the trigger and system log events, controller firmware with the enhanced log.

Every module in the controller's project gets the module entities, whatever its model.
Matching loads to a line feed is known for the SDM-12 only, as [Known Limitations](#known-limitations) says.

<!-- ha-marketplace:exclude-start -->

## Installation

The Marketplace is built into Home Assistant 2026.11 and later, where it replaced HACS.

1. Install and set up the [Vantage InFusion][vantage-integration-link] integration by loopj first. Check that it shows as loaded under **Settings -> Devices & services**.
1. Open **Settings -> Marketplace** and search for **Vantage Diagnostics**. Or open it with the button below.
1. Install it. Restart Home Assistant if **Settings -> System -> Repairs** asks for it.
1. Add your controller as [Configuration](#configuration) describes.

[![Open this integration in the Marketplace][marketplace-shield]][marketplace-link]

<!-- ha-marketplace:exclude-end -->

## Configuration

Open **Settings -> Devices & services -> Add Integration** and select **Vantage Diagnostics**, or use the button below.
Home Assistant can also discover a controller on your network, and then shows **Vantage Diagnostics** there to add.

[![Add the integration to Home Assistant][configflow-shield]][configflow-link]

Setup asks for these:

| Field | What to enter |
| --- | --- |
| **Host** | The controller's IP address or host name. A discovered controller skips this |
| **Username** | A user in your Vantage project |
| **Password** | That user's password. A controller that needs no login skips both |

Use the same login as for the Vantage InFusion integration.
This integration doesn't read the login you entered there.

Setup finds the controller's device in the Vantage InFusion integration by its serial number, and stops if there is none.
Add each further controller system the same way.

To change the host or the login later, open the entry's menu and select **Reconfigure**.
If the controller refuses the login, Home Assistant asks for it again.

## Events

The trigger and system log events arrive on this integration's own event stream, which needs controller firmware with the enhanced log.
On older firmware the integration logs that no trigger or system log events will fire, and the rest of it still works.
There, only a module dropping off its bus starts a module fault.
Each event carries the `host` of the controller this integration connects to.
On a project with several masters, the stream also carries the other masters' events, and they carry that same `host`.

### `vantage_diagnostics_trigger`

Fired each time a controller object, such as a button, a timer or a sensor, starts a task.
A button with no task assigned fires nothing.

| Field | Meaning |
| --- | --- |
| `trigger_type` | The kind of trigger, such as `button_down`, `button_up` or `timer`, or `unknown_<number>` for a kind not yet known |
| `event` | The controller's raw trigger number |
| `source_id`, `source_name` | The VID and name of the object that started the task |
| `source_path` | The object's name followed by the names of the objects it sits in, such as its keypad and station |
| `task_id`, `task_name` | The VID and name of the task it started |
| `param1`, `param2` | The trigger's two parameters, whose meaning depends on its kind |
| `entity_id` | The stock integration's entity for the source object, present only when it has one, such as a dry contact. A button has none |
| `module_id` | On an `out_of_range` or `in_range` trigger only, the VID of the module the source sensor sits on, null for a sensor on no module |
| `side_effect` | On an `out_of_range` or `in_range` trigger only, whether the module losing or regaining power explains it rather than a genuine reading. See [`vantage_diagnostics_module_fault`](#vantage_diagnostics_module_fault) |

For example, a press on a keypad button might fire `trigger_type: button_down`, `source_name: Button 2`, `source_path: [Button 2, Hall Keypad]` and `task_name: Hall Lights`.

The logbook shows every trigger as `Vantage`, naming the source, the object it sits in, the task and the kind.
For example, `Button 2 on Hall Keypad started task Hall Lights (button down)`.
A trigger with an `entity_id` also shows in that entity's logbook.
A busy program can add many entries a minute.

### `vantage_diagnostics_system_log`

Fired for each notable system log entry: every warning, error and fatal entry, and the module online, offline and status entries.
Compiler warnings from a program write are dropped.
A burst of warnings of one shape fires once, then once an hour while the burst continues.

| Field | Meaning |
| --- | --- |
| `type` | The entry type, such as `warning` or `error` |
| `source` | The controller subsystem that logged it |
| `message` | The log message |
| `object_id`, `object_name` | The VID and name of the object the message names, present only when it names one |

The logbook shows each one as `Vantage`, with its type and message.
A module online or offline entry also updates that module's connectivity sensor at once.

### `vantage_diagnostics_module_fault`

Fired when a module faults, such as when its breaker trips, carrying a report of the module's state at the fault.
A fault starts with whichever of these comes first:

- The controller's system log warning that the module detected a missing line feed. The `signal` is `system_log`.
- The module's `module_alert` trigger, which the controller raises with the missing line feed in `param1`. The `signal` is `module_alert`.
- The module dropping off its bus and staying off for 30 seconds. The `signal` is `offline`. The hold keeps a program write, which re-announces each module within a few seconds, from raising a report.

The other signals of the same fault add nothing, since a trip raises all three within seconds.
A fault lasts until the module is back on its bus.
One whose module never drops off the bus ends 2 minutes after it started, so a later warning reports again.
The `module_alert` trigger fires only when the Design Center program assigns a task to the module's Alert event.
The bus drop needs a connectivity, hardware, firmware or bus error sensor enabled, since only they read the bus.
Any one of them, on any module, reads every module's enclosure.
They all start enabled, and the **Last fault** sensor alone reads nothing.
A hold that ends while the module's enclosure can't be read runs again until a read says whether the module is back.
A module already off the bus at its first read after setup holds the same way.
So a trip while Home Assistant was down still reports, timed from that read.

The event fires once the timeline is read, carrying the report as it stands then.
A trip's bus drop and side effects often arrive after that, so the event may lack them while the stored report has them.
The `get_fault_report` service returns the report as it stands now.

| Field | Meaning |
| --- | --- |
| `module_id`, `module_name` | The VID and name of the module |
| `signal` | What started the fault: `system_log`, `module_alert` or `offline` |
| `time` | When the fault started, in UTC. For a bus drop alone it is when the module dropped off |
| `line_feed`, `line_feed_name` | The number and name of the missing line feed, null when the controller named none |
| `offline` | When the module dropped off its bus during the fault, null until it does. It stays set once the module recovers |
| `recovered`, `outage` | When the module came back on its bus, and the seconds since the fault started. Null until it recovers |
| `temperature` | The module's temperature at the fault, in degrees Celsius, null where the sensor is not reporting |
| `lines` | Each line feed's number, letter, name, and last `power` and `current` reading, null where the sensor is not reporting |
| `loads` | Each load on the module, with its VID, name, `channel`, `line_feed` and last `level`. `last_on` and `last_off` are the UTC times it last turned on and off since the entry last loaded. `on_missing_line` marks the loads on the missing line feed |
| `timeline` | The controller's triggers and the module's load level changes from 30 minutes before the fault to 2 seconds after it, oldest first. Each row has its UTC `time`, its offset `t` in seconds from the fault, and its `kind`, `trigger` or `load`. At most the 60 rows nearest the fault are kept. Null until the trigger history is read. A restart or reload that cancels the read leaves it null until the entry loads again, which reads it then and fires the event. A read that fails instead, as when the controller stops answering, fires the event with the failures in `timeline_errors`. Its `timeline` then holds only what could be read, such as the module's load changes. An unexpected error while building the timeline leaves it empty instead, with that error's `master` null |
| `timeline_errors` | What could not be read for the timeline, each with its `host`, `master` and `error`. `master` is null for a failure that was not a master's. Empty when every master's history was read and the timeline was built without error. Null while `timeline` is null |
| `side_effects` | The range triggers attributed to the fault |

A sensor reading is the last value aiovantage holds when the fault starts.
A line that has just lost power may still show its last power then, since its sensor reports the loss later.
A load's level is what the controller commanded, not measured power, which the module measures per line feed only.
Which channels a line feed powers depends on the module model.
The integration knows the SDM-12, where each line feed powers three consecutive channels.
A module of another model lists its loads by channel, with a null `line_feed`.
The timeline reads the controller's whole trigger history once per fault, and takes the controller's clock to be in Home Assistant's time zone.
A load change shows only if it happened while the entry was loaded.
A reload of the entry also clears what it saw of the loads.

When a module loses power, each of its range-monitored sensors raises an out-of-range trigger, 6 to 36 seconds after the fault starts.
So each `out_of_range` and `in_range` `vantage_diagnostics_trigger` carries `side_effect`.
An `out_of_range` trigger is a side effect when its module is off the bus, or a fault started on it in the last 2 minutes.
An `in_range` trigger is a side effect when its module joined or left the bus in the last 5 minutes.
It is also one when a fault started on the module in the last 2 minutes.
A side effect joins the `side_effects` of the fault it belongs to.
That is a fault in progress, or the one a running hold goes on to start.
For `in_range` it is also a fault recovered in the last 5 minutes.
One that belongs to none, such as a sensor back in range after a drop shorter than the hold, is flagged and joins nothing.
A fault keeps at most 50.
An automation that drops each trigger with `side_effect: true` is left with the genuine readings.

The report is kept across a restart, so a fault that spans one still recovers.
The **Last fault** sensor and the `get_fault_report` service read the stored report.

### `vantage_diagnostics_module_recovered`

Fired when a faulted module comes back on its bus, such as when its breaker is reset.
A module that came back while Home Assistant was down recovers at the first bus read after the restart.
Its outage is then measured up to that read.

| Field | Meaning |
| --- | --- |
| `module_id`, `module_name` | The VID and name of the module |
| `time` | When the fault started, as in the fault event |
| `recovered` | When the module came back on its bus, in UTC |
| `outage` | The seconds from the fault's start to the module's return |

## Entities

Every entity has the diagnostic entity category and joins a device the stock integration owns, so it shows on that device's page.
Every entity starts enabled, since its value rarely changes and the module entities share one bus read.
The **Last fault** sensor never reads the bus.
The hardware model, hardware revision and firmware version sensors read the same reply as the connectivity and bus error sensors.
So while a module's connectivity or bus error sensor is enabled, they add no polling.
The host and IP address sensors never read the bus.
Re-enabling a disabled entity reloads the entry about 30 seconds later, which reads the bus once more while a module entity is enabled.

| Entity | On | What it reports |
| --- | --- | --- |
| **Connectivity** | Each module | Whether the module responds on its enclosure bus. It turns off when the module loses power, such as when its breaker trips. Its attributes hold the module's bus address and error count |
| **Hardware model** | Each module | The hardware model the module reports. The stock device's model is the Design Center object type instead |
| **Hardware revision** | Each module | The hardware revision the module reports, which changes when a module is swapped for a newer revision of the same hardware |
| **Firmware version** | Each module | The firmware version the module reports |
| **Bus errors** | Each module | How many times the module lost and regained the bus. The controller only raises this count, so the sensor has the `total_increasing` state class |
| **Last fault** | Each module | When the module last faulted, unknown until it first does. Its attributes summarize the fault: `signal`, `line_feed`, `line_feed_name`, `recovered`, `outage`, and the count of `side_effects`. The full report is too big for attributes, so it is in the event and the service |
| **Event stream** | The controller | Whether this integration's own event stream is connected |
| **Host** | The controller | The host this integration connects to, as you entered it or as it was discovered, a host name or an address |
| **IP address** | The controller | The address this integration's event stream connects to, read from its socket rather than looked up. It replaces the IP address sensor the stock integration removed. It keeps the last address while the stream is down |

The module entities read the enclosure buses every 60 seconds, and only while at least one of them is enabled.
A module online or offline log refreshes them at once.
A module missing from one read stays online until a second read confirms it.
So a module re-announcing itself after a program write does not flicker off.
While a module is off the bus, its **Connectivity** sensor is off.
While its enclosure can't be read, that sensor is unknown.
The hardware model, hardware revision, firmware version and bus error sensors keep their last values in both cases.
A restart or reload clears those values, so they are unknown until the module is next read.
All of these go unavailable while the event stream is down, or when no enclosure at all can be read.
A module deleted from the Vantage project goes unavailable at the next read.
The **Last fault** sensor reads the stored report instead, so it stays available then.

The event stream is a Host Command session that carries the trigger and system log events.
Its sensor turns off when the stream drops after setup.
If the stream can't connect at setup, the entry retries and every entity stays unavailable.
So an automation that alerts on it watches for both off and unavailable.

## Services

Each service is response-only, so call it from an automation or script with a `response_variable`, or from **Settings -> Tools -> Actions**.
Each but the fault report service reads every loaded controller, and on a project with several masters it reads each master in turn.
Every entry carries the `host` of the controller this integration connects to, which tells the controllers apart.
A trigger history or system log entry names the master it was read from in `master`.
The response holds what was read and an `errors` list naming each master or enclosure that could not be read.
The fault report service's `errors` is always empty.
The trigger history and system log services fail only when nothing at all could be read.
The module status service lists every module even when no enclosure could be read, with `online` null and the failures in `errors`.

| Service | Fields | Returns |
| --- | --- | --- |
| `vantage_diagnostics.get_trigger_history` | `limit`, entries per master, default 100 | `entries`: the trigger history, newest last, with the `vantage_diagnostics_trigger` fields other than `entity_id`, `module_id` and `side_effect`, plus `time` and `master`. Times are the controller's local time |
| `vantage_diagnostics.get_system_log` | `limit`, entries per master, default 100 | `entries`: the system log, newest last, with `time`, `master`, `type`, `source` and `message` |
| `vantage_diagnostics.get_module_status` | None | `modules`: each module with `module_id`, `module_name`, `online`, `address`, `model`, `revision`, `version`, `status` and `errors` |
| `vantage_diagnostics.get_fault_report` | `module_id`, optional | `reports`: the last fault report of the module with that VID, or of every module that has faulted. Each has the fields of [`vantage_diagnostics_module_fault`](#vantage_diagnostics_module_fault) as they stand now |

The module status service reads the bus whether or not any module entity is enabled.
Its `online` is null for a module whose enclosure could not be read.
The fault report service reads nothing from the controller, and returns an empty `reports` for a module that has not faulted.

## Blueprints

Each blueprint shows a common use of this integration's events and entities, and has its own doc.
This integration does not install them, so import each one by URL from its doc.
Each names its source, so **Re-import blueprint** in its menu fetches the latest version.

| Blueprint | What it does |
| --- | --- |
| [Vantage module fault][blueprint-module-fault] | Notifies when a module faults, such as when its breaker trips, and when it recovers. It also notifies on genuine out-of-range and back-in-range readings, and drops the readings the integration flags as side effects of a module fault. Its doc walks through a tripped module breaker |

## Examples

This automation shows a notification for each error the controller logs:

```yaml
triggers:
  - trigger: event
    event_type: vantage_diagnostics_system_log
    event_data:
      type: error
actions:
  - action: persistent_notification.create
    data:
      title: Vantage controller error
      message: "{{ trigger.event.data.message }}"
```

This script lists the modules that are off their bus:

```yaml
sequence:
  - action: vantage_diagnostics.get_module_status
    response_variable: status
  - action: persistent_notification.create
    data:
      title: Vantage modules off the bus
      message: >-
        {{ status.modules | selectattr('online', 'eq', false)
           | map(attribute='module_name') | join(', ') or 'No module found off its bus' }}
```

## Known Limitations

- It needs the devices the stock integration creates, so it can't be used without that integration.
- It opens connections of its own, on top of the stock integration's.
- Controller firmware without the enhanced log sends no trigger or system log events. The entities and services still work there.
- Triggers and log entries that happen while the event stream is down fire no events later. The `get_trigger_history` and `get_system_log` services still return them, while the controller holds them.
- Which loads a line feed powers is known for the SDM-12 only. A fault report for another module lists its loads without their line feed.
- A load's level is what the controller commanded. The modules measure power for each line feed, not for each load.
- The range triggers need monitoring set up in Design Center, and the `module_alert` trigger needs a task assigned to the module's Alert event.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| Adding it says to set up the controller in the Vantage InFusion integration first | Add that controller to the Vantage InFusion integration and wait until it shows as loaded, then add this one again |
| The entry asks for the login after an update to 0.2 | Earlier versions took it from the Vantage InFusion integration. Enter the controller's host and login once |
| The entry says the controller refused the login | The user or its password changed in your Vantage project. Select **Reconfigure** on the entry and enter the new login |
| It says this is a different controller | The host you entered belongs to another controller than the entry was set up for. Enter that controller's host |
| The entry says the Vantage InFusion entry was removed | Delete this entry, then add it again to attach it to the new one |
| Every entity is unavailable, the **Event stream** sensor included | The entry could not set up, and its line under **Settings -> Devices & services** says why. It retries by itself when the controller does not answer. The rows above cover the other reasons |
| Only the module entities are unavailable | Check the **Event stream** sensor. While it is off the controller is unreachable, and it reconnects by itself. If the controller refuses the login when it comes back, Home Assistant asks for a new one within a few minutes. While it is on, no enclosure could be read, and the Home Assistant log names the error |
| No trigger or system log events fire | The controller's firmware may lack the enhanced log. The diagnostics file shows this as `enhanced_log: false` |
| A name reads `VID` and a number | The object has no name, or the controller did not answer when it was asked. A name that could not be read is asked for again the next time it is needed |
| An automation stopped firing after an update to 0.2 | The events have new names, listed in the [Release History][history]. Re-import the blueprint if you use it |

## Removal

1. Open **Settings -> Devices & services**, select **Vantage Diagnostics**, and delete each of its entries. That also deletes their stored fault reports.
1. Open **Vantage Diagnostics** in **Settings -> Marketplace** and uninstall it.
1. Restart Home Assistant.
1. Delete or change each automation, script and dashboard that uses its events, entities or services.

The stock Vantage InFusion integration, its devices and its entities stay as they are.

## Questions or Issues

- **Bug reports**:
  - This repository takes bug reports only. See [`CONTRIBUTING.md`][contributing] for what a report needs.
  - Check the existing [Issues][issues-link] tracker for known problems.
  - If the issue is unique and a bug, file it in [Issues][issues-link], and include all pertinent steps to reproduce the issue.
  - Attach the diagnostics file to the report. Open **Settings -> Devices & services**, select this integration, and select **Download diagnostics** in the three-dot menu of its entry. The file leaves out the controller's address and the names in your Vantage project, and identifies each object by its Vantage ID (VID).
  - Attach a debug log as well when the problem can be reproduced. Open **Settings -> Devices & services**, select this integration, and select **Enable debug logging** in its three-dot menu. Reproduce the issue, select **Disable debug logging** in the same menu, and download the log. The log can hold controller addresses and the names in your Vantage project, so remove private details before you post it.

<!-- ha-marketplace:exclude-start -->

## Development Environment Setup

See [`DEVCONTAINER.md`][devcontainer] for the devcontainer and local development setup.
See [`OPERATIONS.md`][operations] for the checks to run before pushing.

## Contributing

- **Who contributes**:
  - Only a collaborator, or one of the repository's own bots, opens a pull request, per [`CONTRIBUTING.md`][contributing].
- **Branching workflow**:
  - Feature branch to `develop` via squash merge, and `develop` to `main` via merge commit.
  - See [`WORKFLOW.md`][workflow] for the release flow.
- **Code style**:
  - See [`CODESTYLE.md`][codestyle] and [`.editorconfig`][editorconfig].
  - Apply auto-fixes with `scripts/fix`, and verify with `scripts/lint`.
- **Repository setup**:
  - See [`AUDIT.md`][audit] "General Settings and Rulesets" and "Secrets" for repository configuration.

## 3rd Party Tools

The third-party tools, libraries, and actions this project depends on.

- [actionlint][actionlint-link]: GitHub Actions workflow linter.
- [aiovantage][aiovantage-link]: Async Python client for Vantage InFusion controllers.
- [Codecov][codecov-link]: Coverage reporting service.
- [CodeRabbit][coderabbit-link]: AI code review service.
- [Create Pull Request][create-pull-request-link]: GitHub action that opens a pull request from workspace changes.
- [cspell][cspell-link]: Spell checker.
- [Docker][docker-link]: Container build and runtime platform.
- [editorconfig-checker][editorconfig-checker-link]: Line-ending and whitespace linter.
- [GitHub Actions][github-actions-link]: CI and automation runner.
- [GitHub Copilot][github-copilot-link]: AI coding assistant and code reviewer.
- [GitHub Dependabot][github-dependabot-link]: Dependency update bot.
- [HACS][hacs-link]: Community store for Home Assistant custom integrations.
- [hassfest][hassfest-link]: Home Assistant integration validator.
- [Home Assistant][home-assistant-link]: Home automation platform.
- [jq][jq-link]: JSON processor.
- [markdownlint-cli2][markdownlint-cli2-link]: Markdown linter.
- [mypy][mypy-link]: Static type checker for Python.
- [Nerdbank.GitVersioning][nerdbank-gitversioning-link]: Version computation from git height.
- [Paths Filter][paths-filter-link]: GitHub action that filters jobs by changed paths.
- [pre-commit][pre-commit-link]: Git hook manager.
- [pyright][pyright-link]: Static type checker for Python.
- [pytest][pytest-link]: Test framework for Python.
- [pytest-cov][pytest-cov-link]: Coverage plugin for pytest.
- [pytest-homeassistant][pytest-homeassistant-link]: Home Assistant's test harness for custom integrations.
- [Qodo][qodo-link]: AI code review service.
- [ruff][ruff-link]: Python linter and formatter.
- [ShellCheck][shellcheck-link]: Shell script linter.
- [shfmt][shfmt-link]: Shell script formatter.
- [uv][uv-link]: Python package and project manager.

<!-- ha-marketplace:exclude-end -->

## License

Licensed under the [MIT License][license]\
[![License][license-shield]][license]

<!-- Shields -->

[buildstatus-shield]: https://img.shields.io/github/actions/workflow/status/ptr727/homeassistant-vantage-diagnostics/test-pull-request.yml?logo=github&label=Build%20Status
[configflow-shield]: https://my.home-assistant.io/badges/config_flow_start.svg
[coverage-shield]: https://img.shields.io/codecov/c/github/ptr727/homeassistant-vantage-diagnostics?logo=codecov&label=Coverage
[haversion-shield]: https://img.shields.io/badge/Home_Assistant-2026.11.0%2B-41BDF5?logo=homeassistant
[lastcommit-shield]: https://img.shields.io/github/last-commit/ptr727/homeassistant-vantage-diagnostics?logo=github&label=Last%20Commit
[license-shield]: https://img.shields.io/github/license/ptr727/homeassistant-vantage-diagnostics?label=License
[marketplace-shield]: https://my.home-assistant.io/badges/marketplace_repository.svg
[prereleaseversion-shield]: https://img.shields.io/github/v/release/ptr727/homeassistant-vantage-diagnostics?include_prereleases&filter=*-g*&label=GitHub%20Pre-Release&logo=github&color=orange
[releaseversion-shield]: https://img.shields.io/github/v/release/ptr727/homeassistant-vantage-diagnostics?logo=github&label=GitHub%20Release

<!-- Distribution -->

[actions-link]: https://github.com/ptr727/homeassistant-vantage-diagnostics/actions
[commits-link]: https://github.com/ptr727/homeassistant-vantage-diagnostics/commits/main
[github-link]: https://github.com/ptr727/homeassistant-vantage-diagnostics
[issues-link]: https://github.com/ptr727/homeassistant-vantage-diagnostics/issues
[releases-link]: https://github.com/ptr727/homeassistant-vantage-diagnostics/releases

<!-- Repo -->

[audit]: ./AUDIT.md
[blueprint-module-fault]: ./blueprints/automation/vantage_diagnostics/vantage_module_fault.md
[codestyle]: ./CODESTYLE.md
[contributing]: ./CONTRIBUTING.md
[devcontainer]: ./DEVCONTAINER.md
[editorconfig]: ./.editorconfig
[history]: ./HISTORY.md
[license]: ./LICENSE
[operations]: ./OPERATIONS.md
[workflow]: ./WORKFLOW.md

<!-- External -->

[actionlint-link]: https://github.com/rhysd/actionlint
[aiovantage-link]: https://github.com/loopj/aiovantage
[codecov-link]: https://about.codecov.io/
[coderabbit-link]: https://www.coderabbit.ai/
[configflow-link]: https://my.home-assistant.io/redirect/config_flow_start/?domain=vantage_diagnostics
[coverage-link]: https://app.codecov.io/gh/ptr727/homeassistant-vantage-diagnostics
[create-pull-request-link]: https://github.com/marketplace/actions/create-pull-request
[cspell-link]: https://cspell.org
[docker-link]: https://www.docker.com/
[editorconfig-checker-link]: https://github.com/editorconfig-checker/editorconfig-checker
[github-actions-link]: https://github.com/actions
[github-copilot-link]: https://github.com/features/copilot
[github-dependabot-link]: https://github.com/dependabot
[hacs-link]: https://hacs.xyz/
[hassfest-link]: https://github.com/home-assistant/actions
[haversion-link]: https://www.home-assistant.io/blog/categories/release-notes/
[home-assistant-link]: https://www.home-assistant.io/
[jq-link]: https://jqlang.org/
[markdownlint-cli2-link]: https://github.com/DavidAnson/markdownlint-cli2
[marketplace-link]: https://my.home-assistant.io/redirect/marketplace_repository/?owner=ptr727&repository=homeassistant-vantage-diagnostics&category=integration
[mypy-link]: https://mypy-lang.org/
[nerdbank-gitversioning-link]: https://github.com/dotnet/Nerdbank.GitVersioning
[paths-filter-link]: https://github.com/dorny/paths-filter
[pre-commit-link]: https://pre-commit.com/
[pyright-link]: https://github.com/microsoft/pyright
[pytest-cov-link]: https://github.com/pytest-dev/pytest-cov
[pytest-homeassistant-link]: https://github.com/home-assistant/core/tree/dev/packages/pytest-homeassistant
[pytest-link]: https://docs.pytest.org/
[qodo-link]: https://www.qodo.ai/
[ruff-link]: https://docs.astral.sh/ruff/
[shellcheck-link]: https://www.shellcheck.net/
[shfmt-link]: https://github.com/mvdan/sh
[uv-link]: https://docs.astral.sh/uv/
[vantage-integration-link]: https://github.com/loopj/home-assistant-vantage
