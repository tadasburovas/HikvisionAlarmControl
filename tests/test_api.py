"""Tests for the ISAPI client (digest auth, XML editing, error mapping)."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import aiohttp
import pytest

from custom_components.hikvision_alarm.api import (
    HikAuthError,
    HikNvrClient,
    HikNvrError,
    HikPermissionError,
    HikSslError,
    Trigger,
)

from .fake_nvr import FakeNvr, FakeSession, FakeTrigger


def make_client(nvr: FakeNvr, **kwargs) -> tuple[HikNvrClient, FakeSession]:
    session = FakeSession(nvr)
    client = HikNvrClient(session, "nvr.local", 80, nvr.username, nvr.password, **kwargs)
    return client, session


# ---- authentication ------------------------------------------------------------------------


@pytest.mark.parametrize("algorithm", ["SHA-256", "MD5"])
async def test_digest_authentication(algorithm: str) -> None:
    """Both SHA-256 and MD5 digest challenges are answered correctly."""
    nvr = FakeNvr(algorithm=algorithm)
    client, _ = make_client(nvr)

    info = await client.device_info()

    assert info["serial"] == nvr.serial


async def test_wrong_password_is_auth_error() -> None:
    nvr = FakeNvr()
    client = HikNvrClient(FakeSession(nvr), "nvr.local", 80, "admin", "wrong")

    with pytest.raises(HikAuthError):
        await client.device_info()


async def test_wrong_username_is_auth_error() -> None:
    """The NVR user name is case-sensitive."""
    nvr = FakeNvr()
    client = HikNvrClient(FakeSession(nvr), "nvr.local", 80, "ADMIN", "secret")

    with pytest.raises(HikAuthError):
        await client.device_info()


async def test_digest_not_offered() -> None:
    nvr = FakeNvr(offer_digest=False)
    client, _ = make_client(nvr)

    with pytest.raises(HikNvrError, match="digest"):
        await client.device_info()


async def test_unsupported_digest_algorithm() -> None:
    nvr = FakeNvr(algorithm="SHA-256")
    nvr.challenge = lambda: 'Digest realm="x", nonce="n", algorithm=SHA-3'  # type: ignore[method-assign]
    client, _ = make_client(nvr)

    with pytest.raises(HikNvrError, match="Unsupported"):
        await client.device_info()


async def test_digest_defaults_to_md5_without_algorithm() -> None:
    """A challenge without an ``algorithm`` field means MD5 (RFC 7616)."""
    nvr = FakeNvr(algorithm="MD5")
    original = nvr.challenge
    nvr.challenge = lambda: original().replace(", algorithm=MD5", "")  # type: ignore[method-assign]
    client, _ = make_client(nvr)

    assert (await client.device_info())["serial"] == nvr.serial


async def test_low_privilege_is_permission_error() -> None:
    nvr = FakeNvr(low_privilege=True)
    client, _ = make_client(nvr)

    with pytest.raises(HikPermissionError):
        await client.device_info()


async def test_http_error_status() -> None:
    nvr = FakeNvr(server_error=True)
    client, _ = make_client(nvr)

    with pytest.raises(HikNvrError, match="HTTP 500"):
        await client.device_info()


async def test_connection_error_is_wrapped() -> None:
    nvr = FakeNvr(raise_exc=aiohttp.ClientConnectionError("down"))
    client, _ = make_client(nvr)

    with pytest.raises(HikNvrError, match="Cannot reach"):
        await client.device_info()


async def test_timeout_is_wrapped() -> None:
    nvr = FakeNvr(raise_exc=TimeoutError())
    client, _ = make_client(nvr)

    with pytest.raises(HikNvrError, match="Cannot reach"):
        await client.device_info()


async def test_ssl_error_is_its_own_error() -> None:
    nvr = FakeNvr(raise_exc=aiohttp.ClientSSLError(MagicMock(), OSError("bad certificate")))
    client, _ = make_client(nvr, use_ssl=True)

    with pytest.raises(HikSslError):
        await client.device_info()


# ---- transport options ---------------------------------------------------------------------


async def test_http_url_and_default_verification() -> None:
    client, session = make_client(FakeNvr())

    await client.device_info()

    assert session.calls[0]["url"] == "http://nvr.local:80/ISAPI/System/deviceInfo"
    assert session.calls[0]["ssl"] is None


async def test_https_verifies_certificate_by_default() -> None:
    client, session = make_client(FakeNvr(), use_ssl=True)

    await client.device_info()

    assert session.calls[0]["url"].startswith("https://")
    assert session.calls[0]["ssl"] is None


async def test_https_without_verification_disables_ssl_check() -> None:
    client, session = make_client(FakeNvr(), use_ssl=True, verify_ssl=False)

    await client.device_info()

    assert session.calls[0]["ssl"] is False


async def test_verify_flag_is_ignored_for_plain_http() -> None:
    client, session = make_client(FakeNvr(), verify_ssl=False)

    await client.device_info()

    assert session.calls[0]["ssl"] is None


# ---- reading -------------------------------------------------------------------------------


async def test_device_info() -> None:
    nvr = FakeNvr()
    client, _ = make_client(nvr)

    assert await client.device_info() == {
        "name": "Home NVR",
        "model": "Test NVR model",
        "serial": "TEST-SERIAL",
        "firmware": "V1.2.3",
    }


async def test_channel_names() -> None:
    client, _ = make_client(FakeNvr())

    assert await client.channel_names() == {1: "Garage", 2: "Garden"}


async def test_channel_names_empty_when_not_permitted() -> None:
    client, _ = make_client(FakeNvr(deny_channels=True))

    assert await client.channel_names() == {}


async def test_list_triggers_skips_non_channel_events() -> None:
    nvr = FakeNvr()
    client, _ = make_client(nvr)

    triggers = await client.list_triggers()

    assert [t.id for t in triggers] == [
        "VMD-1",
        "fielddetection-1",
        "fielddetection-2",
        "tamperdetection-2",
    ]
    assert triggers[0] == Trigger(id="VMD-1", event_type="VMD", channel=1, armed=True)
    assert [t.armed for t in triggers] == [True, True, True, False]


# ---- arm / disarm --------------------------------------------------------------------------


async def test_disarm_removes_center_linkage_only() -> None:
    nvr = FakeNvr()
    client, _ = make_client(nvr)

    failed = await client.set_armed(["VMD-1", "fielddetection-1"], False)

    assert failed == []
    assert not nvr.trigger("VMD-1").armed
    assert not nvr.trigger("fielddetection-1").armed
    assert nvr.trigger("fielddetection-2").armed  # not selected, untouched
    # The record linkage stays: only the surveillance-center block is removed.
    assert "record-1" in nvr.trigger("VMD-1").xml()


async def test_arm_adds_center_linkage() -> None:
    nvr = FakeNvr()
    client, _ = make_client(nvr)

    failed = await client.set_armed(["tamperdetection-2"], True)

    assert failed == []
    assert nvr.trigger("tamperdetection-2").armed


async def test_set_armed_skips_triggers_already_in_target_state() -> None:
    nvr = FakeNvr()
    client, _ = make_client(nvr)

    await client.set_armed(["VMD-1"], True)

    assert nvr.puts() == []


async def test_set_armed_reports_rejected_writes() -> None:
    nvr = FakeNvr(fail_put_ids={"fielddetection-1"})
    client, _ = make_client(nvr)

    failed = await client.set_armed(["VMD-1", "fielddetection-1", "fielddetection-2"], False)

    assert failed == ["fielddetection-1"]
    assert not nvr.trigger("VMD-1").armed
    assert nvr.trigger("fielddetection-1").armed


async def test_set_armed_reports_unknown_trigger_as_failed() -> None:
    client, _ = make_client(FakeNvr())

    assert await client.set_armed(["nope-9"], False) == ["nope-9"]


async def test_set_armed_propagates_auth_errors() -> None:
    nvr = FakeNvr(low_privilege=True)
    client, _ = make_client(nvr)

    with pytest.raises(HikPermissionError):
        await client.set_armed(["VMD-1"], False)


async def test_writing_flag_is_set_while_applying() -> None:
    nvr = FakeNvr(put_gate=asyncio.Event())
    client, _ = make_client(nvr)
    assert not client.writing

    task = asyncio.create_task(client.set_armed(["VMD-1"], False))
    for _ in range(20):
        await asyncio.sleep(0)
    assert client.writing

    nvr.put_gate.set()
    assert await task == []
    assert not client.writing


async def test_unexpected_trigger_ids_are_never_used_in_a_request_path() -> None:
    nvr = FakeNvr()
    nvr.triggers.append(FakeTrigger("../../System/factoryReset", "VMD", 1, True))
    client, _ = make_client(nvr)

    assert "../../System/factoryReset" not in [t.id for t in await client.list_triggers()]
    assert await client.set_armed(["../../System/factoryReset"], False) == [
        "../../System/factoryReset"
    ]
    assert all(".." not in path for _, path in nvr.requests)


async def test_http_error_does_not_echo_the_response_body() -> None:
    client, _ = make_client(FakeNvr(server_error=True))

    with pytest.raises(HikNvrError) as err:
        await client.device_info()

    assert "boom" not in str(err.value)
