"""Tests for the config, reconfigure, reauth and options flows."""

from __future__ import annotations

import aiohttp
import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hikvision_alarm.api import Trigger
from custom_components.hikvision_alarm.config_flow import _summary, _trigger_options
from custom_components.hikvision_alarm.const import CONF_TRIGGERS, DOMAIN

from .conftest import USER_INPUT
from .fake_nvr import FakeNvr


async def _start(hass: HomeAssistant, user_input: dict | None = None):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    if user_input is None:
        return result
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


# ---- user flow -----------------------------------------------------------------------------


async def test_user_flow_uses_armed_events(hass: HomeAssistant, session, nvr: FakeNvr) -> None:
    """The default path: confirm the events that are armed on the NVR right now."""
    result = await _start(hass, USER_INPUT)
    assert result["step_id"] == "review"
    summary = result["description_placeholders"]["summary"]
    assert "**Intrusion**: Garage, Garden" in summary
    assert "**Motion**: Garage" in summary
    assert "Tamper" not in summary  # not armed

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"customize": False})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Home NVR"
    assert result["data"][CONF_TRIGGERS] == ["VMD-1", "fielddetection-1", "fielddetection-2"]
    assert result["data"]["serial"] == nvr.serial
    assert result["data"]["model"] == nvr.model
    assert result["result"].unique_id == nvr.serial


async def test_user_flow_customize_events(hass: HomeAssistant, session) -> None:
    result = await _start(hass, USER_INPUT)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"customize": True})
    assert result["step_id"] == "triggers"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TRIGGERS: ["tamperdetection-2"]}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TRIGGERS] == ["tamperdetection-2"]


async def test_user_flow_nothing_armed_goes_straight_to_event_list(
    hass: HomeAssistant, session, nvr: FakeNvr
) -> None:
    nvr.set_all(False)

    result = await _start(hass, USER_INPUT)

    assert result["step_id"] == "triggers"
    schema = result["data_schema"].schema
    [key] = [k for k in schema if k == CONF_TRIGGERS]
    assert key.default() == []
    assert set(schema[key].options) == {
        "VMD-1",
        "fielddetection-1",
        "fielddetection-2",
        "tamperdetection-2",
    }


async def test_event_list_labels_name_the_camera(
    hass: HomeAssistant, session, nvr: FakeNvr
) -> None:
    nvr.set_all(False)

    result = await _start(hass, USER_INPUT)

    options = result["data_schema"].schema[CONF_TRIGGERS].options
    assert options["VMD-1"] == "Motion - Garage"
    assert options["fielddetection-2"] == "Intrusion - Garden"


async def test_user_flow_without_channel_names_uses_channel_numbers(
    hass: HomeAssistant, session, nvr: FakeNvr
) -> None:
    nvr.set_all(False)
    nvr.deny_channels = True

    result = await _start(hass, USER_INPUT)

    assert result["data_schema"].schema[CONF_TRIGGERS].options["VMD-1"] == "Motion - Channel 1"


@pytest.mark.parametrize(
    ("setup", "error"),
    [
        (lambda nvr: setattr(nvr, "password", "other"), "invalid_auth"),
        (lambda nvr: setattr(nvr, "low_privilege", True), "no_permission"),
        (lambda nvr: setattr(nvr, "server_error", True), "cannot_connect"),
        (
            lambda nvr: setattr(
                nvr,
                "raise_exc",
                aiohttp.ClientSSLError(__import__("unittest.mock").mock.MagicMock(), OSError()),
            ),
            "ssl_error",
        ),
    ],
)
async def test_user_flow_errors_then_recovers(
    hass: HomeAssistant, session, nvr: FakeNvr, setup, error: str
) -> None:
    original_password = nvr.password
    setup(nvr)

    result = await _start(hass, USER_INPUT)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": error}

    # Fix the problem and submit again.
    nvr.password = original_password
    nvr.low_privilege = False
    nvr.server_error = False
    nvr.raise_exc = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["step_id"] == "review"


async def test_user_flow_keeps_entered_values_after_error(
    hass: HomeAssistant, session, nvr: FakeNvr
) -> None:
    nvr.password = "other"

    result = await _start(hass, USER_INPUT)

    [host_key] = [k for k in result["data_schema"].schema if k == "host"]
    assert host_key.description["suggested_value"] == "192.168.1.10"


async def test_user_flow_duplicate_nvr_aborts(
    hass: HomeAssistant, session, entry: MockConfigEntry
) -> None:
    entry.add_to_hass(hass)

    result = await _start(hass, USER_INPUT)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# ---- reconfigure ---------------------------------------------------------------------------


async def test_reconfigure_updates_connection(
    hass: HomeAssistant, session, entry: MockConfigEntry
) -> None:
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, "host": "192.168.1.99", "port": 8080}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["host"] == "192.168.1.99"
    assert entry.data["port"] == 8080
    assert entry.data[CONF_TRIGGERS] == ["VMD-1", "fielddetection-1", "fielddetection-2"]


async def test_reconfigure_rejects_a_different_nvr(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    entry.add_to_hass(hass)
    nvr.serial = "SOMETHING-ELSE"
    result = await entry.start_reconfigure_flow(hass)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"


async def test_reconfigure_shows_error_and_keeps_form(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    entry.add_to_hass(hass)
    nvr.server_error = True
    result = await entry.start_reconfigure_flow(hass)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


# ---- reauth --------------------------------------------------------------------------------


async def test_reauth_updates_credentials(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    entry.add_to_hass(hass)
    nvr.password = "new-secret"
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "admin", CONF_PASSWORD: "new-secret"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-secret"


async def test_reauth_wrong_password_shows_error(
    hass: HomeAssistant, session, entry: MockConfigEntry
) -> None:
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "admin", CONF_PASSWORD: "still-wrong"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_PASSWORD] == "secret"


async def test_reauth_reloads_an_entry_that_failed_to_start(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    nvr.password = "new-secret"
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    [flow] = hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_USERNAME: "admin", CONF_PASSWORD: "new-secret"}
    )
    await hass.async_block_till_done()

    assert entry.state is config_entries.ConfigEntryState.LOADED


async def test_reauth_with_unchanged_credentials_reloads(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    """The permission was fixed on the NVR, the password stayed the same."""
    nvr.low_privilege = True
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    [flow] = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    nvr.low_privilege = False

    await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_USERNAME: "admin", CONF_PASSWORD: "secret"}
    )
    await hass.async_block_till_done()

    assert entry.state is config_entries.ConfigEntryState.LOADED


async def test_reauth_rejects_a_different_nvr(
    hass: HomeAssistant, session, entry: MockConfigEntry, nvr: FakeNvr
) -> None:
    entry.add_to_hass(hass)
    nvr.serial = "SOMETHING-ELSE"
    nvr.password = "new-secret"
    result = await entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "admin", CONF_PASSWORD: "new-secret"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert entry.data[CONF_PASSWORD] == "secret"


# ---- options -------------------------------------------------------------------------------


async def test_options_flow_changes_events(hass: HomeAssistant, setup_entry) -> None:
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    [key] = [k for k in result["data_schema"].schema if k == CONF_TRIGGERS]
    assert key.default() == ["VMD-1", "fielddetection-1", "fielddetection-2"]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TRIGGERS: ["VMD-1"]}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup_entry.options[CONF_TRIGGERS] == ["VMD-1"]


async def test_options_flow_aborts_when_nvr_unreachable(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    nvr.server_error = True

    result = await hass.config_entries.options.async_init(setup_entry.entry_id)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_options_flow_keeps_events_missing_on_the_nvr(
    hass: HomeAssistant, setup_entry, nvr: FakeNvr
) -> None:
    """The events of an offline camera stay selectable, so the form can be saved."""
    nvr.triggers.remove(nvr.trigger("fielddetection-2"))
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    options = result["data_schema"].schema[CONF_TRIGGERS].options
    assert options["fielddetection-2"] == "fielddetection-2 (not reported by the NVR)"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TRIGGERS: ["VMD-1", "fielddetection-2"]}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup_entry.options[CONF_TRIGGERS] == ["VMD-1", "fielddetection-2"]


# ---- helpers -------------------------------------------------------------------------------


def test_unknown_event_types_keep_their_raw_name() -> None:
    triggers = [Trigger("x-1", "mysteryEvent", 3, True)]

    assert _trigger_options(triggers, {}) == {"x-1": "mysteryEvent - Channel 3"}
    assert _summary(triggers, {3: "Porch"}) == "- **mysteryEvent**: Porch"


async def test_password_fields_are_masked(
    hass: HomeAssistant, session, entry: MockConfigEntry
) -> None:
    """The password is typed into a password field in setup, reconfigure and reauth."""
    entry.add_to_hass(hass)
    forms = [
        await _start(hass),
        await entry.start_reconfigure_flow(hass),
        await entry.start_reauth_flow(hass),
    ]

    for form in forms:
        [key] = [k for k in form["data_schema"].schema if k == CONF_PASSWORD]
        selector = form["data_schema"].schema[key]
        assert selector.config["type"] == "password"
