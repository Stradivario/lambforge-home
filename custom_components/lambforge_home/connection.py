"""The one connection to the server: outbound, and only for answers.

What the home tells by itself goes through it too (tell.py), and the one question
what its things are, when the person presses for it (ask.py). The server can say
five things (`_HANDLERS`), and none of them does anything
in the home. One asks how the last day was (day.py). One hands us a note to keep: how the page of the house looks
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
    ASK_PROTOCOL,
    ASKED_WITHIN,
    BATCH,
    BEAT_EVERY,
    FIRST_KINDS,
    MORE_PROTOCOL,
    OBJECTS_PROTOCOL,
    PROTOCOL,
    READY_WITHIN,
    RETRY_MAX,
    RETRY_MIN,
    STEADY_AFTER,
    TELL_PROTOCOL,
    WATCH_FOR,
)
from .day import NoDay, read_day
from .house import HouseSetup, as_before
from .shown import Shown, compact, looks_same

_LOGGER = logging.getLogger(__name__)

# What the server says to a token that opens nothing any more. Everything else
# means "try again later".
_REVOKED: Final = "HOME_REVOKED"
_PROTOCOL: Final = "graphql-ws"
_LARGEST: Final = 64 * 1024
_DISCONNECTED: Final = {"data": {"homeTells": False}}
_REPORT_DISCONNECTED: Final = {"data": {"homeReports": "DISCONNECTED"}}
_REQUESTS_ID: Final = "requests"

_REQUESTS = "subscription { homeRequests { id type } }"
# Protocol 2. A server refuses a whole question for one field it does not
# know, so these go only to one that said it knows them.
_ASK_PROTOCOL = "query { homeProtocol }"
_REQUESTS_2 = """subscription { homeRequests { id type setup {
  parts { kind id turned full }
  rooms { id name level hidden temperatureId shows }
} } }"""
# Protocol 4: also what was known when the house was arranged.
_REQUESTS_4 = _REQUESTS_2.replace("shows }", "shows }\n  known")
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


_TELLS = """mutation (
  $kind: HomeNewsKind!, $names: [String!]!, $number: Int, $room: String
) { homeTells(kind: $kind, names: $names, number: $number, room: $room) }"""


# Protocol 5. Without a question it only says whether it may be asked.
_ASKS = """mutation ($question: ArrangeQuestionInput) {
  homeAsks(question: $question) {
    offered problem things { id kind name room turned }
  }
}"""


# Protocol 6. An automation of the person asked that something is told.
_REPORTS = """mutation ($kind: HomeReportKind!, $name: String!, $room: String) {
  homeReports(kind: $kind, name: $name, room: $room)
}"""


# Protocol 7. The answer to DAY, or why there is none.
_DAY = """mutation ($id: String!, $problem: HomeDayProblem, $day: HomeDayInput) {
  homeRemembers(id: $id, problem: $problem, day: $day)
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
        # who waits for the last day: the ids of their questions
        self._wanted: list[str] = []
        self._is_wanted = asyncio.Event()
        self._beat_heard = asyncio.Event()
        self._ids = count(1)
        self._socket: ClientWebSocketResponse | None = None
        # what was told and not answered yet: the id of the message -> is it over
        self._told: dict[str, asyncio.Future[bool]] = {}
        # what was asked and not answered yet: the id of the message -> the answer
        self._asked: dict[str, asyncio.Future[Any]] = {}
        self._offers_to_ask = False
        self._is_ready = asyncio.Event()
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

    @property
    def _is_new(self) -> bool:
        """Does the server know the objects of a house and what is measured."""
        return self._protocol >= OBJECTS_PROTOCOL

    @property
    def _knows_hints(self) -> bool:
        """Does the server take what was submitted of an answer."""
        return self._protocol >= ASK_PROTOCOL

    def _now(self) -> float:
        return self._hass.loop.time()

    def _went(self) -> None:
        if self.connected:
            _LOGGER.info("The connection to the server was lost")
        self.connected = False
        self._socket = None
        self._is_ready.clear()
        for asked in self._asked.values():
            if not asked.done():
                asked.set_result(None)
        for answer in self._told.values():
            if not answer.done():
                answer.set_result(False)
        self._watched_until = 0.0
        self._changed.clear()
        self._has_changes.clear()
        self._wanted.clear()
        self._is_wanted.clear()

    async def _connect(self) -> None:
        async with asyncio.timeout(ANSWER_WITHIN):
            socket = await self._session.ws_connect(
                self._server.socket, protocols=(_PROTOCOL,), max_msg_size=_LARGEST
            )
        async with socket:
            async with asyncio.timeout(ANSWER_WITHIN):
                await self._greet(socket)
            self._socket = socket
            self.connected = True
            self._is_ready.set()
            _LOGGER.info("Connected to the server")
            await self._first_of(
                self._listen(socket),
                self._beat(socket),
                self._tell(socket),
                self._remember(socket),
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
        self._offers_to_ask = self._protocol >= ASK_PROTOCOL and (
            await self._learn_offer(socket)
        )
        await self._start(
            socket,
            _REQUESTS_4
            if self._is_new
            else _REQUESTS_2
            if self._protocol > 1
            else _REQUESTS,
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

    async def _learn_offer(self, socket: ClientWebSocketResponse) -> bool:
        """Can this server be asked what our things are? Says nothing of them."""
        await self._start(socket, _ASKS, name="offer")
        while True:
            match await self._receive(socket):
                case {
                    "type": "data",
                    "id": "offer",
                    "payload": {"data": {"homeAsks": {"offered": bool(offered)}}},
                }:
                    return offered
                case {"type": "data" | "error" | "complete", "id": "offer"}:
                    return False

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
                },
                dumps=compact,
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
                case {"type": "data", "payload": payload} if (
                    payload == _REPORT_DISCONNECTED
                ):
                    raise Revoked
                case {
                    "type": "data" | "error",
                    "id": str(name),
                    "payload": payload,
                } if name in self._asked:
                    if not self._asked[name].done():
                        self._asked[name].set_result(payload)
                case {
                    "type": "data" | "error",
                    "id": str(name),
                    "payload": payload,
                } if name in self._told and payload != _DISCONNECTED:
                    # refused is over, too: saying it again would not help
                    if not self._told[name].done():
                        self._told[name].set_result(True)
                case {
                    "type": "data",
                    "payload": {
                        "data": {"homeBeat": False}
                        | {"homeAnswer": False}
                        | {"homeChanged": False}
                        | {"homeKept": False}
                        | {"homeTells": False}
                        | {"homeRemembers": False}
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
        answer = {"id": request["id"], **self._snapshot()}
        if self._protocol < 2:
            await self._start(socket, _ANSWER, answer)
            return
        setup = self._setup.shown(*self._shown.may_be_named())
        if setup is not None and not self._is_new:
            setup = as_before(setup)
        await self._start(socket, _ANSWER_2, {**answer, "setup": setup})

    def _snapshot(self) -> dict[str, Any]:
        return self._shown.snapshot(climate=self._is_new, hints=self._knows_hints)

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

    async def _on_day(
        self, _socket: ClientWebSocketResponse, request: dict[str, Any]
    ) -> None:
        # it takes seconds, and the server is heard meanwhile
        self._wanted.append(request["id"])
        self._is_wanted.set()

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
        "DAY": _on_day,
    }

    # --- what we say ---

    @property
    def can_tell(self) -> bool | None:
        """Does the server take what a home tells; None = we do not know now."""
        return self._protocol >= TELL_PROTOCOL if self.connected else None

    @property
    def can_tell_more(self) -> bool | None:
        """Does it know what came with protocol 6; None = we do not know now."""
        return self._protocol >= MORE_PROTOCOL if self.connected else None

    async def tell(self, news: dict[str, Any]) -> bool:
        """Tell the owner something. False: try again, it did not get there.

        Only an answer counts: when the power goes, the router often goes first.
        """
        socket = self._socket
        if socket is None or not self.can_tell:
            return False
        if news["kind"] not in FIRST_KINDS and not self.can_tell_more:
            return False
        name = str(next(self._ids))
        answer = self._told[name] = self._hass.loop.create_future()
        try:
            await self._start(socket, _TELLS, news, name=name)
            async with asyncio.timeout(ANSWER_WITHIN):
                return await answer
        except (ClientError, TimeoutError, OSError):
            return False
        finally:
            del self._told[name]

    async def can_ask(self) -> bool:
        """May it be asked what our things are; waits for a connection in the making."""
        try:
            async with asyncio.timeout(READY_WITHIN):
                await self._is_ready.wait()
        except TimeoutError:
            return False
        return self._offers_to_ask

    async def ask(self, question: dict[str, Any]) -> dict[str, Any] | None:
        """Ask it, once. None = there was no answer; it is never asked again by us.

        Called from one place: after the person confirmed what is sent.
        """
        if not self._offers_to_ask:
            return None
        match await self._answer_to(_ASKS, {"question": question}, ASKED_WITHIN):
            case {"data": {"homeAsks": dict(answer)}}:
                return answer
        return None

    async def report(self, kind: str, name: str, room: str | None) -> str | None:
        """Tell what an automation asked for, once: what became of it.

        None = there was no answer. It is not said again by us: whoever asked
        knows what to do instead.
        """
        said = {"kind": kind, "name": name, "room": room}
        match await self._answer_to(_REPORTS, said, ANSWER_WITHIN):
            case {"data": {"homeReports": str(result)}}:
                return result
        return None

    async def _answer_to(
        self, query: str, variables: dict[str, Any], within: float
    ) -> Any:
        """Say something and wait for what is said to it; None = nothing was."""
        socket = self._socket
        if socket is None:
            return None
        name = str(next(self._ids))
        asked = self._asked[name] = self._hass.loop.create_future()
        try:
            await self._start(socket, query, variables, name=name)
            async with asyncio.timeout(within):
                return await asked
        except (ClientError, TimeoutError, OSError):
            return None
        finally:
            del self._asked[name]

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
            entities, gone = self._shown.changes(
                ids, climate=self._is_new, hints=self._knows_hints
            )
            await self._start(socket, _CHANGED, {"entities": entities, "gone": gone})

    async def _remember(self, socket: ClientWebSocketResponse) -> None:
        """Say how the last day was: read once for all who wait, one at a time."""
        while True:
            await self._is_wanted.wait()
            ids, self._wanted = self._wanted, []
            self._is_wanted.clear()
            answer: dict[str, Any] = {"problem": None, "day": None}
            try:
                answer["day"] = await read_day(self._hass, self._shown)
            except NoDay as why:
                answer["problem"] = why.problem
            for one in ids:
                await self._start(socket, _DAY, {"id": one, **answer})
