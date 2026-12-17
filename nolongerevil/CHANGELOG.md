# Changelog

All notable changes to this project will be documented in this file.

## [0.0.8.2] - Dec 17, 2026 (efikkert fork)

### A setpoint from Home Assistant can no longer be silently lost

On 2026-12-16 HA set the Nest back from 72°F to 68°F. The server and HA showed 68, but the thermostat kept heating to 72 for three hours. The push to the device was lost, and the device's next PUT then marked it up to date: the PUT reply carries only a timestamp, newer than the command's. After that every subscribe saw matching timestamps, so the command was never re-sent.

### Fixed

- **Server changes are tracked until the device confirms them.** Every change pushed to a device (commands from MQTT or the control API) is remembered per bucket. It clears when the device subscribes with a timestamp at or past it, which it can only get from a push carrying the values.
- **While a change is unconfirmed, PUT replies hold the device's timestamp back** to just before it, including on CAS conflicts. The device still looks behind, so its next subscribe (within about 5 minutes) receives the bucket with the change. A lost push now delays a setpoint by minutes instead of dropping it.
- A newer change made on the device itself still wins, and confirms.
- Logs `holding the device's timestamp back` when this happens and `confirmed server change` when it clears.

### Tests

- `tests/test_lost_setpoint.py` replays the Dec 16 sequence; it fails on 0.0.8.1.

---

## [0.0.8.1] - Oct 22, 2026 (efikkert fork)

### Eco and auto-away show up in Home Assistant

The thermostat card now shows what the Nest is actually doing in Eco, and its preset ends Eco. Tested against a Nest Learning Thermostat on firmware 5.9.4-5 that syncs no structure bucket.

### Changed

- **Preset follows the device's Eco state**: `auto-eco` (the thermostat's own auto-away) reads as **away**, `manual-eco` as **eco**, `schedule` as **home**. Before, auto-eco read as home while the device held its Eco temperature.
- **Preset commands write `device.eco`** (new `set_eco_mode` command): **home** ends any Eco, including auto-eco. **away** and **eco** start manual Eco. Presets no longer write `structure.manual_eco_all`, which has no effect on a device that never syncs a structure bucket.
- **Target shows the Eco temperature during Eco** (`away_temperature_low`/`high`), not the schedule target the device is ignoring.
- **Setting a temperature during Eco ends Eco first**, so the new target takes effect instead of being silently overridden.
- **Occupancy reads `shared.auto_away`** (non-zero = away). It used to read device fields that never changed.
- **"Eco Mode" binary sensor renamed "Leaf"**: it was always the leaf icon, not Eco.
- **Time to Target publishes 0** when the target is reached, instead of sticking at the last value.

### Added

- **Eco sensor** (`sensor.nest_<serial>_eco_mode`): schedule / auto-eco / manual-eco.
- **`raw_command_allowlist` option**: raw MQTT writes (`<prefix>/<serial>/<bucket>/<field>/set`) are limited to the listed `<bucket>.<field>` entries. Default `device.eco`; `*` restores the old allow-everything behavior; empty turns raw writes off. Unrestricted writes could reach fields like `device.auto_away_reset`, which wipes the thermostat's Auto-Away learning.

### Internal

- The server is vendored in `nolongerevil/server` (at upstream `bca8781`) instead of a submodule, so the fork's patches are what the Supervisor builds.

---

## [0.0.8] - Mar 31, 2026

### Network Scanner and Device Credentials

Added local network scanning to discover and configure Nest devices from the dashboard, and surface each device's `api_key` for local API access.

### Added

- **Network Scanner**: scan your local /24 subnet from the dashboard to discover unconfigured Nest devices and automatically configure them to your HA add-on in one click
- **Device Credentials**: each thermostat's `api_key` is now captured from Basic Auth on first connection and displayed in the dashboard, making local API configuration straightforward
- **`require_device_pairing` option**: control whether devices must complete entry key pairing before transport access (default: false)
- **`panel_title` config**: customizable ingress panel title ("NLE Thermostats")

---

## [0.0.7] - Dec 11, 2025

### Frontend Consolidation

Migrated backend server from Node.js/TypeScript to Python for improved maintainability and performance.
Eliminated the Node.js frontend entirely by consolidating all functionality into the Python server.

### Changed

- Web UI now served directly from Python server on port 8082
- Removed Node.js/npm from Docker image
- MQTT and user initialization moved to Python server startup

### Removed

- Entire `frontend/` directory
- Node.js runtime dependency

### Added

- Health check endpoint at `/health`

### Technical Details

- Web UI served via aiohttp from `routes/control/templates/index.html`
- Ingress path injected via `data-ingress-path` attribute on body tag

## [0.0.7] - Dec 6, 2025

### Device Availability Tracking and MQTT State Management Improvements

## Overview

Implements device availability tracking via watchdog, fixes MQTT fan mode handling, and corrects HVAC state reporting for Home Assistant integration.

### Device Availability Watchdog

**New `DeviceAvailabilityWatchdog` service:**

- Tracks device connectivity via `/entry` endpoints, PUT requests, and active SUBSCRIBE connections
- 5-minute timeout (300s) with 30-second check interval
- All devices start as unavailable until first activity
- Integrates with `IntegrationManager` to notify integrations of availability changes
- Monitors active long-polling subscriptions via `SubscriptionManager.getActiveSerials()`

### MQTT Integration Fixes

#### Fan Mode State Management

**Problem:** Fan mode was reverting in HA UI due to race conditions between MQTT commands and thermostat SUBSCRIBE responses.

- Atomic multi-field updates via new `updateDeviceFields()` method
- Immediate state republish after command execution (`publishHomeAssistantState()`)
- Created `deriveFanMode()` helper that prioritizes commanded state over physical state
- Fan on: sets `fan_control_state=true`, `fan_timer_active=true`, `fan_timer_timeout=(now+3600s)`
- Fan off: sets all three fields to false/0

#### HVAC Action & State Reporting

**Fixed incorrect state field lookups:**

- HVAC hardware state (`hvac_heater_state`, `hvac_ac_state`, `hvac_fan_state`) moved from `device.{serial}` to correct location in `shared.{serial}`
- Updated `deriveHvacAction()`, `isHeatingActive()`, `isCoolingActive()` helpers
- Added detailed logging for HVAC action and fan mode derivation

#### Home Assistant Discovery

**Dynamic temperature topic configuration:**

- `heat_cool` mode: only publishes `temperature_high` and `temperature_low` topics
- `heat`/`cool`/`off` modes: only publishes single `temperature` topic
- Discovery now republished on every state update to ensure config matches current mode
- Prevents HA errors when switching between single-setpoint and range modes

### Fan Timer Preservation Logic

**Enhanced `fanTimer.ts` to handle explicit fan-off commands:**

- New `isExplicitlyTurningOffFan()` check prevents preservation when device sends `fan_timer_timeout: 0` or `fan_control_state: false`
- Preservation logic now takes incoming values into account, not just existing state
- Fixes issue where thermostat's manual fan-off was being overridden by stale server state

### Subscription Management

**Removed automatic subscription timeout:**

- `SUBSCRIPTION_TIMEOUT_MS` now defaults to `Number.POSITIVE_INFINITY` (disabled)
- Allows thermostat to maintain long-polling connections indefinitely
- Prevents server from prematurely closing connections and forcing thermostat into PUT-only mode
- Enhanced logging with timestamps for subscription lifecycle events

### Upload Route

**Fixed log directory creation:**

- `handleUpload()` now ensures `DEBUG_LOGS_DIR` exists before writing
- Allows upload logs to work even when `DEBUG_LOGGING=false`

## [0.0.6] - 2025

### Added

- Device deletion from web UI
- DELETE /api/devices/:serial endpoint for removing device ownership
- Automatic Home Assistant discovery cleanup when device is deleted

## [0.0.5] - 2025

### Changed

- Repository restructured for Home Assistant add-on store compatibility
- Add-on moved to `nolongerevil/` subdirectory for proper repository format
- Improved CI/CD pipeline with multi-architecture builds (amd64, aarch64)
- Removed deprecated architectures (armhf, armv7, i386) per Home Assistant 2025.12
- Removed `hassio_role` config (uses default value)
- Added Home Assistant add-on linter to CI
- Updated documentation with installation badges and quick-install button
- Added `url` and `panel_icon` to config

### Added

- Manual MQTT broker configuration (mqtt_host, mqtt_port, mqtt_user, mqtt_password)
- Fallback to Supervisor MQTT auto-discovery when manual config not provided
- `repository.yaml` for add-on store discovery
- `DOCS.md` for in-app documentation
- `CONTRIBUTING.md` for developer guidelines
- One-click installation button in README
- Add-on icon and logo

### Fixed

- Fixed MQTT integration not loading (getAllEnabledMqttIntegrations was returning null)
- Fixed hardcoded log values in mqtt-init.ts

## [0.0.4] - 2025

### Fixed

- Linter errors resolved
- Removed `dist` folder from Git tracking

## [0.0.3] - 2025

### Added

- Initial public release
- SQLite backend support
- MQTT discovery integration
- Device registration via entry keys
- Web UI for device management
