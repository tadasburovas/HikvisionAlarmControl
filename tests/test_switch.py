"""Tests for the arm/disarm switch."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.hikvision_alarm.api import HikNvrError
from custom_components.hikvision_alarm.const import DOMAIN

from .conftest import SWITCH_ENTITY
from .fake_nvr import FakeNvr


async def _call(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call(
        SWITCH_DOMAIN, service, {ATTR_ENTITY_ID: SWITCH_ENTITY}, blocking=True
    )


async def test_state_and_attributes_when_armed(hass: HomeAssistant, setup_entry) -> None:
    state = hass.states.get(SWITCH_ENTITY)

    assert state.state == STATE_ON
    assert state.attributes["armed_events"] == ["VMD-1", "fielddetection-1", "fielddetection-2"]
    assert state.attributes["disarmed_events"] == []
    assert state.attributes["partial"] is False
    assert state.attributes["friendly_name"] == "Home NVR Hik-Connect notifications"


async def test_registry_entries(hass: HomeAssistant, setup_entry, nvr: FakeNvr) -> None:
    entity = er.async_get(hass).async_get(SWITCH_ENTITY)
    assert entity.unique_id == f"{nvr.serial}_hikconnect_notifications"

    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), setup_entry.entry_id)
    assert device.identifiers == {(DOMAIN, nvr.serial)}
    assert device.manufacturer == "Hikvision"
    assert device.model == nvr.model
    assert device.sw_version == nvr.firmware
    assert device.name == nvr.device_name


async def test_turn_off_disarms_selected_events_only(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    await _call(hass, SERVICE_TURN_OFF)

    assert hass.states.get(SWITCH_ENTITY).state == STATE_OFF
    assert nvr.armed_ids() == []
    # tamperdetection-2 was never selected and stays as it was (disarmed), diskfull is untouched
    assert nvr.trigger("diskfull").armed


async def test_turn_on_arms_selected_events(hass: HomeAssistant, setup_entry, nvr: FakeNvr) -> None:
    await _call(hass, SERVICE_TURN_OFF)

    await _call(hass, SERVICE_TURN_ON)

    assert hass.states.get(SWITCH_ENTITY).state == STATE_ON
    assert nvr.armed_ids() == ["VMD-1", "fielddetection-1", "fielddetection-2"]
    assert not nvr.trigger("tamperdetection-2").armed  # not selected, so never armed


async def test_mixed_state_is_unknown_and_partial(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    nvr.trigger("VMD-1").armed = False
    coordinator = hass.data[DOMAIN][setup_entry.entry_id]
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    state = hass.states.get(SWITCH_ENTITY)
    assert state.state == "unknown"
    assert state.attributes["partial"] is True
    assert state.attributes["armed_events"] == ["fielddetection-1", "fielddetection-2"]
    assert state.attributes["disarmed_events"] == ["VMD-1"]


async def test_partial_failure_raises_and_names_the_events(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    nvr.fail_put_ids = {"fielddetection-2"}

    with pytest.raises(HomeAssistantError, match="Disarm failed for: fielddetection-2"):
        await _call(hass, SERVICE_TURN_OFF)

    # The other events were changed, the failed one still notifies.
    assert nvr.armed_ids() == ["fielddetection-2"]
    assert hass.states.get(SWITCH_ENTITY).state == "unknown"


async def test_silent_write_failure_is_caught_by_read_back(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    """The NVR says OK but did not change anything: the verification must notice."""
    nvr.ignore_put_ids = {"VMD-1"}

    with pytest.raises(HomeAssistantError, match="VMD-1"):
        await _call(hass, SERVICE_TURN_OFF)


async def test_nvr_error_is_reported_and_state_recovers(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    client = hass.data[DOMAIN][setup_entry.entry_id].client

    with (
        patch.object(client, "set_armed", AsyncMock(side_effect=HikNvrError("offline"))),
        pytest.raises(HomeAssistantError, match="NVR error: offline"),
    ):
        await _call(hass, SERVICE_TURN_OFF)

    # The requested state is not left behind: the switch shows what the NVR really has.
    assert hass.states.get(SWITCH_ENTITY).state == STATE_ON


async def test_requested_state_is_shown_while_the_nvr_applies_it(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    nvr.put_gate = asyncio.Event()

    task = hass.async_create_task(_call(hass, SERVICE_TURN_OFF))
    for _ in range(50):
        await asyncio.sleep(0)
        if hass.states.get(SWITCH_ENTITY).state == STATE_OFF:
            break

    assert hass.states.get(SWITCH_ENTITY).state == STATE_OFF  # optimistic, NVR still busy
    assert nvr.armed_ids() != []

    nvr.put_gate.set()
    await task
    assert hass.states.get(SWITCH_ENTITY).state == STATE_OFF
    assert nvr.armed_ids() == []


async def test_connection_loss_during_write_is_reported(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    """Every write fails, so the request is reported as failed rather than crashing."""
    nvr.fail_put_ids = {"VMD-1", "fielddetection-1", "fielddetection-2"}

    with pytest.raises(HomeAssistantError, match="Disarm failed"):
        await _call(hass, SERVICE_TURN_OFF)

    assert nvr.armed_ids() == ["VMD-1", "fielddetection-1", "fielddetection-2"]


async def test_unreachable_nvr_raises_nvr_error(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    nvr.raise_exc = aiohttp.ClientConnectionError("unplugged")

    with pytest.raises(HomeAssistantError):
        await _call(hass, SERVICE_TURN_OFF)


async def test_quick_off_then_on_reports_no_false_failure(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    """The second request must not start writing before the first one was read back."""
    client = hass.data[DOMAIN][setup_entry.entry_id].client
    list_triggers = client.list_triggers

    async def slow_list():
        for _ in range(50):
            await asyncio.sleep(0)
        return await list_triggers()

    nvr.put_gate = asyncio.Event()
    with patch.object(client, "list_triggers", slow_list):
        off = hass.async_create_task(_call(hass, SERVICE_TURN_OFF))
        await asyncio.sleep(0.01)
        on = hass.async_create_task(_call(hass, SERVICE_TURN_ON))
        await asyncio.sleep(0.01)
        assert hass.states.get(SWITCH_ENTITY).state == STATE_ON  # the latest request is shown
        nvr.put_gate.set()
        assert await asyncio.gather(off, on, return_exceptions=True) == [None, None]

    assert hass.states.get(SWITCH_ENTITY).state == STATE_ON
    assert nvr.armed_ids() == ["VMD-1", "fielddetection-1", "fielddetection-2"]


async def test_failed_read_back_is_not_reported_as_failed_write(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    client = hass.data[DOMAIN][setup_entry.entry_id].client

    with (
        patch.object(client, "list_triggers", AsyncMock(side_effect=HikNvrError("offline"))),
        pytest.raises(HomeAssistantError, match="could not be verified.*offline"),
    ):
        await _call(hass, SERVICE_TURN_OFF)

    assert nvr.armed_ids() == []


async def test_events_missing_on_the_nvr_are_listed(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    """The NVR does not return the events of an offline camera."""
    nvr.triggers.remove(nvr.trigger("fielddetection-2"))
    await hass.data[DOMAIN][setup_entry.entry_id].async_refresh()
    await hass.async_block_till_done()

    state = hass.states.get(SWITCH_ENTITY)
    assert state.state == STATE_ON
    assert state.attributes["missing_events"] == ["fielddetection-2"]

    with pytest.raises(HomeAssistantError, match="Disarm failed for: fielddetection-2"):
        await _call(hass, SERVICE_TURN_OFF)
