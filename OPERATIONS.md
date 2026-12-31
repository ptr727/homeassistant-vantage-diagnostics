# Operations

This file covers how this repository is run.
It lists the checks to run before pushing and the runbooks for tasks that recur.
It also holds the local conventions that sit on top of the carried fleet rules in [`GOVERNANCE.md`](./GOVERNANCE.md).

## Local Verification

Run these checks before pushing or opening a pull request.
The `scripts/lint` command covers ruff, `mypy --strict`, and pyright, which CI also gates.

```sh
scripts/setup                 # once: provision the uv-managed .venv
scripts/fix                   # apply ruff format and ruff check --fix
scripts/lint                  # verify: ruff format --check, ruff check, mypy --strict, pyright
.venv/bin/pytest              # the test suite with branch coverage
```

The `pre-commit` hook in [`.pre-commit-config.yaml`](./.pre-commit-config.yaml) runs the same four lint checks on every commit.
It also runs the diff-scoped prose gate and the whole-tree line-ending gate.
The `scripts/setup` command enables the hook in a base clone outside a container.
For a bind-mounted checkout, enable it from the host with `python3 hub_fetch_run.py scripts/enable_hooks.py`.

## Runbooks

### Entities

Every entity this integration adds has the diagnostic entity category and sits on a device the stock integration owns.
A module entity's unique ID is `<stock entry ID>:<module VID>:<key>`, and a controller entity's is `<stock entry ID>:<master VID>:<key>`.

Every entity starts enabled.

| Key | Platform | Device |
| --- | --- | --- |
| `connectivity` | Binary sensor | Each module |
| `hardware_model` | Sensor | Each module |
| `hardware_revision` | Sensor | Each module |
| `firmware_version` | Sensor | Each module |
| `bus_errors` | Sensor | Each module |
| `last_fault` | Sensor | Each module |
| `event_stream` | Binary sensor | The controller this integration connects to |
| `host` | Sensor | The controller this integration connects to |
| `ip_address` | Sensor | The controller this integration connects to |

The module entities read the enclosure bus through one coordinator, which only polls while one of them is enabled.
Since every entity starts enabled, a new entry polls from setup.
The IP address sensor reads the event stream socket's peer at each connect, and keeps the last address while the stream is down.
Every module entity but the last fault sensor goes unavailable while the event stream is down, or when no enclosure at all can be read.
They also go unavailable once their module is gone from the project.
A module in an enclosure that can't be read keeps its last values, and its connectivity sensor turns unknown.
The last values are held in memory, so after a restart or reload they are unknown until the module is next read.
The event stream sensor turns off when the stream drops after setup.
The entry reloads if the controller answers while the stream stays down, since the stream stops trying once its login is refused.
It does not while a login request for the entry is open, since a reload would close that form.
Entering the login reloads the entry.
If the stream can't connect at setup, the entry retries and every entity stays unavailable.
So an alert on the stream watches for both off and unavailable.
The controller entities are added only when the stock integration has a device for the master this integration connects to.
The last fault sensor reads the stored fault report and never polls.

### Raise the Minimum Home Assistant Version

The minimum this integration supports is the oldest version CI tests and type-checks.
Raise it in one pull request that updates every place stating it:

- The `minimum` slot in [`.github/ha-test-versions.json`](./.github/ha-test-versions.json).
  `pytest-homeassistant` needs a release of the same number.
- The `homeassistant` field in [`hacs.json`](./hacs.json).
- The `min_version` field in each blueprint under `blueprints/`.
- The README's Home Assistant version badge, its "Requirements" section, and its release notes.
  The current entry in `HISTORY.md` states it too.
- Any code that needs the newer API.

The tests in `test_minimum_version.py` fail when `hacs.json`, a blueprint, the badge or the "Requirements" section differs from the `minimum` slot.
Nothing checks the release notes, so update those by hand.

Leave the `homeassistant==` pin in `requirements.txt` alone, since `check-ha-version.yml` moves it with the `latest-stable` slot.
Consider raising the base version in [`version.json`](./version.json) in the same change, since users on an older Home Assistant stop getting updates.

### Checking a Module After a Swap

1. Check that the module's **Hardware model**, **Hardware revision** and **Firmware version** sensors are enabled and hold values while the module still answers on the bus.
   A module already off the bus reports nothing, so `vantage_diagnostics.get_module_status` returns null for those fields.
   Its sensors still hold the last values, unless Home Assistant restarted or the entry reloaded after the module dropped off.
   Their values rarely change, so the recorder holds a value only from the last change or restart, and purges it after its keep days.
   So also note what `vantage_diagnostics.get_module_status` returns for the module, as the baseline that outlasts the recorder.
1. After the swap, compare the sensors' new values with the noted values, or with their history where the recorder still holds it.

## Backup and Recovery

Stub. This repository holds no state outside git.

## Logs and Debugging

Stub. No debugging notes have been written yet.

## Tool Usage

Stub. No repository-specific tool notes have been written yet.

## Configuration Layout

The integration lives in `custom_components/vantage_diagnostics/`.
It connects to the controller with a login of its own, and never reads the stock entry's data or client.
It needs the stock `vantage` entry for the same controller, whose devices its entities join.
Besides its client it owns a second event stream for the trigger and system log lines, which a client following object states can't parse.

- `__init__.py`: the entry points Home Assistant calls, and the migration of a version 1 entry, which has no login.
- `setup.py`: the connections, the project read, its repeat after a reprogram, the reload when the stock entry is removed, and the unload order.
- `config_flow.py`: discovery, sign-in, reauthentication and reconfiguration.
  It finds the stock entry by the controller's serial number, which the stock integration puts on its device.
- `rpc.py`: runs each request made after setup in a shielded task, so a cancelled caller never leaves a reply unread.
  It closes the config connection when the controller refuses the login, since `aiovantage` would send the next request on it without one.
  An unload waits for the requests already sent, and cancels those still running at its timeout, just before the connection closes.
- `names.py`: resolves object names, from the loaded project or by request.
- `triggers.py`, `system_log.py`, `ordered.py`: fire the `vantage_diagnostics_trigger` and `vantage_diagnostics_system_log` events in arrival order.
- `module_status.py`: reads the enclosure buses for the module entities and the status service.
  It tells the fault tracker when a module joins or leaves its bus.
- `fault_report.py`: starts a module fault from the line feed warning, the module alert or a held bus drop.
  It builds and stores the report, fires the fault and recovery events, and tags the range triggers a fault causes.
  The reports are kept in the `vantage_diagnostics.fault_reports.<entry ID>` store, which `__init__.py` deletes when the entry is deleted.
- `entity.py`: the base entities, which attach to the stock module and controller devices.
  It adds them once their device exists, and links them again when the stock integration creates a removed device anew.
- `binary_sensor.py`: the module connectivity sensors and the event stream sensor.
- `sensor.py`: the module hardware, firmware, bus error and last fault sensors and the controller host and IP address sensors.
- `diagnostic_services.py`, `module_status_service.py`, `fault_report_service.py`: the response-only services.
- `diagnostics.py`: the diagnostics download, which hides the host and every project name and keeps the VIDs.
- `logbook.py`: describes the trigger and system log events.
  `triggers.py` adds the `entity_id` of the stock entity whose unique ID is the source VID, so that entity's logbook shows the trigger too.
- `aiovantage_diag/`: the controller's diagnostic protocol, which aiovantage does not cover, built on its config client and event stream.
  It was first proposed to aiovantage as pull requests, and is maintained here instead.

Tests live in `tests/components/vantage_diagnostics/` and run against fakes of the client and the event stream.
