"""A server change whose push is lost must still reach the device.

Replays the 2026-12-16 failure: HA set the Nest back from 72 to 68, the push
never reached the device, the device then PUT a current-temperature delta, and
the PUT response (timestamp only) marked the device up to date. Every later
subscribe saw matching timestamps, so 68 was never re-sent and the house
heated to 72 for three hours while the server showed 68.
"""

import asyncio
import json
from base64 import b64encode
from datetime import datetime
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import web

from nolongerevil.lib.types import DeviceObject
from nolongerevil.routes.nest.transport import (
    handle_transport_put,
    handle_transport_subscribe,
)
from nolongerevil.services.device_state_service import DeviceStateService
from nolongerevil.services.subscription_manager import SubscriptionManager

SERIAL = "02AA01AB501203EQ"
AUTH_HEADER = "Basic " + b64encode(f"{SERIAL}:password".encode()).decode()
SHARED = f"shared.{SERIAL}"


def _request(state: DeviceStateService, subs: SubscriptionManager, body: dict) -> Mock:
    req = Mock(spec=web.Request)
    req.headers = {"Authorization": AUTH_HEADER}
    req.json = AsyncMock(return_value=body)
    req.app = {"state_service": state, "subscription_manager": subs}
    return req


async def _put(state, subs, value: dict) -> dict:
    resp = await handle_transport_put(
        _request(state, subs, {"objects": [{"object_key": SHARED, "value": value}]})
    )
    return json.loads(resp.body)["objects"][0]


async def _subscribe(state, subs, rev: int, ts: int) -> list[dict]:
    """Non-chunked subscribe; returns the objects the server sends back."""
    resp = await handle_transport_subscribe(
        _request(
            state,
            subs,
            {
                "chunked": False,
                "session": "s1",
                "objects": [{"object_key": SHARED, "object_revision": rev, "object_timestamp": ts}],
            },
        )
    )
    return json.loads(resp.body)["objects"]


async def _server_command(state, subs, value: dict) -> DeviceObject:
    """What the MQTT command path does: write the bucket, then push it."""
    current = state.get_object(SERIAL, SHARED)
    obj = DeviceObject(
        serial=SERIAL,
        object_key=SHARED,
        object_revision=current.object_revision + 1,
        object_timestamp=current.object_timestamp + 1000,
        value={**current.value, **value},
        updated_at=datetime.now(),
    )
    await state.upsert_object(obj)
    await subs.notify_all_subscribers(SERIAL, [obj])  # no live subscription: push is lost
    return obj


@pytest.mark.asyncio
async def test_lost_push_is_resent_after_a_put(
    state_service: DeviceStateService, subscription_manager: SubscriptionManager
) -> None:
    subs = subscription_manager
    # Device and server in sync at 72 (the boost).
    await state_service.upsert_object(
        DeviceObject(
            serial=SERIAL,
            object_key=SHARED,
            object_revision=10,
            object_timestamp=1_000_000,
            value={"target_temperature": 22.2, "current_temperature": 20.3},
            updated_at=datetime.now(),
        )
    )

    # HA sets 68; the push goes nowhere.
    cmd = await _server_command(state_service, subs, {"target_temperature": 20.0})

    # Device, still at 72, PUTs a current-temperature delta.
    await asyncio.sleep(0.002)
    put_resp = await _put(state_service, subs, {"current_temperature": 20.6})
    assert put_resp["object_timestamp"] < cmd.object_timestamp

    # Its next subscribe reports the timestamp it was handed; the server must
    # see itself as newer and send the bucket with 68 in it.
    sent = await _subscribe(
        state_service, subs, put_resp["object_revision"], put_resp["object_timestamp"]
    )
    assert len(sent) == 1
    assert sent[0]["value"]["target_temperature"] == 20.0
    assert sent[0]["value"]["current_temperature"] == 20.6

    # Once the device subscribes at the delivered timestamp, it's confirmed and
    # PUTs go back to returning the real timestamp.
    await _subscribe(state_service, subs, sent[0]["object_revision"], sent[0]["object_timestamp"])
    assert subs.unconfirmed_timestamp(SERIAL, SHARED) is None
    await asyncio.sleep(0.002)
    put_resp = await _put(state_service, subs, {"current_temperature": 20.8})
    assert put_resp["object_timestamp"] == state_service.get_object(SERIAL, SHARED).object_timestamp


@pytest.mark.asyncio
async def test_put_without_server_change_is_unchanged(
    state_service: DeviceStateService, subscription_manager: SubscriptionManager
) -> None:
    """No pending server change: PUT returns the stored timestamp, as before."""
    put_resp = await _put(state_service, subscription_manager, {"current_temperature": 20.6})
    stored = state_service.get_object(SERIAL, SHARED)
    assert put_resp["object_timestamp"] == stored.object_timestamp


@pytest.mark.asyncio
async def test_device_change_after_command_wins_and_confirms(
    state_service: DeviceStateService, subscription_manager: SubscriptionManager
) -> None:
    """A newer device-side change supersedes the command and clears it."""
    await state_service.upsert_object(
        DeviceObject(
            serial=SERIAL,
            object_key=SHARED,
            object_revision=10,
            object_timestamp=1_000_000,
            value={"target_temperature": 22.2},
            updated_at=datetime.now(),
        )
    )
    cmd = await _server_command(state_service, subscription_manager, {"target_temperature": 20.0})
    sent = await _subscribe(state_service, subscription_manager, 12, cmd.object_timestamp + 5000)
    assert sent == []
    assert subscription_manager.unconfirmed_timestamp(SERIAL, SHARED) is None
