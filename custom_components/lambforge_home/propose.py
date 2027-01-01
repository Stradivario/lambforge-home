"""What of this home is worth seeing: a list to start from.

Made here, in Home Assistant, and only shown to the person in the form. Nothing
of it is kept, logged or sent before they submit it (`config_flow.py`).

What is known comes first: the Energy settings, the rooms, what a thing measures.
Names are read only for what the Energy settings leave open.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from itertools import chain
import math
from typing import Any

from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_ENTITY_ID,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)

from .const import DOMAINS
from .shown import area_of, energy_sources, may_be_shown
from .words import (
    Shape,
    is_battery_level,
    is_of_a_room,
    is_of_day,
    is_of_now,
    is_only_a_sign,
    is_pack,
    named_kind,
    says_inside,
    shape_of,
    words_of,
)

WATTS = {"W": 1, "kW": 1_000, "MW": 1_000_000}
ENERGY = ("Wh", "kWh", "MWh")
NOT_A_TANK = ("battery", "humidity", "moisture", "power_factor")
# Where the phones of people are, and what those know of them.
PERSONAL = frozenset({"mobile_app", "icloud", "life360", "owntracks", "google_maps"})
CONTACTS = ("door", "window", "opening")

# A source of the Energy settings: what it is, where its power is, its energy.
SOURCES = {
    "solar": ("SOLAR", "stat_energy_from"),
    "grid": ("GRID", "stat_energy_from"),
    "battery": ("BATTERY", "stat_energy_from"),
    "water": ("WATER", "stat_energy_from"),
    "home": ("LOAD", "stat_energy_to"),
}


@dataclass(frozen=True, slots=True, eq=False)
class Thing:
    """One that could be proposed, and what it says."""

    id: str
    name: str
    unit: str | None = None
    kind: str | None = None
    watts: float | None = None
    # what the person said it is, in the Energy settings
    role: str | None = None
    device: str | None = None
    area: str | None = None
    words: list[str] = field(default_factory=list)
    shape: Shape = field(default_factory=lambda: shape_of([]))

    @property
    def domain(self) -> str:
        """What sort of a thing it is for Home Assistant."""
        return self.id.partition(".")[0]


def thing(
    entity_id: str,
    name: str,
    state: str,
    unit: str | None = None,
    kind: str | None = None,
    **more: Any,
) -> Thing:
    """Read one."""
    words = words_of(name)
    watts = None
    if unit in WATTS:
        try:
            watts = float(state) * WATTS[unit]
        except ValueError:
            watts = None
    return Thing(
        id=entity_id,
        name=name,
        unit=unit,
        kind=kind,
        watts=watts if watts is None or math.isfinite(watts) else None,
        words=words,
        shape=shape_of(words),
        **more,
    )


@dataclass(frozen=True, slots=True)
class Proposal:
    """The most useful first, each with what it is for."""

    # id -> SOLAR, BATTERY, GRID, LOAD, WATER, HEAT, TEMPERATURE, ...
    found: dict[str, str]
    rooms: dict[str, str | None]
    # fits too, but the list would get long
    more: int = 0

    def first(self, most: int) -> Proposal:
        """Only as many as a person can look through."""
        kept = dict(list(self.found.items())[:most])
        return Proposal(kept, self.rooms, len(self.found) - len(kept))

    def count(self, *kinds: str) -> int:
        """How many of these are in it."""
        return sum(kind in kinds for kind in self.found.values())

    def count_rooms(self) -> int:
        """How many rooms have something."""
        return len({self.rooms[one] for one in self.found} - {None})

    def without(self, ids: Iterable[str]) -> Proposal:
        """What is left when these are not wanted."""
        left = set(ids)
        return Proposal(
            {one: kind for one, kind in self.found.items() if one not in left},
            self.rooms,
        )


NOTHING = Proposal({}, {})

# --- the whole home: the same rules the page arranges by ---


def _whole_of(same: list[Thing]) -> list[Thing]:
    """Of one thing ("Inverter 1 PV"): the whole, else its parts."""
    whole = [one for one in same if not one.shape.part and not one.shape.way]
    said = [one for one in whole if one.shape.total]
    return said or whole or [one for one in same if one.shape.part] or same


def _once(things: list[Thing]) -> list[Thing]:
    """Nothing twice: a total is not added to what it is the total of."""
    groups: dict[frozenset[str], list[Thing]] = {}
    for one in things:
        groups.setdefault(one.shape.key, []).append(one)
    kept = [one for same in groups.values() for one in _whole_of(same)]
    held: set[str] = set()
    for one in kept:
        under = [other for other in kept if one.shape.key < other.shape.key]
        together = sum(other.watts or 0 for other in under)
        own = one.watts or 0
        proven = (
            len(under) > 1
            and abs(own) > 20
            and abs(own - together) <= abs(own) * 0.1 + 20
        )
        if one.shape.total or proven:
            held.update(other.id for other in under)
    return [one for one in kept if one.id not in held]


def live(kind: str, things: list[Thing]) -> list[Thing]:
    """What of the power now is the sun, the battery, the grid, the load."""
    power = [one for one in things if one.domain == "sensor" and one.unit in WATTS]
    if said := [one for one in power if one.role == kind]:
        return said
    named = [one for one in power if not one.role and named_kind(one.words) == kind]
    # an inverter and the packs behind it measure the same battery
    single = [one for one in named if not is_pack(one.words)]
    return _once(single if kind == "BATTERY" and single else named)


def of_day(kind: str, things: list[Thing]) -> list[Thing]:
    """The energy of the day, for a home that does not say its power."""
    if kind == "BATTERY":
        return []
    energy = [one for one in things if one.domain == "sensor" and one.unit in ENERGY]
    return [one for one in energy if one.role == kind] or _once(
        [
            one
            for one in energy
            if is_of_day(one.words)
            and one.shape.way >= 0
            and named_kind(one.words) == kind
        ]
    )


def battery_levels(things: list[Thing]) -> list[Thing]:
    """How full: each pack, else what was said, else what is named so."""
    percent = [one for one in things if one.domain == "sensor" and one.unit == "%"]
    named = [one for one in percent if is_battery_level(one.words)]
    packs = [one for one in named if is_pack(one.words)]
    if len(packs) > 1:
        return packs
    return [one for one in percent if one.role == "BATTERY_LEVEL"] or _once(named)


def water(things: list[Thing]) -> list[Thing]:
    """What is in the tank, else what went through the meter; and the flow."""
    sensors = [one for one in things if one.domain == "sensor"]

    def of(*kinds: str) -> list[Thing]:
        return [one for one in sensors if one.kind in kinds]

    tanks = of("volume_storage") or [
        one
        for one in sensors
        if one.unit == "%"
        and one.kind not in NOT_A_TANK
        and named_kind(one.words) == "WATER"
    ]
    meters = [
        one
        for one in sensors
        if one.role == "WATER" and one.kind != "volume_flow_rate"
    ]
    return [*(tanks or meters or of("water")), *of("volume_flow_rate")]


# --- this home ---


class _Home:
    """Everything in it that may be proposed."""

    def __init__(self, hass: HomeAssistant, sources: list[dict[str, Any]]) -> None:
        self._hass = hass
        self._entities = er.async_get(hass)
        self._devices = dr.async_get(hass)
        self.areas = list(ar.async_get(hass).async_list_areas())
        # what the person named themselves: entity -> what it is
        self.said = dict(self._read_settings(sources))
        self._named = set(self.said)
        for area in self.areas:
            self._named |= {area.temperature_entity_id, area.humidity_entity_id}
        self.things = {
            state.entity_id: self._read(state)
            for state in hass.states.async_all(DOMAINS)
            if self._may_be_proposed(state)
        }
        self._plant = self._find_plant()
        self._beside: dict[str | None, list[Thing]] = {}
        for one in self.things.values():
            self._beside.setdefault(one.device, []).append(one)

    def _read_settings(self, sources: list[dict[str, Any]]) -> Iterator[tuple[str, str]]:
        for source in sources:
            if source.get("type") not in SOURCES:
                continue
            kind, energy = SOURCES[source["type"]]
            power = [source.get("stat_rate")]
            if not self._hass.states.get(power[0] or ""):
                # one that Home Assistant makes of two; then the two
                made_of = source.get("power_config") or {}
                power = [made_of.get(f"stat_rate_{way}") for way in ("from", "to")]
            yield from ((one, kind) for one in (*power, source.get(energy)) if one)
            if level := source.get("stat_soc"):
                yield level, "BATTERY_LEVEL"

    def _may_be_proposed(self, state: State) -> bool:
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return False
        if not may_be_shown(self._hass, state.entity_id):
            return False
        entry = self._entities.async_get(state.entity_id)
        if entry is None:
            return True
        if entry.hidden_by or entry.platform in PERSONAL:
            return False
        # what the person named themselves is not a detail of a device
        return entry.entity_category is None or state.entity_id in self._named

    def _read(self, state: State) -> Thing:
        entry = self._entities.async_get(state.entity_id)
        return thing(
            state.entity_id,
            state.name,
            state.state,
            state.attributes.get(ATTR_UNIT_OF_MEASUREMENT),
            state.attributes.get(ATTR_DEVICE_CLASS),
            role=self.said.get(state.entity_id),
            device=entry.device_id if entry else None,
            area=area_of(self._hass, state.entity_id),
        )

    def _find_plant(self) -> set[str]:
        """The devices of the Energy settings, and the ones that belong to them."""
        first = {
            device.id: device
            for one in self.things.values()
            if one.role
            and one.device
            and (device := self._devices.async_get(one.device))
        }
        makers = {
            (entry, device.manufacturer)
            for device in first.values()
            if device.manufacturer
            for entry in device.config_entries
        }
        above = {device.via_device_id for device in first.values()}
        return set(first) | {
            device.id
            for device in self._devices.devices.values()
            if device.via_device_id in first
            or device.id in above
            or any(
                (entry, device.manufacturer) in makers
                for entry in device.config_entries
            )
        }

    def whole(self) -> Iterator[tuple[str, Thing]]:
        """What the Energy settings name, and the same things live."""
        every = list(self.things.values())
        near = [one for one in every if one.role or one.device in self._plant]
        levels = battery_levels(near) or battery_levels(every)
        has_battery = bool(levels)
        for kind in ("SOLAR", "BATTERY", "GRID", "LOAD"):
            found = live(kind, near) or live(kind, every)
            found += self._unnamed(kind, found)
            has_battery |= kind == "BATTERY" and bool(found)
            yield from ((kind, one) for one in found or of_day(kind, every))
        yield from (("BATTERY", one) for one in levels)
        yield from (("WATER", one) for one in water(every))
        # and every source that was named, also when something better is known
        for one in every:
            # only the counter of a battery is of no use beside its level
            spare = one.role == "BATTERY" and one.unit in ENERGY and has_battery
            if one.role and not spare:
                yield one.role.removesuffix("_LEVEL"), one

    def _unnamed(self, kind: str, found: list[Thing]) -> list[Thing]:
        """The one power of a device the person said is the sun ("Power")."""
        named = {one.device for one in self.things.values() if one.role == kind}
        more: list[Thing] = []
        for device in named - {None, *(one.device for one in found)}:
            own = [
                one
                for one in self._beside[device]
                if one.domain == "sensor"
                and one.unit in WATTS
                and is_of_now(one.words)
                and named_kind(one.words) in (None, kind)
            ]
            more += own if len(own) == 1 else []
        return more

    def in_room(self, area: ar.AreaEntry) -> list[Thing]:
        """Everything that is in this room."""
        return [one for one in self.things.values() if one.area == area.id]

    def air(self, area: ar.AreaEntry) -> tuple[Thing | None, Thing | None]:
        """One temperature and one humidity: as the room was set, else the best."""
        own = self.in_room(area)
        room = words_of(area.name)

        def rank(one: Thing) -> int | None:
            """The lower the better; None = not of the room."""
            if one.device in self._plant or not is_of_a_room(one.words, room):
                return None
            beside = self._beside[one.device] if one.device else []
            if any(other.domain in ("climate", "water_heater") for other in beside):
                return 2 if says_inside(one.words) else None
            if any(other.unit in WATTS for other in beside):
                # a plug or a machine, which says how warm itself is
                return None
            kinds = {other.kind for other in beside}
            return 0 if {"temperature", "humidity"} <= kinds else 1

        def best(kind: str, near: str | None) -> Thing | None:
            ranked = [
                (at, one.device != near, one.id, one)
                for one in own
                if one.domain == "sensor"
                and one.kind == kind
                and (at := rank(one)) is not None
            ]
            return min(ranked, key=lambda found: found[:3])[3] if ranked else None

        warm = self.things.get(area.temperature_entity_id or "") or best(
            "temperature", None
        )
        damp = self.things.get(area.humidity_entity_id or "") or best(
            "humidity", warm.device if warm else None
        )
        return warm, damp

    def is_of_the_house(self, one: Thing) -> bool:
        """A door or a window of a room, not the one of a machine."""
        return (
            one.domain == "binary_sensor"
            and is_of_a_room(one.words, [])
            and not any(
                other.unit in WATTS or other.domain == "climate"
                for other in (self._beside[one.device] if one.device else [])
            )
        )

    def members(self, entity_id: str) -> frozenset[str]:
        """What a group is made of, and the groups in it."""
        found: set[str] = set()
        open_ = [entity_id]
        while open_:
            state = self._hass.states.get(open_.pop())
            inner = state.attributes.get(ATTR_ENTITY_ID) if state else None
            if isinstance(inner, (list, tuple, set)):
                new = {one for one in inner if isinstance(one, str)} - found
                found |= new
                open_ += new
        return frozenset(found - {entity_id})

    def lights(self, area: ar.AreaEntry) -> list[Thing]:
        """The lights of a room, a group instead of what is in it."""
        own = [
            one
            for one in self.in_room(area)
            if one.domain == "light" and not is_only_a_sign(one.words)
        ]
        members = {one.id: self.members(one.id) for one in own}
        taken: list[Thing] = []
        covered: set[str] = set()
        for one in sorted(own, key=lambda one: -len(members[one.id])):
            inner = members[one.id]
            if one.id in covered or (inner and inner <= covered):
                continue
            # one for the whole floor is not the light of this room
            if any(area_of(self._hass, other) != area.id for other in inner):
                continue
            taken.append(one)
            covered |= inner
        return taken


def _in_turn(rooms: Iterable[list[Thing]]) -> Iterator[Thing]:
    """The first of every room, then the second: no room takes it all."""
    lists = [list(one) for one in rooms]
    for at in range(max(map(len, lists), default=0)):
        yield from (one[at] for one in lists if at < len(one))


async def propose(hass: HomeAssistant) -> Proposal:
    """Look around, and say what is worth seeing."""
    home = _Home(hass, await energy_sources(hass))
    air = [home.air(area) for area in home.areas]
    every = home.things.values()

    found: dict[str, str] = {}
    useful_first: Iterable[tuple[str, Thing]] = chain(
        home.whole(),
        (("TEMPERATURE", warm) for warm, _ in air if warm),
        (
            ("HEAT", one)
            for one in every
            if one.domain in ("climate", "water_heater")
        ),
        (("LIGHT", one) for one in _in_turn(home.lights(area) for area in home.areas)),
        (("HUMIDITY", damp) for _, damp in air if damp),
        (
            ("CONTACT", one)
            for one in every
            if one.area and one.kind in CONTACTS and home.is_of_the_house(one)
        ),
    )
    for kind, one in useful_first:
        found.setdefault(one.id, kind)
    return Proposal(found, {one: home.things[one].area for one in found})


def news(hass: HomeAssistant, proposal: Proposal, chosen: Iterable[str]) -> Proposal:
    """What of it is worth adding to a choice that is there already.

    Not a second temperature of a room that has one, nor a group of lights that
    were chosen one by one.
    """
    ids = set(chosen)
    has: set[tuple[str | None, str | None]] = set()
    for one in ids:
        if (state := hass.states.get(one)) and one.startswith("sensor."):
            has.add((area_of(hass, one), state.attributes.get(ATTR_DEVICE_CLASS)))

    def is_there(one: str, kind: str) -> bool:
        if one in ids:
            return True
        if kind in ("TEMPERATURE", "HUMIDITY"):
            return (proposal.rooms[one], kind.lower()) in has
        state = hass.states.get(one)
        inner = state.attributes.get(ATTR_ENTITY_ID) if state else None
        return (
            kind == "LIGHT"
            and isinstance(inner, (list, tuple, set))
            and not ids.isdisjoint(inner)
        )

    return proposal.without(
        one for one, kind in proposal.found.items() if is_there(one, kind)
    )
