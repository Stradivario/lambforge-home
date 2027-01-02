"""A server that speaks the protocol, and a home with things in it."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lambforge_home import connection as connection_module
from custom_components.lambforge_home.const import (
    CONF_ENTITIES,
    CONF_HOME_ID,
    CONF_SERVER,
    CONF_TOKEN,
    DOMAIN,
    FIRST_KINDS,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

TOKEN = "lfh_test"
CODE = "ABCD-EFGH"


@dataclass
class FakeServer:
    """Keeps everything it was ever sent, as text."""

    address: str = ""
    received: list[str] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    connections: int = 0
    # what it does
    revoked: bool = False
    beats: bool | None = True
    # None: one of before, that does not know the question
    protocol: int | None = 7
    # None: it takes what the home tells, and does not answer
    tells: bool | str | None = True
    # what became of what an automation asked for; None: it does not answer
    reports: str | None = "SENT"
    # what it says when it is asked what things are; None: it can not be asked
    answers: Any = None
    # it waits for this before it answers
    thought: asyncio.Event | None = None
    questions: list[dict[str, Any]] = field(default_factory=list)
    pairing: Any = None
    token: str = TOKEN
    status: int = 200
    _socket: web.WebSocketResponse | None = None
    _news: asyncio.Event = field(default_factory=asyncio.Event)

    async def api(self, request: web.Request) -> web.Response:
        """Change a code for a token."""
        self.received.append(await request.text())
        self.language = request.headers.get("x-lang")
        if self.status != 200:
            return web.Response(
                status=self.status, headers={"Location": "https://example.com/"}
            )
        return web.json_response(self.pairing)

    async def socket(self, request: web.Request) -> web.WebSocketResponse:
        """One connection of the home."""
        socket = web.WebSocketResponse(protocols=("graphql-ws",))
        await socket.prepare(request)
        self.connections += 1
        async for message in socket:
            self.received.append(message.data)
            data = message.json()
            if data["type"] == "connection_init":
                if self.revoked or data["payload"] != {
                    "homeToken": self.token,
                    "protocol": 7,
                }:
                    await socket.send_json(
                        {
                            "type": "connection_error",
                            "payload": {"message": "HOME_REVOKED"},
                        }
                    )
                    await socket.close(code=1011)
                    break
                self._socket = socket
                await socket.send_json({"type": "connection_ack"})
                continue
            self.messages.append(data)
            self._news.set()
            query = data["payload"]["query"]
            unknown = [
                word
                for word, since in (
                    ("homeProtocol", 2),
                    ("setup", 2),
                    ("homeTells", 3),
                    ("known", 4),
                    ("homeAsks", 5),
                    ("homeReports", 6),
                    ("homeRemembers", 7),
                )
                if word in query and (self.protocol or 1) < since
            ]
            if (self.protocol or 1) < 4 and (
                '"climate"' in message.data or '"known"' in message.data
            ):
                unknown.append("a field of protocol 4")
            if (self.protocol or 1) < 5 and '"hint"' in message.data:
                unknown.append("a field of protocol 5")
            kind = data["payload"].get("variables", {}).get("kind")
            if (self.protocol or 1) < 6 and kind and kind not in FIRST_KINDS:
                unknown.append("a kind of protocol 6")
            if unknown:
                # as graphql does: the whole question, for one unknown field
                await self.say(
                    {"id": data["id"], "type": "error", "payload": {"message": "no"}}
                )
                continue
            if "homeProtocol" in query:
                await self.result(data["id"], {"homeProtocol": self.protocol})
            if "homeBeat" in query and self.beats is not None:
                await self.result(data["id"], {"homeBeat": self.beats})
            elif "homeAnswer" in query:
                await self.result(data["id"], {"homeAnswer": True})
            elif "homeChanged" in query:
                await self.result(data["id"], {"homeChanged": True})
            elif "homeRemembers" in query:
                await self.result(data["id"], {"homeRemembers": not self.revoked})
            elif "homeKept" in query:
                await self.result(data["id"], {"homeKept": True})
            elif "homeAsks" in query:
                await self._answer(data)
            elif "homeReports" in query and self.reports is not None:
                await self.result(data["id"], {"homeReports": self.reports})
            elif "homeTells" in query and isinstance(self.tells, str):
                await self.say(
                    {
                        "id": data["id"],
                        "type": "data",
                        "payload": {"data": None, "errors": [{"message": self.tells}]},
                    }
                )
            elif "homeTells" in query and self.tells is not None:
                await self.result(data["id"], {"homeTells": self.tells})
        return socket

    async def _answer(self, data: dict[str, Any]) -> None:
        """Say whether it can be asked, or what the things are."""
        said: dict[str, Any] = {
            "offered": self.answers is not None,
            "problem": None,
            "things": [],
        }
        if question := data["payload"]["variables"].get("question"):
            self.questions.append(question)
            if self.thought:
                # nobody else waits meanwhile
                asyncio.get_running_loop().create_task(self._think(data["id"]))
                return
            said |= self._about(question)
        await self.result(data["id"], {"homeAsks": said})

    async def _think(self, name: str) -> None:
        assert self.thought
        await self.thought.wait()
        if self._socket is None or self._socket.closed:
            return
        said = {"offered": True, "problem": None, "things": []}
        said |= self._about(self.questions[-1])
        await self.result(name, {"homeAsks": said})

    def _about(self, question: dict[str, Any]) -> dict[str, Any]:
        """Their names -> what they are, as the test says; or a problem."""
        if isinstance(self.answers, str):
            return {"problem": self.answers}
        ids = {one["name"]: one["id"] for one in question["things"]}
        rooms = {one["name"]: one["id"] for one in question["rooms"]}
        return {
            "things": [
                {
                    "name": None,
                    "turned": False,
                    **more,
                    "id": ids.get(name, 9999),
                    "room": rooms.get(more.get("room")),
                }
                for name, more in self.answers.items()
            ]
        }

    async def result(self, name: str, data: dict[str, Any]) -> None:
        """Answer one mutation."""
        await self.say({"id": name, "type": "data", "payload": {"data": data}})
        await self.say({"id": name, "type": "complete"})

    async def say(self, message: Any) -> None:
        """Say anything to the home."""
        assert self._socket
        await self._socket.send_json(message)

    async def ask(self, kind: str, name: str = "", **more: Any) -> None:
        """Ask as the real one does."""
        request = {"homeRequests": {"id": name, "type": kind, **more}}
        await self.say(
            {"id": "requests", "type": "data", "payload": {"data": request}}
        )

    async def stop(self, _app: web.Application) -> None:
        """Do not wait for a home that is still connected."""
        if self._socket:
            await self._socket.close()

    async def drop(self) -> None:
        """Close the connection."""
        assert self._socket
        await self._socket.close()

    async def until(self, what: str, count: int = 1) -> dict[str, Any]:
        """Wait for the n-th message with this in its query."""
        async with asyncio.timeout(5):
            while True:
                found = [m for m in self.messages if what in m["payload"]["query"]]
                if len(found) >= count:
                    return found[count - 1]["payload"]["variables"]
                self._news.clear()
                await self._news.wait()

    def count(self, what: str) -> int:
        """Count the messages with this in their query."""
        return sum(what in m["payload"]["query"] for m in self.messages)


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations: None) -> None:
    """Home Assistant loads this integration."""


@pytest.fixture(autouse=True)
def _quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seconds become milliseconds."""
    monkeypatch.setattr(connection_module, "RETRY_MIN", 0.02)
    monkeypatch.setattr(connection_module, "BATCH", 0.05)


@asynccontextmanager
async def _serve(home: str, name: str, token: str) -> AsyncGenerator[FakeServer]:
    fake = FakeServer(
        token=token,
        pairing={"data": {"pairHome": {"id": home, "name": name, "token": token}}},
    )
    app = web.Application()
    app.router.add_post("/api", fake.api)
    app.router.add_get("/subscriptions", fake.socket)
    app.on_shutdown.append(fake.stop)
    async with TestServer(app) as running:
        fake.address = f"http://127.0.0.1:{running.port}"
        yield fake


@pytest.fixture
async def server(socket_enabled: None) -> AsyncGenerator[FakeServer]:
    """Run the fake server on this machine."""
    async with _serve("h1", "Test home", TOKEN) as fake:
        yield fake


@pytest.fixture
async def other(socket_enabled: None) -> AsyncGenerator[FakeServer]:
    """Another server, which knows nothing of the first."""
    async with _serve("h9", "Moved home", "lfh_other") as fake:
        yield fake


@pytest.fixture
def home(hass: HomeAssistant) -> None:
    """Two floors, three rooms, and something that nobody should know of."""
    floors = fr.async_get(hass)
    ground = floors.async_create("Ground floor", level=0)
    attic = floors.async_create("Secret attic", level=2)
    areas = ar.async_get(hass)
    kitchen = areas.async_create("Kitchen", floor_id=ground.floor_id)
    areas.async_create("Secret room", floor_id=attic.floor_id)
    hall = areas.async_create("Hall")

    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "1")}
    )
    dr.async_get(hass).async_update_device(device.id, area_id=hall.id)
    entities = er.async_get(hass)
    entities.async_get_or_create(
        "sensor", "test", "t", suggested_object_id="kitchen_temperature"
    )
    entities.async_update_entity("sensor.kitchen_temperature", area_id=kitchen.id)
    entities.async_get_or_create(
        "light", "test", "l", suggested_object_id="hall", device_id=device.id
    )
    hass.states.async_set(
        "sensor.kitchen_temperature",
        "21.4",
        {
            "friendly_name": "Kitchen temperature",
            "unit_of_measurement": "°C",
            "device_class": "temperature",
        },
    )
    areas.async_update(kitchen.id, temperature_entity_id="sensor.kitchen_temperature")
    hass.states.async_set("light.hall", "on", {"friendly_name": "Hall light"})
    hass.states.async_set(
        "sensor.covert",
        "4242",
        {
            "friendly_name": "Covert thing",
            "unit_of_measurement": "°C",
            "device_class": "temperature",
        },
    )
    areas.async_update(hall.id, temperature_entity_id="sensor.covert")


@pytest.fixture
def entry(hass: HomeAssistant, server: FakeServer, home: None) -> MockConfigEntry:
    """A connected home with two things chosen."""
    made = MockConfigEntry(
        domain=DOMAIN,
        title="Test home",
        unique_id="h1",
        data={CONF_SERVER: server.address, CONF_HOME_ID: "h1", CONF_TOKEN: TOKEN},
        options={CONF_ENTITIES: ["sensor.kitchen_temperature", "light.hall"]},
    )
    made.add_to_hass(hass)
    return made
