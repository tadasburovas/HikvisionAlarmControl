"""Tests for setup, unload, the coordinator and option handling."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_SSL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.hikvision_alarm import NvrCoordinator, client_from_data, selected_triggers
from custom_components.hikvision_alarm.const import CONF_TRIGGERS, DOMAIN, SCAN_INTERVAL_SECONDS

from .conftest import SWITCH_ENTITY
from .fake_nvr import FakeNvr


async def test_setup_and_unload(hass: HomeAssistant, session, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.entry_id in hass.data[DOMAIN]
    assert hass.states.get(SWITCH_ENTITY) is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert entry.entry_id not in hass.data[DOMAIN]


async def test_setup_retries_when_nvr_is_down(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    nvr.server_error = True
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_bad_credentials_start_reauth(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    nvr.password = "changed"
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    [flow] = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["source"] == "reauth"


async def test_missing_permission_starts_reauth(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    nvr.low_privilege = True
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_coordinator_only_tracks_selected_events(hass: HomeAssistant, setup_entry) -> None:
    coordinator = hass.data[DOMAIN][setup_entry.entry_id]

    assert sorted(coordinator.data) == ["VMD-1", "fielddetection-1", "fielddetection-2"]
    assert "tamperdetection-2" not in coordinator.data


async def test_options_override_initial_selection(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    entry.add_to_hass(hass)
    assert selected_triggers(entry) == ["VMD-1", "fielddetection-1", "fielddetection-2"]

    hass.config_entries.async_update_entry(entry, options={CONF_TRIGGERS: ["VMD-1"]})

    assert selected_triggers(entry) == ["VMD-1"]


async def test_changing_options_reloads_and_retargets(hass: HomeAssistant, setup_entry) -> None:
    hass.config_entries.async_update_entry(
        setup_entry, options={CONF_TRIGGERS: ["tamperdetection-2"]}
    )
    await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][setup_entry.entry_id]
    assert list(coordinator.data) == ["tamperdetection-2"]


async def test_state_follows_changes_made_on_the_nvr(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    assert hass.states.get(SWITCH_ENTITY).state == "on"

    nvr.set_all(False)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=SCAN_INTERVAL_SECONDS + 1))
    await hass.async_block_till_done()

    assert hass.states.get(SWITCH_ENTITY).state == "off"


async def test_poll_failure_makes_entities_unavailable(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    nvr.server_error = True
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=SCAN_INTERVAL_SECONDS + 1))
    await hass.async_block_till_done()

    assert hass.states.get(SWITCH_ENTITY).state == "unavailable"


async def test_poll_skipped_while_nvr_is_applying_a_change(
    hass: HomeAssistant, setup_entry
) -> None:
    """While arm/disarm is being written the last known state is kept, no request is made."""
    coordinator: NvrCoordinator = hass.data[DOMAIN][setup_entry.entry_id]
    before = coordinator.data

    with (
        patch.object(type(coordinator.client), "writing", True),
        patch.object(coordinator.client, "list_triggers", AsyncMock()) as list_triggers,
    ):
        assert await coordinator._async_update_data() is before

    list_triggers.assert_not_called()


async def test_client_from_legacy_entry_data_defaults_to_plain_http(
    hass: HomeAssistant, session, entry
) -> None:
    """Entries created before HTTPS support have no ssl keys."""
    data = {k: v for k, v in entry.data.items() if k not in (CONF_SSL, CONF_VERIFY_SSL)}

    client = client_from_data(hass, data)

    assert client._base.startswith("http://")
    assert client._ssl is None
