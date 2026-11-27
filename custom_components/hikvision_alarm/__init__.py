"""Arm/disarm Hik-Connect notifications on a Hikvision NVR."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import HikAuthError, HikNvrClient, HikNvrError, HikPermissionError, Trigger
from .const import CONF_TRIGGERS, DOMAIN, SCAN_INTERVAL_SECONDS

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SWITCH]


def selected_triggers(entry: ConfigEntry) -> list[str]:
    """Trigger ids this entry controls (options override the initial selection)."""
    return list(entry.options.get(CONF_TRIGGERS, entry.data[CONF_TRIGGERS]))


def client_from_data(hass: HomeAssistant, data: Mapping[str, Any]) -> HikNvrClient:
    """Build an API client from config entry data (older entries have no SSL keys)."""
    return HikNvrClient(
        async_get_clientsession(hass),
        data[CONF_HOST],
        data[CONF_PORT],
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        use_ssl=data.get(CONF_SSL, False),
        verify_ssl=data.get(CONF_VERIFY_SSL, True),
    )


class NvrCoordinator(DataUpdateCoordinator[dict[str, Trigger]]):
    """Polls which of the selected triggers currently notify the surveillance center."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: HikNvrClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS),
        )
        self.client = client
        self.entry = entry

    async def _async_update_data(self) -> dict[str, Trigger]:
        if self.client.writing and self.data is not None:
            return self.data  # the NVR is busy applying an arm/disarm, keep the last state
        try:
            triggers = await self.client.list_triggers()
        except (HikAuthError, HikPermissionError) as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HikNvrError as err:
            raise UpdateFailed(str(err)) from err
        wanted = set(selected_triggers(self.entry))
        return {t.id: t for t in triggers if t.id in wanted}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = NvrCoordinator(hass, entry, client_from_data(hass, entry.data))
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload_on_options))
    return True


async def _reload_on_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)
    return unloaded
