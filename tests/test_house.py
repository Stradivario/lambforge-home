"""How the page looks is kept here, and can not be used for anything else."""

from copy import deepcopy
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lambforge_home.const import CONF_ENTITIES, DOMAIN
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import area_registry as ar

from .conftest import FakeServer

SETUP = {
    "parts": [
        {
            "kind": "HEAT",
            "id": "sensor.kitchen_temperature",
            "turned": False,
            "full": None,
        }
    ],
    "rooms": [
        {
            "id": "kitchen",
            "name": "Голямата кухня",
            "level": 1,
            "hidden": False,
            "temperatureId": "sensor.kitchen_temperature",
            "shows": ["light.hall"],
        },
        {
            "id": "hall",
            "name": None,
            "level": None,
            "hidden": True,
            "temperatureId": None,
            "shows": [],
        },
    ],
    "known": ["sensor.kitchen_temperature", "light.hall"],
}


def _with(path: str, value: Any) -> dict[str, Any]:
    """Return the setup with one thing of it changed."""
    changed = deepcopy(SETUP)
    *way, last = path.split(".")
    at: Any = changed
    for step in way:
        at = at[int(step) if step.isdigit() else step]
    at[last] = value
    return changed


async def _connect(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests", server.connections or 1)
    await server.until("homeBeat", server.connections)


class _Talk:
    """Asks, and returns the answer to what was asked."""

    def __init__(self, server: FakeServer) -> None:
        self._server = server

    async def save(self, setup: Any) -> str | None:
        nth = self._server.count("homeKept") + 1
        await self._server.ask("SETUP", f"s{nth}", setup=setup)
        answer = await self._server.until("homeKept", nth)
        assert answer["id"] == f"s{nth}"
        return answer["problem"]

    async def look(self) -> dict[str, Any]:
        nth = self._server.count("homeAnswer") + 1
        await self._server.ask("SNAPSHOT", f"q{nth}", setup=None)
        return await self._server.until("homeAnswer", nth)


@pytest.fixture
def talk(server: FakeServer) -> _Talk:
    """Talk to the connected home."""
    return _Talk(server)


async def test_kept_and_told_again(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    talk: _Talk,
    hass_storage: dict[str, Any],
) -> None:
    """It survives a restart, and goes away when it is taken back."""
    await _connect(hass, server, entry)
    assert (await talk.look())["setup"] is None
    assert await talk.save(SETUP) is None
    assert (await talk.look())["setup"] == SETUP
    (key,) = [key for key in hass_storage if key.startswith(DOMAIN)]
    assert hass_storage[key]["data"] == SETUP

    # all that a restart leaves is the file
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests", 2)
    assert (await talk.look())["setup"] == SETUP

    assert await talk.save(None) is None
    assert (await talk.look())["setup"] is None
    assert key not in hass_storage


async def test_removed_with_the_integration(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    talk: _Talk,
    hass_storage: dict[str, Any],
) -> None:
    """Nothing is left behind."""
    await _connect(hass, server, entry)
    await talk.save(SETUP)
    await hass.config_entries.async_remove(entry.entry_id)
    assert not [key for key in hass_storage if key.startswith(DOMAIN)]


@pytest.mark.parametrize(
    "path",
    [
        "parts.0.id",
        "rooms.0.temperatureId",
        "rooms.0.shows.0",
        "rooms.0.id",
        "known.0",
    ],
)
async def test_only_what_was_chosen(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    talk: _Talk,
    path: str,
) -> None:
    """Not even one that is there: it is told the same as one that is not."""
    await _connect(hass, server, entry)
    there, nowhere = (
        ("secret_room", "no_room")
        if path == "rooms.0.id"
        else ("sensor.covert", "sensor.nothing")
    )
    changed = deepcopy(SETUP)
    for value in (there, nowhere):
        if path == "rooms.0.shows.0":
            changed["rooms"][0]["shows"] = [value]
        elif path == "known.0":
            changed["known"] = [value]
        else:
            changed = _with(path, value)
        assert await talk.save(changed) == "NOT_CHOSEN"
    assert (await talk.look())["setup"] is None
    everything = "\n".join(server.received)
    for secret in ("covert", "Covert", "4242", "ecret"):
        assert secret not in everything


async def test_not_chosen_any_more(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    talk: _Talk,
) -> None:
    """What the person takes back leaves the setup, too."""
    await _connect(hass, server, entry)
    await talk.save(SETUP)
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(
        entry, options={CONF_ENTITIES: ["light.hall"]}
    )
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests", 2)
    setup = (await talk.look())["setup"]
    assert setup == {
        "parts": [],
        "rooms": [SETUP["rooms"][1]],
        "known": ["light.hall"],
    }


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("service", "light.turn_off"),
        ("parts.0.service", "light.turn_off"),
        ("parts.0.kind", "CALL_SERVICE"),
        ("parts.0.id", "light.turn on"),
        ("parts.0.turned", "yes"),
        ("parts.0.full", 0),
        ("parts.0.full", True),
        ("parts", [SETUP["parts"][0]] * 2),
        ("parts", [{**SETUP["parts"][0], "id": f"sensor.s{n}"} for n in range(61)]),
        ("parts", "light.hall"),
        ("rooms.0.id", "../kitchen"),
        ("rooms.0.name", "x" * 61),
        ("rooms.0.level", 40),
        ("rooms.0.level", 1.5),
        ("rooms.0.shows", ["light.hall"] * 3),
        ("rooms.0.hidden", None),
        ("rooms", [SETUP["rooms"][0]] * 2),
        ("rooms", None),
        ("known", ["light.hall"] * 2),
        ("known", ["light.turn on"]),
        ("known", "light.hall"),
        ("known", [f"sensor.s{n}" for n in range(301)]),
    ],
)
async def test_closed(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    talk: _Talk,
    path: str,
    value: Any,
) -> None:
    """Anything that is not exactly a setup is refused as a whole."""
    called: list[ServiceCall] = []
    hass.services.async_register("light", "turn_off", called.append)
    await _connect(hass, server, entry)
    assert await talk.save(_with(path, value)) == "WRONG"
    assert (await talk.look())["setup"] is None
    assert called == []


async def test_no_setup_is_not_the_empty_one(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, talk: _Talk
) -> None:
    """A message that forgot it does not delete what is kept."""
    await _connect(hass, server, entry)
    await talk.save(SETUP)
    await server.ask("SETUP", "s2")
    assert (await server.until("homeKept", 2))["problem"] == "WRONG"
    assert (await talk.look())["setup"] == SETUP


async def test_not_too_often(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, talk: _Talk
) -> None:
    """A server gone wrong does not wear out the disk."""
    await _connect(hass, server, entry)
    said = [await talk.save(SETUP) for _ in range(22)]
    assert said == [None] * 20 + ["FAILED"] * 2


async def test_a_server_of_before(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, talk: _Talk
) -> None:
    """It is spoken to as it understands."""
    server.protocol = None
    await _connect(hass, server, entry)
    answer = await talk.look()
    assert "setup" not in answer
    assert len(answer["entities"]) == 2
    assert server.connections == 1


async def test_a_server_before_the_objects_of_a_house(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    talk: _Talk,
    hass_storage: dict[str, Any],
) -> None:
    """It is not told what it does not know, and what it keeps is whole."""
    await _connect(hass, server, entry)
    lamp = {**SETUP["parts"][0], "kind": "LAMP", "id": "light.hall"}
    everything = {**SETUP, "parts": [*SETUP["parts"], lamp]}
    assert await talk.save(everything) is None
    assert await hass.config_entries.async_unload(entry.entry_id)
    server.protocol = 3
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests", 2)
    before = {"parts": SETUP["parts"], "rooms": SETUP["rooms"]}
    assert (await talk.look())["setup"] == before
    # an older page saves what it knows; what was known then is not known now
    assert await talk.save(before) is None
    (key,) = [key for key in hass_storage if key.startswith(DOMAIN)]
    assert hass_storage[key]["data"] == {**before, "known": None}


async def test_rooms_of_things_that_are_away(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, talk: _Talk
) -> None:
    """Right after a start much is not there yet; the setup stays whole."""
    await _connect(hass, server, entry)
    await talk.save(SETUP)
    hass.states.async_remove("sensor.kitchen_temperature")
    answer = await talk.look()
    assert [one["id"] for one in answer["entities"]] == ["light.hall"]
    assert answer["setup"] == SETUP
    assert ar.async_get(hass).async_get_area("kitchen")
