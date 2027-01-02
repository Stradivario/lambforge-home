"""Arrange with AI: what is asked, once, and what of the answer is believed.

The one exception to "what is not chosen never leaves": the person is told in the
form what would be sent, and only their press of its button sends it. That is the
NAMES of the things that could be on the page, their devices, kinds, units and
rooms. No state, no value, no id of Home Assistant; and nothing that says who is
at home or how to get in.

What comes back was made by a model which read names that anybody may have
written. It is checked here again, whatever the server did, and it is only a
proposal: nothing of it is kept before the person submits the list.
"""

from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
import json
import re
from typing import Any, Final

from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    EntityCategory,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

from .const import (
    MAX_AREAS,
    MAX_ASKED,
    MAX_ASKED_BYTES,
    MAX_ASKED_DEVICE,
    MAX_ASKED_NAME,
    MAX_FLOORS,
    MAX_NAME,
)
from .propose import (
    CONTACTS,
    ENERGY,
    LITRES,
    PERSONAL,
    WATTS,
    Home,
    Proposal,
    look_around,
    propose,
)
from .shown import area_of, may_be_shown
from .words import is_of_day, shape_of, words_of

DOMAINS: Final = (
    "binary_sensor",
    "climate",
    "fan",
    "light",
    "sensor",
    "switch",
    "valve",
    "water_heater",
)
# A thing that runs, or a door. Never motion, presence and the like.
_BINARY: Final = (None, *CONTACTS, "running", "power", "plug")
_FLOWS: Final = ("L/min", "L/h", "L/s", "m³/h", "gal/min", "gal/h", "gal/d")
_DEGREES: Final = ("°C", "°F")
_TIMES: Final = ("s", "min", "h")
_NOT_A_LEVEL: Final = ("moisture", "power_factor")
# What Home Assistant does not mark, and its name gives away.
_PRIVATE: Final = re.compile(
    # the beginning of a word is enough; the longer ones also inside another word
    r"alarm|burglar|siren|camera|camara|cámara|caméra|kamera|telecamera|doorbell"
    r"|cctv|überwach|surveill|videovigil|(?<![bcf])lock(?!down)|motion|presence"
    r"|présence|presencia|presenza|präsenz|occupan|bewegung|mouvement|movimiento"
    r"|movimento|anwesen|schloss|serrure|cerradura|serratura|fechadura|türklingel"
    r"|allarme|аларм|сирена|камера|ключалк|домофон|звънец|видеонабл|движени"
    r"|присъстви"
    r"|\b(?:someone|anyone|nobody|at home|vacation|away|urlaub|zam(?:e|ky)k"
    r"|zámek|брава|вкъщи|отпуск)",
    re.IGNORECASE,
)
# Of a thing it says who is here; a guest room is only a room.
_OF_PEOPLE: Final = re.compile(r"\b(?:guest|гост)", re.IGNORECASE)
# What opens the way in; a lamp or a thermometer of a garage is none of it.
_WAY_IN: Final = re.compile(r"garage|\bgates?\b|гараж|\bпорта", re.IGNORECASE)
_OPENERS: Final = ("binary_sensor", "switch", "valve")
# What the Energy settings can say that the server has a word for.
_ROLES: Final = ("SOLAR", "GRID", "BATTERY", "BATTERY_LEVEL", "WATER")
# Measured, and never what the page is for: a cell, a limit, a forecast, its wear.
_NOISE: Final = re.compile(
    r"\b(?:cells?|max|maximum|minimum|limit|rated|forecast|predicted|peak|soh|health"
    r"|zellen?|prognose"
    r"|клетк\w*|лимит\w*|прогноз\w*|максимал\w*|минимал\w*)\b",
    re.IGNORECASE,
)
# No device says more than this, however many things it has.
_OF_A_DEVICE: Final = 40

# What the page draws by itself, and can be told (`PART_KINDS` of the server).
PARTS: Final = (
    "SOLAR",
    "BATTERY",
    "BATTERY_LEVEL",
    "GRID",
    "LOAD",
    "WATER",
    "WELL",
    "PUMP",
    "HEAT",
    "GROW_LAMP",
    "GROW_FAN",
    "GROW_PUMP",
    "WASHER",
    "PRINTER",
    "LAMP",
)
# In the order they are of use, so that a long list loses its end.
_KINDS: Final = (
    *PARTS[:8],
    "TEMPERATURE",
    *PARTS[8:14],
    "LIGHT",
    "LAMP",
    "HUMIDITY",
    "CONTACT",
)
# One answer each for the whole home, not one for every thing.
_WHOLE: Final = ("SOLAR", "BATTERY", "BATTERY_LEVEL", "GRID", "LOAD")
_AIR: Final = ("TEMPERATURE", "HUMIDITY")
_TWO_WAYS: Final = ("BATTERY", "GRID")
_NOT_PLAIN: Final = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff"
    r"\ue000-\uf8ff<>\[\]`|\\*_@]|://|\bwww\.|\w\.[a-z]{2,}\b",
    re.IGNORECASE,
)


def is_plain(name: str) -> bool:
    """One line of text that leads nowhere."""
    return bool(name.strip()) and len(name) <= MAX_NAME and not _NOT_PLAIN.search(name)


# --- what is asked ---


@dataclass(frozen=True, slots=True)
class Asked:
    """One question, and what its numbers mean: that stays here."""

    question: dict[str, Any]
    things: dict[int, str]
    rooms: dict[int, str]


def _device_of(hass: HomeAssistant, entity_id: str) -> dr.DeviceEntry | None:
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None or entry.device_id is None:
        return None
    return dr.async_get(hass).async_get(entry.device_id)


class _Look:
    """Which things could matter, the surest first."""

    def __init__(self, hass: HomeAssistant, home: Home) -> None:
        self._hass = hass
        self._home = home
        self._entities = er.async_get(hass)
        # with a tracker, it is a phone, a car or the collar of a cat
        self._followed = {
            entry.device_id
            for entry in self._entities.entities.values()
            if entry.domain == "device_tracker" and entry.device_id
        }
        self._units: dict[str | None, set[str | None]] = {}
        self._states = [one for one in hass.states.async_all(DOMAINS) if self._may(one)]
        for state in self._states:
            if device := self._device(state):
                self._units.setdefault(device, set()).add(
                    "switch"
                    if state.domain == "switch"
                    else state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
                )
        self._of_rooms = {
            one
            for area in home.areas
            for one in (area.temperature_entity_id, area.humidity_entity_id)
        }

    def _device(self, state: State) -> str | None:
        entry = self._entities.async_get(state.entity_id)
        return entry.device_id if entry else None

    def _may(self, state: State) -> bool:
        """Nothing that is private, hidden, a setting, or has no value."""
        said = state.entity_id in self._home.said
        if not may_be_shown(self._hass, state.entity_id) or (
            not said and state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        ):
            return False
        if (
            state.domain == "binary_sensor"
            and state.attributes.get(ATTR_DEVICE_CLASS) not in _BINARY
        ):
            return False
        device = _device_of(self._hass, state.entity_id)
        named = device.name_by_user or device.name if device else None
        names = f"{state.name} {named or ''}"
        if _PRIVATE.search(names) or _OF_PEOPLE.search(names) or (
            state.domain in _OPENERS and _WAY_IN.search(names)
        ):
            return False
        entry = self._entities.async_get(state.entity_id)
        if entry is None:
            return True
        return not (
            entry.hidden_by
            or entry.platform in PERSONAL
            or entry.device_id in self._followed
            or (entry.entity_category is EntityCategory.CONFIG and not said)
        )

    def _rank(self, state: State) -> int | None:
        """The lower the more likely it is of use; None = it says nothing."""
        entry = self._entities.async_get(state.entity_id)
        if state.entity_id in self._home.said or state.entity_id in self._of_rooms:
            return 0
        if state.domain == "sensor" and _NOISE.search(state.name):
            return None
        rank = self._rank_of(state)
        if rank is None or not entry or not entry.entity_category:
            return rank
        # said on the side: sometimes the only level of a tank, or the only
        # word whether a pump runs
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        kind = state.attributes.get(ATTR_DEVICE_CLASS)
        useful = (
            unit in ("%", *LITRES, *_FLOWS) and kind not in ("battery", "humidity")
        ) or (state.domain == "binary_sensor" and kind == "running")
        return 5 if useful else None

    def _rank_of(self, state: State) -> int | None:
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        kind = state.attributes.get(ATTR_DEVICE_CLASS)
        beside = self._units.get(self._device(state), set())
        has_watts = not beside.isdisjoint(WATTS)
        if state.domain == "binary_sensor":
            if kind in CONTACTS:
                return 3
            # without a device it is somebody's own, and can be about anything
            return 2 if beside else None
        if state.domain == "light":
            return 3
        if state.domain != "sensor":
            return 1
        if unit in WATTS:
            part = shape_of(words_of(state.name)).part
            return 4 if part or "switch" in beside else 1
        if unit == "%":
            if kind in _NOT_A_LEVEL:
                return None
            if kind == "battery":
                # of the house, not of a remote
                return 2 if has_watts or not beside else None
            return 3 if kind == "humidity" else 1
        if unit in LITRES or unit in _FLOWS:
            return 2
        if unit in _DEGREES:
            # how warm a machine is itself
            return None if has_watts else 3
        if unit in ENERGY:
            return 4 if is_of_day(words_of(state.name)) else None
        if unit in _TIMES:
            return 4 if kind == "duration" and len(beside) > 1 else None
        # a word: "washing", "printing"
        return 4 if unit is None and kind in (None, "enum") and len(beside) > 1 else None

    def best(self) -> list[State]:
        """The ones to ask about: of every device its best, then the next."""
        ranked: list[tuple[int, int, str, State]] = []
        seen: Counter[tuple[str, int]] = Counter()
        for state in self._states:
            rank = self._rank(state)
            if rank is None:
                continue
            device = self._device(state) or state.entity_id
            seen[device, rank] += 1
            at = seen[device, rank]
            if at <= _OF_A_DEVICE:
                ranked.append((rank + at // 8, rank, state.entity_id, state))
        ranked.sort(key=lambda one: one[:3])
        kept = [state for *_, state in ranked[:MAX_ASKED]]
        # the things of a device together: its name is said once
        return sorted(kept, key=lambda one: (self._device(one) or "", one.entity_id))


def question_of(hass: HomeAssistant, home: Home) -> Asked | None:
    """Everything that would leave, as it would leave; None = there is nothing."""
    states = _Look(hass, home).best()
    areas = [
        area
        for area in ar.async_get(hass).async_list_areas()
        if not _PRIVATE.search(area.name)
    ][:MAX_AREAS]
    floors = [
        floor
        for floor in fr.async_get(hass).async_list_floors()
        if not _PRIVATE.search(floor.name)
    ][:MAX_FLOORS]
    numbers = {area.id: number for number, area in enumerate(areas, 1)}
    places = {floor.floor_id: at for at, floor in enumerate(floors)}
    things: list[dict[str, Any]] = []
    for number, state in enumerate(states, 1):
        device = _device_of(hass, state.entity_id)
        named = device.name_by_user or device.name if device else None
        role = home.said.get(state.entity_id)
        things.append(
            {
                "id": number,
                "name": state.name[:MAX_ASKED_NAME],
                "device": named[:MAX_ASKED_DEVICE] if named else None,
                "domain": state.domain,
                "deviceClass": state.attributes.get(ATTR_DEVICE_CLASS),
                "unit": state.attributes.get(ATTR_UNIT_OF_MEASUREMENT),
                "room": numbers.get(area_of(hass, state.entity_id) or ""),
                "role": role if role in _ROLES else None,
            }
        )
    question = {
        "lang": hass.config.language,
        "floors": [
            {"name": floor.name[:MAX_ASKED_NAME], "level": floor.level}
            for floor in floors
        ],
        "rooms": [
            {
                "id": numbers[area.id],
                "name": area.name[:MAX_ASKED_NAME],
                "floor": places.get(area.floor_id or ""),
            }
            for area in areas
        ],
        "things": things,
    }
    while things and _size(question) > MAX_ASKED_BYTES:
        del things[-10:]
    if not things:
        return None
    return Asked(
        question,
        {number: state.entity_id for number, state in enumerate(states, 1)},
        {number: area_id for area_id, number in numbers.items()},
    )


def _size(question: dict[str, Any]) -> int:
    return len(json.dumps(question, ensure_ascii=False).encode())


# --- what comes back ---


@dataclass(frozen=True, slots=True)
class Answer:
    """What is proposed for one thing."""

    id: str
    kind: str
    name: str | None = None
    area: str | None = None
    turned: bool = False


def read_answer(asked: Asked, things: Any) -> list[Answer]:
    """Return what may be believed: known things, once, known kinds and rooms."""
    answers: dict[str, Answer] = {}
    for one in things if isinstance(things, list) else ():
        match one:
            case {"id": int(number), "kind": str(kind)} if (
                (entity_id := asked.things.get(number))
                and kind in _KINDS
                and entity_id not in answers
            ):
                name, room = one.get("name"), one.get("room")
                answers[entity_id] = Answer(
                    entity_id,
                    kind,
                    name.strip() if isinstance(name, str) and is_plain(name) else None,
                    asked.rooms.get(room) if isinstance(room, int) else None,
                    one.get("turned") is True and kind in _TWO_WAYS,
                )
    return list(answers.values())


@dataclass(frozen=True, slots=True)
class Arranged:
    """The proposal as the form shows it, and what is kept beside the choice."""

    proposal: Proposal
    # id -> what goes with it when it is chosen
    hints: dict[str, dict[str, Any]] = field(default_factory=dict)


class _Merge:
    """What Home Assistant says for sure, then the model, then our own rules."""

    def __init__(self, hass: HomeAssistant, home: Home, rules: Proposal) -> None:
        self._hass = hass
        self._home = home
        self._rules = rules
        self._of_rooms = {
            one
            for area in home.areas
            for one in (area.temperature_entity_id, area.humidity_entity_id)
        }

    def _area(self, answer: Answer) -> str | None:
        """Where Home Assistant has it; where the model says only without that."""
        return area_of(self._hass, answer.id) or answer.area

    def _unit(self, entity_id: str) -> str | None:
        state = self._hass.states.get(entity_id)
        return state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None

    def _is_settled(self, kind: str, answers: list[Answer]) -> bool:
        """Did the Energy settings say it, so that nobody has to guess."""
        said = [one for one, role in self._home.said.items() if role == kind]
        there = [one for one in said if self._hass.states.get(one)]
        if kind == "BATTERY_LEVEL":
            # they know one; every pack has its own
            return bool(there) and len(answers) < 2
        # with only the energy of the day, the power now is still open
        return any(self._unit(one) in WATTS for one in there)

    def _of_the_whole(self, answers: list[Answer]) -> Iterator[Answer]:
        for kind in _WHOLE:
            own = [
                one
                for one in answers
                if one.kind == kind
                and not (kind == "SOLAR" and self._home.is_no_sun(one.id))
            ]
            if not self._is_settled(kind, own):
                yield from own

    def _of_the_rest(self, answers: list[Answer]) -> Iterator[Answer]:
        found = self._rules.found
        has = {
            (kind, self._rules.rooms[one])
            for one, kind in found.items()
            if one in self._of_rooms
        }
        for answer in answers:
            if answer.kind in _WHOLE:
                continue
            if answer.kind in _AIR:
                # one for a room, as the room was set
                place = (answer.kind, self._area(answer))
                if place[1] is None or place in has:
                    continue
                has.add(place)
            if answer.kind == "LIGHT" and self._is_lit(answer.id):
                continue
            if answer.kind == "HEAT" and self._home.is_set_by(answer.id):
                continue
            yield answer

    def _is_lit(self, entity_id: str) -> bool:
        """Is it in a group that is there already, or one of what is."""
        found = self._rules.found
        return entity_id not in found and (
            any(entity_id in self._home.members(one) for one in found)
            or not self._home.members(entity_id).isdisjoint(found)
        )

    def arranged(self, answers: list[Answer]) -> Arranged:
        """Put the two together."""
        said = self._home.said
        taken = {
            one.id: one
            for one in (*self._of_the_whole(answers), *self._of_the_rest(answers))
            if one.id not in said
        }
        found = {
            one: kind
            for one, kind in self._rules.found.items()
            if one not in taken and not self._is_replaced(one, kind, taken.values())
        }
        rooms = {one: self._rules.rooms[one] for one in found}
        for one in taken.values():
            found[one.id] = "BATTERY" if one.kind == "BATTERY_LEVEL" else one.kind
            rooms[one.id] = self._area(one)
        ordered = dict(sorted(found.items(), key=lambda one: self._place(one[1])))
        return Arranged(
            replace(self._rules, found=ordered, rooms=rooms),
            {one.id: self._hint(one, taken) for one in answers if one.id in found},
        )

    @staticmethod
    def _place(kind: str) -> int:
        """Where it is in the list. A kind of the rules alone goes with its like."""
        return _KINDS.index(kind) if kind in _KINDS else _KINDS.index("GROW_PUMP")

    def _is_replaced(self, one: str, kind: str, taken: Iterable[Answer]) -> bool:
        """What we only guessed from a name, when the model says another."""
        if one in self._home.said or one in self._of_rooms:
            return False
        if kind in _AIR:
            room = self._rules.rooms[one]
            return any(it.kind == kind and self._area(it) == room for it in taken)
        level = self._unit(one) == "%"
        ours = "BATTERY_LEVEL" if kind == "BATTERY" and level else kind
        return ours in _WHOLE and any(it.kind == ours for it in taken)

    def _hint(self, answer: Answer, taken: dict[str, Answer]) -> dict[str, Any]:
        state = self._hass.states.get(answer.id)
        name = state.name if state else None
        believed = answer.id in taken
        return {
            "kind": answer.kind if believed and answer.kind in PARTS else None,
            "name": answer.name if answer.name != name else None,
            "turned": answer.turned and believed,
            "area": None if area_of(self._hass, answer.id) else answer.area,
            # renamed since: then the person's name for it is the better one
            "of": name,
        }


async def ask_about(hass: HomeAssistant) -> Asked | None:
    """Make the question. Nothing is sent here."""
    return question_of(hass, await look_around(hass))


async def arrange(hass: HomeAssistant, asked: Asked, things: Any) -> Arranged | None:
    """Put the answer and the rules together; None = there was nothing in it."""
    answers = read_answer(asked, things)
    if not answers:
        return None
    home = await look_around(hass)
    return _Merge(hass, home, await propose(hass)).arranged(answers)


# --- for the form ---

_SHOWN_NAMES: Final = 12
_NAMED: Final = {
    "named_sun": ("SOLAR",),
    "named_battery": ("BATTERY",),
    "named_grid": ("GRID",),
    "named_load": ("LOAD",),
    "named_water": ("WATER", "WELL", "PUMP"),
    "named_heating": ("HEAT",),
    "named_machines": (
        "GROW_LAMP",
        "GROW_FAN",
        "GROW_PUMP",
        "GROW",
        "WASHER",
        "PRINTER",
        "LAMP",
    ),
}


def names_of(
    hass: HomeAssistant, arranged: Arranged, found: Iterable[str]
) -> dict[str, str]:
    """What the page would call them: the list below has the names they have here."""

    def name(one: str) -> str:
        state = hass.states.get(one)
        return (
            arranged.hints.get(one, {}).get("name")
            or re.sub(r"[\[\]<>`*_\n]", " ", state.name if state else one).strip()
        )

    of: dict[str, list[str]] = {}
    for one in found:
        of.setdefault(arranged.proposal.found[one], []).append(name(one))
    said: dict[str, str] = {}
    for key, kinds in _NAMED.items():
        names = [one for kind in kinds for one in of.get(kind, [])]
        rest = len(names) - _SHOWN_NAMES
        said[key] = (
            ", ".join(names[:_SHOWN_NAMES]) + (f" +{rest}" if rest > 0 else "") or "–"
        )
    return said


# --- what is kept beside the choice, and goes with it ---


def kept_hints(
    hints: dict[str, dict[str, Any]], chosen: Iterable[str]
) -> dict[str, dict[str, Any]]:
    """Only of what is chosen, and only when it says something."""
    return {
        one: hint
        for one in chosen
        if (hint := hints.get(one))
        and any(hint.get(key) for key in ("kind", "name", "area"))
    }
