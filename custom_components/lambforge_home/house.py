"""How the person arranged the page of their house, kept here.

It is made on the page and comes back with every answer; the server does not
keep it. It is only about a picture: which of the chosen things is the sun,
what floor a room is on. Nothing in it is ever done, and it can name only what
was chosen here, so it does not let anything more out.
"""

from collections import deque
from collections.abc import Collection
import re
from typing import Any, Final

import probatio

from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.helpers.storage import Store

from .const import (
    DOMAIN,
    MAX_ENTITIES,
    MAX_PARTS,
    MAX_ROOM_NAME,
    MAX_ROOM_VALUES,
    MAX_ROOMS,
    MAX_SAVES_A_MINUTE,
    MAX_TEXT,
)

type Setup = dict[str, Any]

_VERSION: Final = 1
_KINDS: Final = (
    "SOLAR",
    "BATTERY",
    "BATTERY_LEVEL",
    "GRID",
    "LOAD",
    "WATER",
    "HEAT",
)
# Since protocol 4.
_OBJECTS: Final = (
    "WELL",
    "PUMP",
    "GROW_LAMP",
    "GROW_FAN",
    "GROW_PUMP",
    "WASHER",
    "PRINTER",
    "LAMP",
)
_ROOM: Final = re.compile(r"[\w-]*", re.ASCII)


def _whole(value: Any) -> int:
    # True is an int for Python
    if type(value) is not int:
        raise probatio.Invalid("not a whole number")
    return value


def _entity(value: Any) -> str:
    if (
        not isinstance(value, str)
        or len(value) > MAX_TEXT
        or not valid_entity_id(value)
    ):
        raise probatio.Invalid("not an entity")
    return value


def _room(value: Any) -> str:
    if (
        not isinstance(value, str)
        or len(value) > MAX_TEXT
        or not _ROOM.fullmatch(value)
    ):
        raise probatio.Invalid("not a room")
    return value


def _between(low: int, high: int) -> Any:
    return probatio.Any(None, probatio.All(_whole, probatio.Range(min=low, max=high)))


# Closed: what is not named here makes the whole thing wrong.
_SCHEMA: Final = probatio.Schema(
    {
        probatio.Required("parts"): probatio.All(
            [
                {
                    probatio.Required("kind"): probatio.In((*_KINDS, *_OBJECTS)),
                    probatio.Required("id"): _entity,
                    probatio.Required("turned"): bool,
                    probatio.Required("full"): _between(1, 1_000_000),
                }
            ],
            probatio.Length(max=MAX_PARTS),
        ),
        probatio.Required("rooms"): probatio.All(
            [
                {
                    probatio.Required("id"): _room,
                    probatio.Required("name"): probatio.Any(
                        None, probatio.All(str, probatio.Length(max=MAX_ROOM_NAME))
                    ),
                    probatio.Required("level"): _between(-3, 9),
                    probatio.Required("hidden"): bool,
                    probatio.Required("temperatureId"): probatio.Any(None, _entity),
                    probatio.Required("shows"): probatio.All(
                        [_entity], probatio.Length(max=MAX_ROOM_VALUES)
                    ),
                }
            ],
            probatio.Length(max=MAX_ROOMS),
        ),
        # what was shown when it was arranged; nothing = an older page or server
        # did not say
        probatio.Optional("known", default=None): probatio.Any(
            None, probatio.All([_entity], probatio.Length(max=MAX_ENTITIES))
        ),
    }
)


def _checked(value: Any) -> Setup | None:
    try:
        setup: Setup = _SCHEMA(value)
    except probatio.Invalid:
        return None
    for ids in (
        [part["id"] for part in setup["parts"]],
        [room["id"] for room in setup["rooms"]],
        setup["known"] or [],
    ):
        if len(ids) != len(set(ids)):
            return None
    return setup


def _entities_of(setup: Setup) -> set[str]:
    return {part["id"] for part in setup["parts"]} | {
        one
        for room in setup["rooms"]
        for one in (*room["shows"], room["temperatureId"])
        if one is not None
    } | set(setup["known"] or [])


def as_before(setup: Setup) -> Setup:
    """Return it for a server that knows nothing of protocol 4."""
    return {
        "parts": [part for part in setup["parts"] if part["kind"] in _KINDS],
        "rooms": setup["rooms"],
    }


class HouseSetup:
    """The one that is kept, for one entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Nothing is read yet: that is `load`."""
        self._hass = hass
        self._store: Store[Setup] = Store(
            hass, _VERSION, f"{DOMAIN}.{entry_id}", private=True, atomic_writes=True
        )
        self._setup: Setup | None = None
        self._saves: deque[float] = deque(maxlen=MAX_SAVES_A_MINUTE)

    async def load(self) -> None:
        """Read what was kept. Something unreadable is the same as nothing."""
        kept = await self._store.async_load()
        self._setup = None if kept is None else _checked(kept)

    async def remove(self) -> None:
        """Leave nothing behind."""
        self._setup = None
        await self._store.async_remove()

    def shown(self, entities: Collection[str], rooms: Collection[str]) -> Setup | None:
        """Return what of it is about things that are (still) chosen."""
        if self._setup is None:
            return None
        return {
            "parts": [part for part in self._setup["parts"] if part["id"] in entities],
            "rooms": [
                {
                    **room,
                    "temperatureId": room["temperatureId"]
                    if room["temperatureId"] in entities
                    else None,
                    "shows": [one for one in room["shows"] if one in entities],
                }
                for room in self._setup["rooms"]
                if room["id"] in rooms
            ],
            "known": None
            if self._setup["known"] is None
            else [one for one in self._setup["known"] if one in entities],
        }

    async def keep(
        self, value: Any, entities: Collection[str], rooms: Collection[str]
    ) -> str | None:
        """Keep this, or forget it when it is None. Return why not."""
        now = self._hass.loop.time()
        if len(self._saves) == MAX_SAVES_A_MINUTE and now - self._saves[0] < 60:
            return "FAILED"
        self._saves.append(now)
        if value is None:
            await self.remove()
            return None
        setup = _checked(value)
        if setup is None:
            return "WRONG"
        if not _entities_of(setup) <= set(entities) or not {
            room["id"] for room in setup["rooms"]
        } <= set(rooms):
            return "NOT_CHOSEN"
        await self._store.async_save(setup)
        self._setup = setup
        return None
