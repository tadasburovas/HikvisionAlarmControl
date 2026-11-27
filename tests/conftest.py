"""Fixtures for Hikvision Alarm Control tests."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import patch

import pytest
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hikvision_alarm.const import CONF_TRIGGERS, DOMAIN

from .fake_nvr import FakeNvr, FakeSession

pytest_plugins = "pytest_homeassistant_custom_component"

SWITCH_ENTITY = "switch.home_nvr_hik_connect_notifications"

USER_INPUT = {
    CONF_HOST: "192.168.1.10",
    CONF_PORT: 80,
    CONF_SSL: False,
    CONF_VERIFY_SSL: True,
    CONF_USERNAME: "admin",
    CONF_PASSWORD: "secret",
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations for every test."""
    return


@pytest.fixture
def nvr() -> FakeNvr:
    """The fake NVR every test talks to."""
    return FakeNvr()


@pytest.fixture
def session(nvr: FakeNvr) -> Generator[FakeSession]:
    """Route the integration's HTTP session to the fake NVR."""
    fake = FakeSession(nvr)
    with patch("custom_components.hikvision_alarm.async_get_clientsession", return_value=fake):
        yield fake


@pytest.fixture
def entry(nvr: FakeNvr) -> MockConfigEntry:
    """A configured entry that controls every armed per-channel event."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Home NVR",
        unique_id=nvr.serial,
        data={
            **USER_INPUT,
            "name": nvr.device_name,
            "model": nvr.model,
            "serial": nvr.serial,
            "firmware": nvr.firmware,
            CONF_TRIGGERS: ["VMD-1", "fielddetection-1", "fielddetection-2"],
        },
    )


@pytest.fixture
async def setup_entry(hass: HomeAssistant, session, entry: MockConfigEntry) -> MockConfigEntry:
    """Set the entry up against the fake NVR and unload it again afterwards."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
