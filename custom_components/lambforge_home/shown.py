"""What may be seen: the one place where something of the home gets out.

Everything that is ever sent is made here, from the entities that the person
chose. What is not chosen is not looked at, so neither its state nor its name
can leave.
"""

from collections.abc import Iterable
import logging
from typing import Any

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant, State, split_entity_id, valid_entity_id
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)
from homeassistant.helpers.importlib import async_import_module

from .const import DOMAINS, LEFT_OUT, MAX_AREAS, MAX_ENTITIES, MAX_FLOORS, MAX_TEXT

_LOGGER = logging.getLogger(__name__)

# The Energy settings: kind of source, its field -> what it is for the home.
# The power first: a second one of the same kind does not replace it.
_ROLES = {
    "solar": {"stat_rate": "SOLAR", "stat_energy_from": "SOLAR"},
    "grid": {"stat_rate": "GRID", "stat_energy_from": "GRID"},
    "battery": {"stat_rate": "BATTERY", "stat_soc": "BATTERY_LEVEL"},
    "water": {"stat_rate": "WATER", "stat_energy_from": "WATER"},
}


def _cut(value: Any) -> str | None:
    """Return a text the server takes, or nothing."""
    return None if value is None else str(value)[:MAX_TEXT]


def may_be_shown(hass: HomeAssistant, entity_id: str) -> bool:
    """Is it of a kind that may be chosen at all."""
    if not valid_entity_id(entity_id):
        return False
    domain = split_entity_id(entity_id)[0]
    if domain not in DOMAINS:
        return False
    # by either of the two: what it says now, and what it was set to be
    entry = er.async_get(hass).async_get(entity_id)
    state = hass.states.get(entity_id)
    kinds = {
        state.attributes.get(ATTR_DEVICE_CLASS) if state else None,
        entry.device_class if entry else None,
        entry.original_device_class if entry else None,
    }
    return not any((domain, kind) in LEFT_OUT for kind in kinds)


def looks_same(old: State | None, new: State | None) -> bool:
    """Would the page show the same for both."""
    if old is None or new is None:
        return old is new
    return (
        old.state == new.state
        and old.name == new.name
        and all(
            old.attributes.get(key) == new.attributes.get(key)
            for key in (ATTR_UNIT_OF_MEASUREMENT, ATTR_DEVICE_CLASS)
        )
    )


def area_of(hass: HomeAssistant, entity_id: str) -> str | None:
    """Its own area, else the one of its device."""
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id or entry.device_id is None:
        return entry.area_id
    device = dr.async_get(hass).async_get(entry.device_id)
    return device.area_id if device else None


async def energy_sources(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Read the Energy settings of Home Assistant; empty when there are none."""
    if "energy" not in hass.config.components:
        return []
    try:
        energy = await async_import_module(hass, "homeassistant.components.energy.data")
        manager = await energy.async_get_manager(hass)
        return list((manager.data or {}).get("energy_sources", []))
    except (ImportError, AttributeError) as error:
        _LOGGER.debug("No Energy settings: %s", type(error).__name__)
        return []


class Shown:
    """The chosen entities, and what of them is sent."""

    def __init__(self, hass: HomeAssistant, chosen: Iterable[str]) -> None:
        """Keep the choice; it changes only with a reload of the entry."""
        self._hass = hass
        self.ids: tuple[str, ...] = tuple(dict.fromkeys(chosen))[:MAX_ENTITIES]
        self._roles: dict[str, str] = {}

    async def learn(self) -> None:
        """Read what the person said in the Energy settings of Home Assistant.

        Only for what was chosen. Without it the home is shown all the same.
        """
        self._roles = {
            entity_id: role
            for source in await energy_sources(self._hass)
            for field, role in _ROLES.get(source["type"], {}).items()
            if (entity_id := source.get(field)) in self.ids
        }

    def snapshot(self) -> dict[str, list[dict[str, Any]]]:
        """Everything chosen, with the rooms and floors it is in."""
        entities, _ = self.changes(self.ids)
        used = {entity["areaId"] for entity in entities}
        areas = [
            area for area in ar.async_get(self._hass).async_list_areas()
            if area.id in used
        ][:MAX_AREAS]
        floors = {area.floor_id for area in areas}
        return {
            "floors": [
                {
                    "id": floor.floor_id,
                    "name": _cut(floor.name),
                    "level": floor.level,
                }
                for floor in fr.async_get(self._hass).async_list_floors()
                if floor.floor_id in floors
            ][:MAX_FLOORS],
            "areas": [
                {
                    "id": area.id,
                    "name": _cut(area.name),
                    "floorId": area.floor_id,
                    # the name of an entity is a name, too: only a chosen one
                    "temperatureId": area.temperature_entity_id
                    if area.temperature_entity_id in self.ids
                    else None,
                }
                for area in areas
            ],
            "entities": entities,
        }

    def may_be_named(self) -> tuple[set[str], set[str]]:
        """Return the chosen things, and the rooms they are in ("" = none).

        Also of what is not there for a moment: it is still chosen.
        """
        entities = {one for one in self.ids if may_be_shown(self._hass, one)}
        return entities, {area_of(self._hass, one) or "" for one in entities}

    def changes(self, ids: Iterable[str]) -> tuple[list[dict[str, Any]], list[str]]:
        """Return these as they are now, and which of them are not there."""
        entities: list[dict[str, Any]] = []
        gone: list[str] = []
        for entity_id in ids:
            if entity_id not in self.ids:
                continue
            state = self._hass.states.get(entity_id)
            # asked every time: what kind it is may be known only later
            if state is None or not may_be_shown(self._hass, entity_id):
                gone.append(entity_id)
            else:
                entities.append(self._entity(state))
        return entities, gone

    def _entity(self, state: State) -> dict[str, Any]:
        return {
            "id": state.entity_id,
            "name": _cut(state.name),
            "areaId": area_of(self._hass, state.entity_id),
            "state": _cut(state.state),
            "unit": _cut(state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)),
            "deviceClass": _cut(state.attributes.get(ATTR_DEVICE_CLASS)),
            "role": self._roles.get(state.entity_id),
            "changedAt": state.last_changed.isoformat(),
        }
