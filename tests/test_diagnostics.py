"""Tests for diagnostics and translations."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.core import HomeAssistant

from custom_components.hikvision_alarm.diagnostics import async_get_config_entry_diagnostics

from .fake_nvr import FakeNvr

TRANSLATIONS = Path(__file__).parent.parent / "custom_components/hikvision_alarm/translations"


async def test_diagnostics_redact_secrets_and_names(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    result = await async_get_config_entry_diagnostics(hass, setup_entry)
    text = json.dumps(result)

    for secret in (nvr.password, nvr.username, "192.168.1.10", nvr.serial, nvr.device_name):
        assert secret not in text
    for camera in nvr.channels.values():
        assert camera not in text
    assert result["entry"]["data"]["password"] == "**REDACTED**"
    assert result["entry"]["data"]["host"] == "**REDACTED**"
    assert result["entry"]["data"]["model"] == nvr.model  # not sensitive, useful for support


async def test_diagnostics_list_the_selected_events(hass: HomeAssistant, setup_entry) -> None:
    result = await async_get_config_entry_diagnostics(hass, setup_entry)

    assert result["last_update_success"] is True
    assert result["triggers"] == [
        {"id": "VMD-1", "event_type": "VMD", "channel": 1, "armed": True},
        {"id": "fielddetection-1", "event_type": "fielddetection", "channel": 1, "armed": True},
        {"id": "fielddetection-2", "event_type": "fielddetection", "channel": 2, "armed": True},
    ]


def _flat(data: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            out |= _flat(value, f"{prefix}{key}/")
        else:
            out[f"{prefix}{key}"] = value
    return out


def test_lithuanian_translation_matches_english() -> None:
    en = _flat(json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8")))
    lt = _flat(json.loads((TRANSLATIONS / "lt.json").read_text(encoding="utf-8")))

    assert lt.keys() == en.keys()
    assert "{summary}" in lt["config/step/review/description"]
