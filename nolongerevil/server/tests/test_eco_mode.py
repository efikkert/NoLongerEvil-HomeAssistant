"""Tests for Eco mode control: the set_eco_mode command and the MQTT paths.

Payload shapes come from the thermostat's own reports on 2026-10-22: after a
server write of device.eco, the device PUT back
{"eco": {"mode": ..., "touched_by": 4, "mode_update_timestamp": ...}} and its
log showed the Eco mode change (SetEcoMode / CurrentState.EcoMode).
"""

import time
from datetime import datetime

import pytest

from nolongerevil.integrations.mqtt.mqtt_integration import MqttIntegration
from nolongerevil.lib.types import DeviceObject, IntegrationConfig
from nolongerevil.routes.control.command import (
    ECO_TOUCHED_BY_USER,
    CommandError,
    execute_command,
    set_eco_mode,
)

SERIAL = "02AA01AB41120N25"
PREFIX = "nolongerevil"


def make_object(object_key: str, value: dict, revision: int = 1) -> DeviceObject:
    """Build a device state object."""
    return DeviceObject(
        serial=SERIAL,
        object_key=object_key,
        object_revision=revision,
        object_timestamp=int(time.time() * 1000),
        value=value,
        updated_at=datetime.now(),
    )


async def seed(state_service, eco_mode: str = "auto-eco") -> None:
    """Seed device and shared buckets resembling the live thermostat."""
    await state_service.upsert_object(
        make_object(
            f"device.{SERIAL}",
            {
                "eco": {"mode": eco_mode, "touched_by": 1, "mode_update_timestamp": 1792687044},
                "away_temperature_low": 17.77776,
                "away_temperature_high": 26.66663,
                "auto_away_enable": True,
                "battery_level": 3.87,
            },
        )
    )
    await state_service.upsert_object(
        make_object(
            f"shared.{SERIAL}",
            {
                "target_temperature_type": "heat",
                "target_temperature": 21.1111,
                "current_temperature": 21.38,
                "auto_away": 1,
                "can_heat": True,
                "can_cool": True,
            },
        )
    )


def make_integration(state_service, subscription_manager, allowlist="device.eco"):
    """Build an MQTT integration without a broker connection."""
    now = datetime.now()
    config = IntegrationConfig(
        user_id="homeassistant",
        type="mqtt",
        enabled=True,
        config={
            "topicPrefix": PREFIX,
            "homeAssistantDiscovery": False,
            "rawCommandAllowlist": allowlist,
        },
        created_at=now,
        updated_at=now,
    )
    return MqttIntegration(config, state_service, subscription_manager)


def device_eco(state_service) -> dict:
    """Current device.eco value."""
    return state_service.get_object(SERIAL, f"device.{SERIAL}").value["eco"]


class TestSetEcoModeHandler:
    """Tests for the set_eco_mode command handler."""

    async def test_schedule_payload(self):
        """Test 'schedule' produces the cloud-style eco write."""
        before = int(time.time())
        values = await set_eco_mode(None, SERIAL, "schedule")
        eco = values["eco"]
        assert eco["mode"] == "schedule"
        assert eco["touched_by"] == ECO_TOUCHED_BY_USER == 4
        # Firmware ignores timestamps more than 600 s off its clock
        assert before <= eco["mode_update_timestamp"] <= int(time.time())

    async def test_manual_eco_payload(self):
        """Test 'manual-eco' starts Eco."""
        values = await set_eco_mode(None, SERIAL, "manual-eco")
        assert values["eco"]["mode"] == "manual-eco"

    async def test_rejects_auto_eco_and_junk(self):
        """Test only schedule and manual-eco are settable."""
        for bad in ("auto-eco", "eco", "", None, True):
            with pytest.raises(CommandError):
                await set_eco_mode(None, SERIAL, bad)


class TestExecuteSetEcoMode:
    """Tests for set_eco_mode routing through execute_command."""

    async def test_writes_device_bucket_and_keeps_other_fields(
        self, state_service, subscription_manager
    ):
        """Test the write lands in device.eco and leaves other fields alone."""
        await seed(state_service)
        before = state_service.get_object(SERIAL, f"device.{SERIAL}")

        result = await execute_command(
            state_service, subscription_manager, SERIAL, "set_eco_mode", "schedule"
        )

        after = state_service.get_object(SERIAL, f"device.{SERIAL}")
        assert result["object_key"] == f"device.{SERIAL}"
        assert after.object_revision == before.object_revision + 1
        assert after.value["eco"]["mode"] == "schedule"
        assert after.value["eco"]["touched_by"] == 4
        assert after.value["away_temperature_low"] == 17.77776
        assert after.value["battery_level"] == 3.87


class TestMqttPresetCommands:
    """Tests for HA preset commands writing device.eco."""

    async def test_home_ends_auto_eco(self, state_service, subscription_manager):
        """Test choosing 'home' during auto-eco ends Eco."""
        await seed(state_service, "auto-eco")
        integration = make_integration(state_service, subscription_manager)

        await integration._handle_ha_command(f"{PREFIX}/{SERIAL}/ha/preset/set", "home")

        assert device_eco(state_service)["mode"] == "schedule"
        assert device_eco(state_service)["touched_by"] == 4

    async def test_eco_starts_manual_eco(self, state_service, subscription_manager):
        """Test choosing 'eco' starts manual Eco."""
        await seed(state_service, "schedule")
        integration = make_integration(state_service, subscription_manager)

        await integration._handle_ha_command(f"{PREFIX}/{SERIAL}/ha/preset/set", "eco")

        assert device_eco(state_service)["mode"] == "manual-eco"

    async def test_away_starts_manual_eco(self, state_service, subscription_manager):
        """Test choosing 'away' starts manual Eco (the only Eco HA can start)."""
        await seed(state_service, "schedule")
        integration = make_integration(state_service, subscription_manager)

        await integration._handle_ha_command(f"{PREFIX}/{SERIAL}/ha/preset/set", "away")

        assert device_eco(state_service)["mode"] == "manual-eco"

    async def test_preset_no_longer_writes_structure(self, state_service, subscription_manager):
        """Test presets don't create a structure bucket the device never syncs."""
        await seed(state_service, "auto-eco")
        integration = make_integration(state_service, subscription_manager)

        await integration._handle_ha_command(f"{PREFIX}/{SERIAL}/ha/preset/set", "home")

        keys = {o.object_key for o in state_service.get_objects_by_serial(SERIAL)}
        assert not any(k.startswith("structure.") for k in keys)

    async def test_unknown_preset_changes_nothing(self, state_service, subscription_manager):
        """Test an unknown preset is rejected without touching Eco."""
        await seed(state_service, "auto-eco")
        integration = make_integration(state_service, subscription_manager)

        await integration._handle_ha_command(f"{PREFIX}/{SERIAL}/ha/preset/set", "boost")

        assert device_eco(state_service)["mode"] == "auto-eco"


class TestMqttSetpointDuringEco:
    """Tests for setpoint changes ending Eco first."""

    async def test_setpoint_in_eco_ends_eco_and_sets_target(
        self, state_service, subscription_manager
    ):
        """Test a setpoint change during Eco ends Eco and applies the target."""
        await seed(state_service, "auto-eco")
        integration = make_integration(state_service, subscription_manager)

        await integration._handle_ha_command(f"{PREFIX}/{SERIAL}/ha/target_temperature/set", "22.0")

        assert device_eco(state_service)["mode"] == "schedule"
        shared = state_service.get_object(SERIAL, f"shared.{SERIAL}").value
        assert shared["target_temperature"] == 22.0

    async def test_setpoint_outside_eco_leaves_eco_alone(self, state_service, subscription_manager):
        """Test a setpoint change outside Eco makes no Eco write."""
        await seed(state_service, "schedule")
        before = state_service.get_object(SERIAL, f"device.{SERIAL}").object_revision
        integration = make_integration(state_service, subscription_manager)

        await integration._handle_ha_command(f"{PREFIX}/{SERIAL}/ha/target_temperature/set", "22.0")

        after = state_service.get_object(SERIAL, f"device.{SERIAL}")
        assert after.object_revision == before
        assert after.value["eco"]["touched_by"] == 1


class TestRawCommandAllowlistEnforced:
    """Tests for the raw MQTT write allowlist in the integration."""

    async def test_listed_field_is_applied(self, state_service, subscription_manager):
        """Test device.eco raw writes pass with the default fork allowlist."""
        await seed(state_service, "auto-eco")
        integration = make_integration(state_service, subscription_manager, "device.eco")

        await integration._handle_raw_command(
            f"{PREFIX}/{SERIAL}/device/eco/set",
            '{"mode": "schedule", "touched_by": 4, "mode_update_timestamp": 1792692775}',
        )

        assert device_eco(state_service)["mode"] == "schedule"

    async def test_unlisted_field_is_rejected(self, state_service, subscription_manager):
        """Test auto_away_reset (which wipes Auto-Away learning) is refused."""
        await seed(state_service, "auto-eco")
        integration = make_integration(state_service, subscription_manager, "device.eco")

        await integration._handle_raw_command(
            f"{PREFIX}/{SERIAL}/device/auto_away_reset/set", "true"
        )

        device = state_service.get_object(SERIAL, f"device.{SERIAL}").value
        assert "auto_away_reset" not in device

    async def test_star_keeps_old_behavior(self, state_service, subscription_manager):
        """Test '*' applies any raw write, as upstream did."""
        await seed(state_service, "auto-eco")
        integration = make_integration(state_service, subscription_manager, "*")

        await integration._handle_raw_command(
            f"{PREFIX}/{SERIAL}/device/auto_away_enable/set", "false"
        )

        device = state_service.get_object(SERIAL, f"device.{SERIAL}").value
        assert device["auto_away_enable"] is False
