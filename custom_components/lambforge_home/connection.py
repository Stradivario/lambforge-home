"""The one connection to the server: outbound, and only for answers.

The server can say four things (`_HANDLERS`), and none of them does anything
in the home. One hands us a note to keep: how the page of the house looks
(house.py). There is no message that calls a service, and no code here that
could.
"""

import asyncio
from collections.abc import Awaitable, Callable
from itertools import count
import json
import logging
import random
from typing import Any, Final

from aiohttp import ClientError, ClientSession, ClientWebSocketResponse, WSMsgType

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from .address import Server
from .const import (
    ANSWER_WITHIN,
    BATCH,
    BEAT_EVERY,
    PROTOCOL,
    RETRY_MAX,
    RETRY_MIN,
    STEADY_AFTER,
    WATCH_FOR,
)
from .house import HouseSetup
from .shown import Shown, looks_same

_LOGGER = logging.getLogger(__name__)

# What the server says to a token that opens nothing any more. Everything else
# means "try again later".
_REVOKED: Final = "HOME_REVOKED"
_PROTOCOL: Final = "graphql-ws"
_LARGEST: Final = 64 * 1024
_REQUESTS_ID: Final = "requests"

_REQUESTS = "subscription { homeRequests { id type } }"
# Protocol 2. A server refuses a whole question for one field it does not
# know, so these go only to one that said it knows them.
_ASK_PROTOCOL = "query { homeProtocol }"
_REQUESTS_2 = """subscription { homeRequests { id type setup {
  parts { kind id turned full }
  rooms { id name level hidden temperatureId shows }
} } }"""
_BEAT = "mutation { homeBeat }"
_ANSWER = """mutation (
  $id: String!
  $floors: [HomeFloorInput!]!
  $areas: [HomeAreaInput!]!
  $entities: [HomeEntityInput!]!
) { homeAnswer(id: $id, floors: $floors, areas: $areas, entities: $entities) }"""
_ANSWER_2 = """mutation (
  $id: String!
  $floors: [HomeFloorInput!]!
  $areas: [HomeAreaInput!]!
  $entities: [HomeEntityInput!]!
  $setup: HouseSetupInput
) {
  homeAnswer(
    id: $id, floors: $floors, areas: $areas, entities: $entities, setup: $setup
  )
}"""
_KEPT = """mutation ($id: String!, $problem: HouseSetupProblem) {
  homeKept(id: $id, problem: $problem)
}"""
_CHANGED = """mutation ($entities: [HomeEntityInput!]!, $gone: [String!]!) {
  homeChanged(entities: $entities, gone: $gone)
}"""


class Revoked(Exception):
    """The owner disconnected this home."""


class Lost(Exception):
    """The connection is no good any more."""


class Connection:
    """Keeps the home connected until it is disconnected by its owner."""

    def __init__(
        self,
        hass: HomeAssistant,
        session: ClientSession,
        server: Server,
        token: str,
        shown: Shown,
        setup: HouseSetup,
    ) -> None:
        """Nothing is opened yet: that is `run`."""
        self._hass = hass
        self._session = session
        self._server = server
        self._token = token
        self._shown = shown
        self._setup = setup
        self._protocol = 1
        self._watched_until = 0.0
        self._changed: set[str] = set()
        self._has_changes = asyncio.Event()
        self._beat_heard = asyncio.Event()
        self._ids = count(1)
        self.connected = False

    async def run(self) -> None:
        """Connect, and again whenever it breaks. Raises Revoked, or never ends."""
        stop = (
            async_track_state_change_event(
                self._hass, self._shown.ids, self._on_change
            )
            if self._shown.ids
            else lambda: None
        )
        try:
            wait = RETRY_MIN
            while True:
                started = self._now()
                try:
                    await self._connect()
                except (ClientError, TimeoutError, OSError, Lost) as error:
                    _LOGGER.debug("Not connected: %s", type(error).__name__)
                except Revoked:
                    raise
                except Exception as error:  # noqa: BLE001
                    # a mistake of ours must not leave the home offline for ever;
                    # its text may hold something of the home, so only its kind
                    _LOGGER.error("Unexpected %s", type(error).__name__)
                self._went()
                if self._now() - started > STEADY_AFTER:
                    wait = RETRY_MIN
                await asyncio.sleep(wait * random.uniform(0.5, 1.5))
                wait = min(wait * 2, RETRY_MAX)
        finally:
            stop()
            self._went()

    def _now(self) -> float:
        return self._hass.loop.time()

    def _went(self) -> None:
        if self.connected:
            _LOGGER.info("The connection to the server was lost")
        self.connected = False
        self._watched_until = 0.0
        self._changed.clear()
        self._has_changes.clear()

    async def _connect(self) -> None:
        async with asyncio.timeout(ANSWER_WITHIN):
            socket = await self._session.ws_connect(
                self._server.socket, protocols=(_PROTOCOL,), max_msg_size=_LARGEST
            )
        async with socket:
            async with asyncio.timeout(ANSWER_WITHIN):
                await self._greet(socket)
            self.connected = True
            _LOGGER.info("Connected to the server")
            await self._first_of(
                self._listen(socket), self._beat(socket), self._tell(socket)
            )

    @staticmethod
    async def _first_of(*parts: Any) -> None:
        """Run all of them until one ends, and raise what it ended with."""
        tasks = [asyncio.ensure_future(part) for part in parts]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        errors = [error for task in done if (error := task.exception())]
        # being disconnected by the owner is said before anything else
        errors.sort(key=lambda error: not isinstance(error, Revoked))
        raise errors[0] if errors else Lost

    async def _greet(self, socket: ClientWebSocketResponse) -> None:
        await socket.send_json(
            {
                "type": "connection_init",
                "payload": {"homeToken": self._token, "protocol": PROTOCOL},
            }
        )
        while True:
            match await self._receive(socket):
                case {"type": "connection_ack"}:
                    break
                case {"type": "connection_error", "payload": {"message": message}}:
                    raise Revoked if message == _REVOKED else Lost
        self._protocol = await self._learn_protocol(socket)
        await self._start(
            socket,
            _REQUESTS if self._protocol < 2 else _REQUESTS_2,
            name=_REQUESTS_ID,
        )

    async def _learn_protocol(self, socket: ClientWebSocketResponse) -> int:
        """Return what both of us speak; a server of before does not know."""
        await self._start(socket, _ASK_PROTOCOL, name="protocol")
        while True:
            match await self._receive(socket):
                case {
                    "type": "data",
                    "id": "protocol",
                    "payload": {"data": {"homeProtocol": int(theirs)}},
                }:
                    return min(theirs, PROTOCOL)
                case {"type": "data" | "error" | "complete", "id": "protocol"}:
                    return 1

    async def _receive(self, socket: ClientWebSocketResponse) -> Any:
        """Return the next message; what can not be read ends the connection."""
        message = await socket.receive()
        if message.type is not WSMsgType.TEXT:
            raise Lost
        try:
            return json.loads(message.data)
        except ValueError as error:
            raise Lost from error

    async def _start(
        self,
        socket: ClientWebSocketResponse,
        query: str,
        variables: dict[str, Any] | None = None,
        name: str | None = None,
    ) -> None:
        # a socket that takes nothing any more must not hold us for ever
        async with asyncio.timeout(ANSWER_WITHIN):
            await socket.send_json(
                {
                    "id": name or str(next(self._ids)),
                    "type": "start",
                    "payload": {"query": query, "variables": variables or {}},
                }
            )

    # --- what the server says ---

    async def _listen(self, socket: ClientWebSocketResponse) -> None:
        while True:
            match await self._receive(socket):
                case {
                    "type": "data",
                    "id": "requests",
                    "payload": {"data": {"homeRequests": {"id": str(), "type": str()}}}
                    as payload,
                }:
                    await self._handle(socket, payload["data"]["homeRequests"])
                case {"type": "data" | "complete" | "error", "id": "requests"}:
                    # it does not ask any more: a new connection will
                    raise Lost
                case {"type": "data", "payload": {"data": {"homeBeat": True}}}:
                    self._beat_heard.set()
                case {
                    "type": "data",
                    "payload": {
                        "data": {"homeBeat": False}
                        | {"homeAnswer": False}
                        | {"homeChanged": False}
                        | {"homeKept": False}
                    },
                }:
                    raise Revoked

    async def _handle(
        self, socket: ClientWebSocketResponse, request: dict[str, Any]
    ) -> None:
        handler = self._HANDLERS.get(request["type"])
        if handler is None:
            _LOGGER.warning("The server asked for something unknown; refused")
            return
        await handler(self, socket, request)

    async def _on_snapshot(
        self, socket: ClientWebSocketResponse, request: dict[str, Any]
    ) -> None:
        self._changed.clear()
        await self._shown.learn()
        answer = {"id": request["id"], **self._shown.snapshot()}
        if self._protocol < 2:
            await self._start(socket, _ANSWER, answer)
            return
        setup = self._setup.shown(*self._shown.may_be_named())
        await self._start(socket, _ANSWER_2, {**answer, "setup": setup})

    async def _on_setup(
        self, socket: ClientWebSocketResponse, request: dict[str, Any]
    ) -> None:
        # one that does not say what to keep did not ask to forget it either
        problem = (
            await self._setup.keep(request["setup"], *self._shown.may_be_named())
            if "setup" in request
            else "WRONG"
        )
        await self._start(
            socket, _KEPT, {"id": request["id"], "problem": problem}
        )

    async def _on_watch(
        self, _socket: ClientWebSocketResponse, _request: dict[str, Any]
    ) -> None:
        now = self._now()
        if now >= self._watched_until:
            # nobody looked for a while: whoever does now missed something
            self._note(self._shown.ids)
        self._watched_until = now + WATCH_FOR

    async def _on_revoked(
        self, _socket: ClientWebSocketResponse, _request: dict[str, Any]
    ) -> None:
        raise Revoked

    _HANDLERS: Final[
        dict[
            str,
            Callable[
                ["Connection", ClientWebSocketResponse, dict[str, Any]],
                Awaitable[None],
            ],
        ]
    ] = {
        "SNAPSHOT": _on_snapshot,
        "WATCH": _on_watch,
        "REVOKED": _on_revoked,
        "SETUP": _on_setup,
    }

    # --- what we say ---

    async def _beat(self, socket: ClientWebSocketResponse) -> None:
        while True:
            self._beat_heard.clear()
            await self._start(socket, _BEAT)
            # a connection may be dead without either side being told
            async with asyncio.timeout(ANSWER_WITHIN):
                await self._beat_heard.wait()
            await asyncio.sleep(BEAT_EVERY)

    @callback
    def _on_change(self, event: Event[EventStateChangedData]) -> None:
        if self._now() < self._watched_until and not looks_same(
            event.data["old_state"], event.data["new_state"]
        ):
            self._note((event.data["entity_id"],))

    def _note(self, ids: tuple[str, ...]) -> None:
        self._changed.update(ids)
        self._has_changes.set()

    async def _tell(self, socket: ClientWebSocketResponse) -> None:
        """Send what changed, at most once a second, as it is at that moment."""
        while True:
            await self._has_changes.wait()
            await asyncio.sleep(BATCH)
            ids, self._changed = self._changed, set()
            self._has_changes.clear()
            if not ids or self._now() >= self._watched_until:
                continue
            entities, gone = self._shown.changes(ids)
            await self._start(socket, _CHANGED, {"entities": entities, "gone": gone})
