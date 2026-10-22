"""MQTT integration helper functions."""

import time
from typing import Any

from nolongerevil.lib.consts import (
    HA_MODE_TO_NEST,
    NEST_MODE_TO_HA,
    HaAction,
    HaFanMode,
    HaMode,
    HaPreset,
    NestEcoMode,
    NestMode,
)

# where_id to human-readable room name mapping
# Nest uses UUID-based where_id values
WHERE_ID_NAMES: dict[str, str] = {
    "00000000-0000-0000-0000-000100000000": "Entryway",
    "00000000-0000-0000-0000-000100000001": "Basement",
    "00000000-0000-0000-0000-000100000002": "Hallway",
    "00000000-0000-0000-0000-000100000003": "Den",
    "00000000-0000-0000-0000-000100000004": "Attic",
    "00000000-0000-0000-0000-000100000005": "Master Bedroom",
    "00000000-0000-0000-0000-000100000006": "Downstairs",
    "00000000-0000-0000-0000-000100000007": "Garage",
    "00000000-0000-0000-0000-000100000009": "Bathroom",
    "00000000-0000-0000-0000-00010000000a": "Kitchen",
    "00000000-0000-0000-0000-00010000000b": "Family Room",
    "00000000-0000-0000-0000-00010000000c": "Living Room",
    "00000000-0000-0000-0000-00010000000d": "Bedroom",
    "00000000-0000-0000-0000-00010000000e": "Office",
    "00000000-0000-0000-0000-00010000000f": "Upstairs",
    "00000000-0000-0000-0000-000100000010": "Dining Room",
    "00000000-0000-0000-0000-000100000011": "Backyard",
    "00000000-0000-0000-0000-000100000012": "Driveway",
    "00000000-0000-0000-0000-000100000013": "Front Yard",
    "00000000-0000-0000-0000-000100000014": "Outside",
    "00000000-0000-0000-0000-000100000015": "Guest House",
    "00000000-0000-0000-0000-000100000016": "Shed",
    "00000000-0000-0000-0000-000100000017": "Deck",
    "00000000-0000-0000-0000-000100000018": "Patio",
    "00000000-0000-0000-0000-00010000001a": "Guest Room",
    "00000000-0000-0000-0000-00010000001b": "Front Door",
    "00000000-0000-0000-0000-00010000001c": "Side Door",
    "00000000-0000-0000-0000-00010000001d": "Back Door",
}


def get_device_name(
    device_values: dict[str, Any], shared_values: dict[str, Any], serial: str
) -> str:
    """Get human-readable device name.

    Args:
        device_values: Device object values
        shared_values: Shared object values
        serial: Device serial as fallback

    Returns:
        Device name
    """
    # Try label first (user-set name)
    if shared_values.get("label"):
        return str(shared_values["label"])

    # Try name field
    if shared_values.get("name"):
        return str(shared_values["name"])

    # Try where_id (room name) - with lookup
    where_id = device_values.get("where_id")
    if where_id and isinstance(where_id, str) and where_id in WHERE_ID_NAMES:
        return WHERE_ID_NAMES[where_id]

    # Fallback to serial
    return serial


def celsius_to_fahrenheit(celsius: float) -> float:
    """Convert Celsius to Fahrenheit."""
    return (celsius * 9 / 5) + 32


def fahrenheit_to_celsius(fahrenheit: float) -> float:
    """Convert Fahrenheit to Celsius."""
    return (fahrenheit - 32) * 5 / 9


def nest_mode_to_ha(nest_mode: str | NestMode | None) -> HaMode:
    """Convert Nest mode to Home Assistant mode.

    Args:
        nest_mode: Nest temperature type

    Returns:
        Home Assistant HVAC mode
    """
    if not nest_mode:
        return HaMode.OFF

    # Handle string aliases before enum conversion
    if isinstance(nest_mode, str):
        # "heat-cool" is an alias for "range"
        if nest_mode == "heat-cool":
            nest_mode = NestMode.RANGE
        else:
            try:
                nest_mode = NestMode(nest_mode)
            except ValueError:
                return HaMode.OFF

    return NEST_MODE_TO_HA.get(nest_mode, HaMode.OFF)


def ha_mode_to_nest(ha_mode: str | HaMode | None) -> NestMode:
    """Convert Home Assistant mode to Nest mode.

    Args:
        ha_mode: Home Assistant HVAC mode (string or HaMode enum)

    Returns:
        Nest temperature type
    """
    if not ha_mode:
        return NestMode.OFF

    # Convert string to HaMode if needed
    if isinstance(ha_mode, str):
        try:
            ha_mode = HaMode(ha_mode)
        except ValueError:
            return NestMode.OFF

    return HA_MODE_TO_NEST.get(ha_mode, NestMode.OFF)


def derive_hvac_action(device_values: dict[str, Any], shared_values: dict[str, Any]) -> HaAction:
    """Derive current HVAC action from device state.

    IMPORTANT: HVAC state fields (hvac_heater_state, hvac_ac_state, etc.)
    are in the SHARED object, not the device object!

    Args:
        device_values: Device object values
        shared_values: Shared object values

    Returns:
        HVAC action
    """
    # Mode comes from shared object
    mode = shared_values.get("target_temperature_type", NestMode.OFF)

    if mode == NestMode.OFF:
        return HaAction.OFF

    # Check heating states (from shared object)
    is_heating = (
        shared_values.get("hvac_heater_state")
        or shared_values.get("hvac_heat_x2_state")
        or shared_values.get("hvac_heat_x3_state")
        or shared_values.get("hvac_aux_heater_state")
        or shared_values.get("hvac_alt_heat_state")
    )

    if is_heating:
        return HaAction.HEATING

    # Check cooling states (from shared object)
    is_cooling = (
        shared_values.get("hvac_ac_state")
        or shared_values.get("hvac_cool_x2_state")
        or shared_values.get("hvac_cool_x3_state")
    )

    if is_cooling:
        return HaAction.COOLING

    # Check fan running (use commanded state, not physical state)
    now_seconds = int(time.time())
    fan_timeout = device_values.get("fan_timer_timeout", 0)
    has_fan_timer = isinstance(fan_timeout, (int, float)) and fan_timeout > now_seconds
    is_fan_running = has_fan_timer or device_values.get("fan_control_state")

    if is_fan_running:
        return HaAction.FAN

    return HaAction.IDLE


def get_fan_mode(device_values: dict[str, Any]) -> HaFanMode:
    """Get current fan mode.

    We prioritize the commanded state (fan_timer_timeout, fan_control_state)
    over the physical state (hvac_fan_state) because the thermostat may lag
    behind server commands by up to 2 minutes due to battery-saving delays.

    Args:
        device_values: Device object values

    Returns:
        Fan mode
    """
    now_seconds = int(time.time())
    fan_timeout = device_values.get("fan_timer_timeout", 0)
    has_fan_timer = isinstance(fan_timeout, (int, float)) and fan_timeout > now_seconds

    is_fan_on = has_fan_timer or device_values.get("fan_control_state")

    return HaFanMode.ON if is_fan_on else HaFanMode.AUTO


def get_eco_mode(device_values: dict[str, Any]) -> str | None:
    """Get the device's Eco mode (device.eco.mode).

    The thermostat reports "schedule" (normal), "auto-eco" (its own
    auto-away, from the motion sensor) or "manual-eco" (user-requested).

    Args:
        device_values: Device object values

    Returns:
        Eco mode string, or None if the device has not reported one
    """
    eco = device_values.get("eco")
    if isinstance(eco, dict) and isinstance(eco.get("mode"), str):
        return eco["mode"]
    return None


def is_eco_mode_active(device_values: dict[str, Any]) -> bool:
    """Check if the thermostat is holding Eco temperatures (auto or manual).

    Args:
        device_values: Device object values

    Returns:
        True when device.eco.mode is auto-eco or manual-eco
    """
    return get_eco_mode(device_values) in (NestEcoMode.AUTO, NestEcoMode.MANUAL)


def get_target_temperatures(
    device_values: dict[str, Any],
    shared_values: dict[str, Any],
    ha_mode: HaMode,
) -> dict[str, Any]:
    """Get the target temperatures the thermostat is actually holding.

    In Eco the thermostat ignores shared.target_temperature* and holds its
    Eco bounds (device.away_temperature_low/high) instead, so publishing the
    schedule target would show a setpoint the device is not using. Outside
    Eco, or when an Eco bound is missing or disabled, the shared targets are
    returned unchanged.

    Args:
        device_values: Device object values
        shared_values: Shared object values
        ha_mode: Current HA HVAC mode

    Returns:
        Dict keyed by shared field name (target_temperature,
        target_temperature_low, target_temperature_high), in Celsius
    """
    targets = {
        key: shared_values.get(key)
        for key in ("target_temperature", "target_temperature_low", "target_temperature_high")
    }
    if not is_eco_mode_active(device_values):
        return targets

    def eco_bound(field: str) -> Any:
        if device_values.get(f"{field}_enabled") is False:
            return None
        return device_values.get(field)

    eco_low = eco_bound("away_temperature_low")
    eco_high = eco_bound("away_temperature_high")

    if ha_mode == HaMode.HEAT and eco_low is not None:
        targets["target_temperature"] = eco_low
    elif ha_mode == HaMode.COOL and eco_high is not None:
        targets["target_temperature"] = eco_high
    elif ha_mode == HaMode.HEAT_COOL:
        if eco_low is not None:
            targets["target_temperature_low"] = eco_low
        if eco_high is not None:
            targets["target_temperature_high"] = eco_high

    return targets


def get_preset_mode(
    device_values: dict[str, Any],
    shared_values: dict[str, Any],
    structure_values: dict[str, Any] | None = None,
) -> HaPreset:
    """Get current preset mode.

    The device's own Eco state comes first: auto-eco is the thermostat's
    auto-away (it decided the house is empty), so it shows as AWAY. A
    structure bucket with manual_eco_all also shows as AWAY, for setups
    that sync one. manual-eco shows as ECO.

    Args:
        device_values: Device object values
        shared_values: Shared object values
        structure_values: Structure object values, if the device syncs one

    Returns:
        Preset mode
    """
    eco_mode = get_eco_mode(device_values)

    # The thermostat's own auto-away. Without this the preset said "home"
    # while the device held its Eco temperature.
    if eco_mode == NestEcoMode.AUTO:
        return HaPreset.AWAY

    if structure_values and structure_values.get("manual_eco_all"):
        return HaPreset.AWAY

    if eco_mode == NestEcoMode.MANUAL:
        return HaPreset.ECO

    return HaPreset.HOME


def format_temperature(temp: float | None, precision: int = 1) -> str | None:
    """Format temperature for MQTT publishing.

    Args:
        temp: Temperature value
        precision: Decimal places

    Returns:
        Formatted temperature string or None
    """
    if temp is None:
        return None
    return f"{temp:.{precision}f}"


def battery_voltage_to_percent(voltage: float) -> int:
    """Convert Nest battery voltage to percentage.

    Nest thermostats report battery_level as voltage (typically 3.5-4.0V).
    This converts to a percentage for Home Assistant.

    Args:
        voltage: Battery voltage (typically 3.5-4.0V for Nest)

    Returns:
        Battery percentage (0-100)
    """
    # Nest thermostat battery voltage range
    # Full: ~3.9-4.0V, Empty: ~3.5V
    min_voltage = 3.5
    max_voltage = 4.0

    if voltage >= max_voltage:
        return 100
    if voltage <= min_voltage:
        return 0

    percent = ((voltage - min_voltage) / (max_voltage - min_voltage)) * 100
    return int(round(percent))


def is_device_away(
    device_values: dict[str, Any],
    shared_values: dict[str, Any] | None = None,
) -> bool:
    """Check if device is in away mode.

    The thermostat reports its auto-away in shared.auto_away (0 = home,
    non-zero = away; firmware 5.9.4-5 uses 1). device.auto_away and
    device.away are kept as fallbacks.

    Args:
        device_values: Device object values
        shared_values: Shared object values

    Returns:
        True if device is in away mode
    """
    for values in (shared_values or {}, device_values):
        auto_away = values.get("auto_away")
        if isinstance(auto_away, (int, float)) and auto_away > 0:
            return True

    return bool(device_values.get("away"))


def parse_raw_command_allowlist(value: Any) -> frozenset[str] | None:
    """Parse the raw MQTT write allowlist.

    Args:
        value: A list of "<bucket>.<field>" entries, a comma-separated string
            of them, or "*" to allow every field

    Returns:
        The allowed entries, or None when every field is allowed
    """
    if value is None:
        return None
    entries = value.split(",") if isinstance(value, str) else list(value)
    cleaned = frozenset(str(e).strip() for e in entries if str(e).strip())
    if "*" in cleaned:
        return None
    return cleaned


def is_raw_command_allowed(
    object_type: str,
    field: str,
    allowlist: frozenset[str] | None,
) -> bool:
    """Check a raw MQTT write against the allowlist.

    Args:
        object_type: Bucket name (device, shared, ...)
        field: Field name within the bucket
        allowlist: Parsed allowlist (None allows everything)

    Returns:
        True if the write may be applied
    """
    return allowlist is None or f"{object_type}.{field}" in allowlist


def is_fan_running(shared_values: dict[str, Any]) -> bool:
    """Check if fan is physically running.

    Args:
        shared_values: Shared object values

    Returns:
        True if fan is running
    """
    return bool(shared_values.get("hvac_fan_state"))


def is_eco_active(device_values: dict[str, Any]) -> bool:
    """Check if the leaf is showing.

    This is the energy-saving leaf icon, not Eco mode; for Eco use
    is_eco_mode_active().

    Args:
        device_values: Device object values

    Returns:
        True if the leaf is active
    """
    eco = device_values.get("eco", {})
    if isinstance(eco, dict) and eco.get("leaf"):
        return True

    return bool(device_values.get("leaf"))
