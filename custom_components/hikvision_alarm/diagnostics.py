"""Diagnostics for Hikvision Alarm Control (secrets and identifying data are redacted)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import DOMAIN

TO_REDACT = {CONF_HOST, CONF_PASSWORD, CONF_USERNAME, "serial", "name"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics: connection settings (redacted) and the state of each event.

    Camera names are never included, only channel numbers.
    """
    coordinator = hass.data[DOMAIN][entry.entry_id]
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "last_update_success": coordinator.last_update_success,
        "triggers": [
            {"id": t.id, "event_type": t.event_type, "channel": t.channel, "armed": t.armed}
            for t in sorted((coordinator.data or {}).values(), key=lambda t: t.id)
        ],
    }
