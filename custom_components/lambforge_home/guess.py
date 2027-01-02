"""What the form about telling is filled in with, for the person to look at.

Like the proposal (propose.py): made here, shown only in the form, and nothing of
it is kept before they submit it.
"""

from collections.abc import Callable, Iterable

from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar

from .propose import Thing, battery_levels, look_around, water
from .shown import area_of
from .words import is_of_a_room, is_of_now, named_kind, words_of

# What says that there is power, besides volts.
POWER_KINDS = ("power", "plug", "connectivity")


def _name(state: State) -> list[str]:
    return words_of(state.name)


def people(hass: HomeAssistant) -> list[str]:
    """Everybody Home Assistant can tell of: with a phone, or another tracker."""
    return [
        state.entity_id
        for state in hass.states.async_all("person")
        if state.attributes.get("device_trackers")
    ]


def weather(hass: HomeAssistant) -> list[str]:
    """One that knows the hours ahead, if there is one."""
    # WeatherEntityFeature.FORECAST_HOURLY
    every = sorted(
        hass.states.async_all("weather"),
        key=lambda one: not one.attributes.get("supported_features", 0) & 2,
    )
    return [one.entity_id for one in every[:1]]


def grid(hass: HomeAssistant) -> list[str]:
    """What measures the grid: its volts, else something that says "power"."""
    named = [
        state
        for state in hass.states.async_all(("sensor", "binary_sensor"))
        if state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        and is_of_now(_name(state))
        and named_kind(_name(state)) == "GRID"
    ]
    volts = [
        state.entity_id
        for state in named
        if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == "V"
    ]
    return volts or [
        state.entity_id
        for state in named
        if state.entity_id.startswith("binary_sensor.")
        and state.attributes.get(ATTR_DEVICE_CLASS) in POWER_KINDS
    ]


def percents(hass: HomeAssistant, chosen: Iterable[str]) -> list[str]:
    """What of the chosen is a part of a hundred."""
    return [
        one
        for one in chosen
        if one.startswith("sensor.")
        and (state := hass.states.get(one))
        and state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == "%"
        and state.attributes.get(ATTR_DEVICE_CLASS) not in ("humidity", "moisture")
    ]


async def _levels(
    hass: HomeAssistant,
    chosen: Iterable[str],
    which: Callable[[list[Thing]], list[Thing]],
) -> list[str]:
    chosen = list(chosen)
    things = (await look_around(hass)).things
    found = {one.id for one in which([things[one] for one in chosen if one in things])}
    return [one for one in percents(hass, chosen) if one in found]


async def battery_of(hass: HomeAssistant, chosen: Iterable[str]) -> list[str]:
    """How full the battery of the house is, of what was chosen."""
    return await _levels(hass, chosen, battery_levels)


async def water_of(hass: HomeAssistant, chosen: Iterable[str]) -> list[str]:
    """How full the tank is, of what was chosen."""
    return await _levels(hass, chosen, water)


async def not_of_the_house(hass: HomeAssistant, openings: list[str]) -> list[str]:
    """Doors that are not of the house: of a washing machine, of a fridge."""
    home = await look_around(hass)
    return [
        one
        for one in openings
        if one.startswith("binary_sensor.")
        and one in home.things
        and not home.is_of_the_house(home.things[one])
    ]


def alarms(hass: HomeAssistant, kinds: Iterable[str]) -> list[str]:
    """Everything here that says "water", "smoke" or "gas"."""
    kinds = set(kinds)
    return sorted(
        state.entity_id
        for state in hass.states.async_all("binary_sensor")
        if state.attributes.get(ATTR_DEVICE_CLASS) in kinds
        and "rain" not in _name(state)
        and not any(word.startswith("дъжд") for word in _name(state))
    )


def of_rooms(hass: HomeAssistant, temperatures: Iterable[str]) -> list[str]:
    """How warm a room is: not a fridge, a boiler or the garden."""
    areas = ar.async_get(hass)
    found = []
    for one in temperatures:
        area = areas.async_get_area(area_of(hass, one) or "")
        state = hass.states.get(one)
        if area and state and is_of_a_room(_name(state), words_of(area.name)):
            found.append(one)
    return found
