"""A tiny in-memory Hikvision NVR that speaks just enough ISAPI for the tests.

``FakeSession`` mimics the part of ``aiohttp.ClientSession`` that the client uses, so the real
``HikNvrClient`` (digest authentication, XML editing) runs end to end against ``FakeNvr``.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass, field

REALM = "FakeNVR"
NONCE = "abc123nonce"

CENTER = (
    "<EventTriggerNotification>\n<id>center</id>\n"
    "<notificationMethod>center</notificationMethod>\n</EventTriggerNotification>\n"
)
RECORD = (
    "<EventTriggerNotification>\n<id>record-1</id>\n"
    "<notificationMethod>record</notificationMethod>\n</EventTriggerNotification>\n"
)


@dataclass
class FakeTrigger:
    """One event linkage."""

    id: str
    event_type: str
    channel: int | None
    armed: bool

    def xml(self) -> str:
        channel = (
            f"<dynVideoInputChannelID>{self.channel}</dynVideoInputChannelID>\n"
            if self.channel is not None
            else ""
        )
        return (
            "<EventTrigger>\n"
            f"<id>{self.id}</id>\n<eventType>{self.event_type}</eventType>\n{channel}"
            f"<EventTriggerNotificationList>\n{RECORD}{CENTER if self.armed else ''}"
            "</EventTriggerNotificationList>\n</EventTrigger>\n"
        )


def default_triggers() -> list[FakeTrigger]:
    return [
        FakeTrigger("VMD-1", "VMD", 1, True),
        FakeTrigger("fielddetection-1", "fielddetection", 1, True),
        FakeTrigger("fielddetection-2", "fielddetection", 2, True),
        FakeTrigger("tamperdetection-2", "tamperdetection", 2, False),
        FakeTrigger("diskfull", "diskfull", None, True),  # not per-channel, must be ignored
    ]


@dataclass
class FakeNvr:
    """State and behaviour switches of the fake NVR."""

    username: str = "admin"
    password: str = "secret"
    algorithm: str = "SHA-256"
    serial: str = "TEST-SERIAL"
    device_name: str = "Home NVR"
    model: str = "Test NVR model"
    firmware: str = "V1.2.3"
    channels: dict[int, str] = field(default_factory=lambda: {1: "Garage", 2: "Garden"})
    triggers: list[FakeTrigger] = field(default_factory=default_triggers)
    # behaviour switches
    offer_digest: bool = True
    low_privilege: bool = False
    deny_channels: bool = False
    fail_put_ids: set[str] = field(default_factory=set)  # PUT answers HTTP 500
    ignore_put_ids: set[str] = field(default_factory=set)  # PUT answers OK but changes nothing
    server_error: bool = False  # every request answers HTTP 500
    raise_exc: BaseException | None = None  # raised by every request
    put_gate: asyncio.Event | None = None  # PUTs wait for this event when set
    # request log: (method, path)
    requests: list[tuple[str, str]] = field(default_factory=list)

    def trigger(self, trigger_id: str) -> FakeTrigger:
        return next(t for t in self.triggers if t.id == trigger_id)

    def armed_ids(self) -> list[str]:
        return sorted(t.id for t in self.triggers if t.armed and t.channel is not None)

    def set_all(self, armed: bool) -> None:
        for t in self.triggers:
            t.armed = armed

    def puts(self) -> list[str]:
        return [path for method, path in self.requests if method == "PUT"]

    # ---- digest -------------------------------------------------------------------------

    def challenge(self) -> str:
        return f'Digest realm="{REALM}", qop="auth", nonce="{NONCE}", algorithm={self.algorithm}'

    def _valid(self, method: str, header: str) -> bool:
        fields = {k: a or b for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^\s,]+))', header)}
        if fields.get("username") != self.username or fields.get("realm") != REALM:
            return False
        hash_fn = {
            "MD5": hashlib.md5,
            "SHA-256": hashlib.sha256,
        }[self.algorithm]

        def h(value: str) -> str:
            return hash_fn(value.encode()).hexdigest()

        ha1 = h(f"{self.username}:{REALM}:{self.password}")
        ha2 = h(f"{method}:{fields['uri']}")
        expected = h(f"{ha1}:{NONCE}:{fields['nc']}:{fields['cnonce']}:auth:{ha2}")
        return fields.get("response") == expected and fields.get("nonce") == NONCE

    # ---- request handling ---------------------------------------------------------------

    async def handle(
        self, method: str, path: str, headers: dict[str, str], body: str | None
    ) -> tuple[int, dict[str, str], str]:
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.server_error:
            return 500, {}, "boom"
        auth = headers.get("Authorization")
        if auth is None:
            if not self.offer_digest:
                return 401, {"WWW-Authenticate": 'Basic realm="x"'}, ""
            return 401, {"WWW-Authenticate": self.challenge()}, ""
        if not self._valid(method, auth):
            return 401, {"WWW-Authenticate": self.challenge()}, ""
        if self.low_privilege:
            return (
                403,
                {},
                "<ResponseStatus><subStatusCode>lowPrivilege</subStatusCode></ResponseStatus>",
            )
        self.requests.append((method, path))
        return await self._route(method, path, body)

    async def _route(self, method: str, path: str, body: str | None) -> tuple[int, dict, str]:
        if path == "/ISAPI/System/deviceInfo":
            return (
                200,
                {},
                (
                    f"<DeviceInfo><deviceName>{self.device_name}</deviceName>"
                    f"<model>{self.model}</model><serialNumber>{self.serial}</serialNumber>"
                    f"<firmwareVersion>{self.firmware}</firmwareVersion></DeviceInfo>"
                ),
            )
        if path == "/ISAPI/ContentMgmt/InputProxy/channels":
            if self.deny_channels:
                return 403, {}, "forbidden"
            items = "".join(
                f"<InputProxyChannel><id>{i}</id><name>{n}</name></InputProxyChannel>"
                for i, n in self.channels.items()
            )
            return 200, {}, f"<InputProxyChannelList>{items}</InputProxyChannelList>"
        if path == "/ISAPI/Event/triggers":
            return (
                200,
                {},
                (
                    "<EventTriggerList>"
                    + "".join(t.xml() for t in self.triggers)
                    + "</EventTriggerList>"
                ),
            )
        match = re.fullmatch(r"/ISAPI/Event/triggers/([\w-]+)", path)
        if match:
            trigger_id = match.group(1)
            trigger = next((t for t in self.triggers if t.id == trigger_id), None)
            if trigger is None:
                return 404, {}, "not found"
            if method == "GET":
                return 200, {}, '<?xml version="1.0" encoding="UTF-8"?>\n' + trigger.xml()
            if method == "PUT":
                if self.put_gate is not None:
                    await self.put_gate.wait()
                if trigger_id in self.fail_put_ids:
                    return 500, {}, "device busy"
                if trigger_id not in self.ignore_put_ids:
                    trigger.armed = "<notificationMethod>center</notificationMethod>" in (
                        body or ""
                    )
                return 200, {}, "<ResponseStatus><statusString>OK</statusString></ResponseStatus>"
        return 404, {}, "not found"


class FakeResponse:
    """Async-context-manager response like aiohttp's."""

    def __init__(self, status: int, headers: dict[str, str], text: str) -> None:
        self.status = status
        self.headers = headers
        self._text = text

    async def text(self) -> str:
        return self._text

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Request:
    def __init__(self, coro) -> None:
        self._coro = coro

    async def __aenter__(self) -> FakeResponse:
        return await self._coro

    async def __aexit__(self, *exc: object) -> None:
        return None


class FakeSession:
    """Stands in for ``aiohttp.ClientSession`` and records how it was called."""

    def __init__(self, nvr: FakeNvr) -> None:
        self.nvr = nvr
        self.calls: list[dict] = []

    def request(self, method, url, *, timeout=None, headers=None, data=None, ssl=None):
        self.calls.append({"method": method, "url": url, "ssl": ssl})
        path = "/" + url.split("/", 3)[3]

        async def run() -> FakeResponse:
            body = data.decode() if isinstance(data, bytes) else data
            status, resp_headers, text = await self.nvr.handle(method, path, headers or {}, body)
            return FakeResponse(status, resp_headers, text)

        return _Request(run())
