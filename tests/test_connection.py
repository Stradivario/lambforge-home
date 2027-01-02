"""What leaves the home, when, and what the server can not do."""

import asyncio
from collections.abc import Callable
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lambforge_home import connection as connection_module
from custom_components.lambforge_home.const import CONF_ENTITIES
from homeassistant.core import HomeAssistant, ServiceCall

from .conftest import TOKEN, FakeServer


async def _connect(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests")
    await server.until("homeBeat")


async def _until(true: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not true():
            await asyncio.sleep(0.01)


async def test_only_what_was_chosen(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Names, rooms and floors of anything else stay in the home."""
    await _connect(hass, server, entry)
    await server.ask("SNAPSHOT", "q1")
    answer = await server.until("homeAnswer")
    assert answer["id"] == "q1"
    assert answer["floors"] == [
        {"id": "ground_floor", "name": "Ground floor", "level": 0}
    ]
    assert sorted(answer["areas"], key=lambda area: area["id"]) == [
        {
            "id": "hall",
            "name": "Hall",
            "floorId": None,
            # it has one, but that one was not chosen
            "temperatureId": None,
        },
        {
            "id": "kitchen",
            "name": "Kitchen",
            "floorId": "ground_floor",
            "temperatureId": "sensor.kitchen_temperature",
        },
    ]
    temperature, light = answer["entities"]
    assert temperature.pop("changedAt")
    assert temperature == {
        "id": "sensor.kitchen_temperature",
        "name": "Kitchen temperature",
        "areaId": "kitchen",
        "state": "21.4",
        "unit": "°C",
        "deviceClass": "temperature",
        "role": None,
    }
    # the area of its device
    assert light["areaId"] == "hall"

    await server.ask("WATCH")
    hass.states.async_set("sensor.covert", "5353", {"friendly_name": "Covert thing"})
    hass.states.async_set("light.hall", "off", {"friendly_name": "Hall light"})
    await server.until("homeChanged")
    everything = "\n".join(server.received)
    for secret in ("covert", "Covert", "4242", "5353", "ecret"):
        assert secret not in everything


async def test_what_the_energy_settings_say(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """The person said there what is the sun; only what was chosen is told."""
    chosen = ["sensor.roof", "sensor.meter", "sensor.store", "sensor.charge"]
    for one in (*chosen, "sensor.covert"):
        hass.states.async_set(one, "5", {"unit_of_measurement": "kW"})
    hass.config.components.add("energy")
    manager = type("Manager", (), {})()
    manager.data = {
        "energy_sources": [
            {"type": "solar", "stat_energy_from": "x:y", "stat_rate": "sensor.roof"},
            {"type": "grid", "stat_energy_from": None, "stat_rate": "sensor.meter"},
            {
                "type": "battery",
                "stat_rate": "sensor.store",
                "stat_soc": "sensor.charge",
            },
            {"type": "solar", "stat_energy_from": "sensor.covert"},
            {"type": "gas", "stat_energy_from": "sensor.meter"},
            {"type": "something new"},
        ]
    }

    async def get_manager(_hass: HomeAssistant) -> object:
        return manager

    hass.config_entries.async_update_entry(entry, options={CONF_ENTITIES: chosen})
    await _connect(hass, server, entry)
    with patch(
        "custom_components.lambforge_home.shown.async_import_module",
        return_value=SimpleNamespace(async_get_manager=get_manager),
    ):
        await server.ask("SNAPSHOT", "q1")
        answer = await server.until("homeAnswer")
    assert {one["id"]: one["role"] for one in answer["entities"]} == {
        "sensor.roof": "SOLAR",
        "sensor.meter": "GRID",
        "sensor.store": "BATTERY",
        "sensor.charge": "BATTERY_LEVEL",
    }
    assert "covert" not in "\n".join(server.received)


_THERMOSTAT = {
    "friendly_name": "Floor heating",
    "current_temperature": 22.5,
    "temperature": 23,
    "target_temp_low": None,
    "current_humidity": float("nan"),
    "hvac_action": "heating",
    # nothing else of it is told
    "preset_mode": "covert",
}


async def test_what_a_thermostat_measures(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Its state says only how it works; the rest is told too, and its changes."""
    hass.states.async_set("climate.floor", "auto", _THERMOSTAT)
    hass.states.async_set(
        "humidifier.air",
        "on",
        {"current_humidity": 41, "humidity": 50, "action": "drying"},
    )
    hass.states.async_set("water_heater.tank", "eco", {})
    hass.config_entries.async_update_entry(
        entry,
        options={
            CONF_ENTITIES: ["climate.floor", "humidifier.air", "water_heater.tank"]
        },
    )
    await _connect(hass, server, entry)
    await server.ask("SNAPSHOT", "q1")
    answer = await server.until("homeAnswer")
    floor, air, tank = answer["entities"]
    assert floor["state"] == "auto"
    assert floor["climate"] == {
        "temperature": 22.5,
        "humidity": None,
        "target": 23,
        "targetHigh": None,
        "doing": "heating",
        "unit": "°C",
    }
    assert air["climate"] == {
        "humidity": 41,
        "target": 50,
        "doing": "drying",
        "unit": "°C",
    }
    assert "climate" not in tank

    await server.ask("WATCH")
    await server.until("homeChanged")
    hass.states.async_set("climate.floor", "auto", {**_THERMOSTAT, "preset_mode": "x"})
    hass.states.async_set("climate.floor", "auto", {**_THERMOSTAT, "temperature": 24})
    changed = await server.until("homeChanged", 2)
    assert [one["climate"]["target"] for one in changed["entities"]] == [24]
    assert "covert" not in "\n".join(server.received)

    # one of before is told what it knows
    server.protocol = 3
    await server.drop()
    await server.until("homeRequests", 2)
    await server.ask("SNAPSHOT", "q2")
    answer = await server.until("homeAnswer", 2)
    assert [one["id"] for one in answer["entities"]] == [
        "climate.floor",
        "humidifier.air",
        "water_heater.tank",
    ]
    assert not [one for one in answer["entities"] if "climate" in one]


async def test_a_mistake_of_ours_is_not_the_end(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """It connects again, and does not say what it was about."""
    await _connect(hass, server, entry)
    with patch.object(
        entry.runtime_data.connection._shown, "snapshot", side_effect=KeyError("Kitchen")
    ):
        await server.ask("SNAPSHOT", "q1")
        await server.until("homeRequests", 2)
    assert "Unexpected KeyError" in caplog.text
    assert "Kitchen" not in caplog.text


async def test_nothing_chosen_is_nothing_sent(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """As it is right after connecting."""
    hass.config_entries.async_update_entry(entry, options={})
    await _connect(hass, server, entry)
    await server.ask("SNAPSHOT", "q1")
    answer = await server.until("homeAnswer")
    assert answer == {
        "id": "q1",
        "floors": [],
        "areas": [],
        "entities": [],
        "setup": None,
    }
    await server.ask("WATCH")
    hass.states.async_set("light.hall", "off")
    await asyncio.sleep(0.15)
    assert server.count("homeChanged") == 0


async def test_kinds_left_out_are_left_out_even_if_stored(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """The rule is in what sends, not only in the form."""
    hass.states.async_set("lock.door", "locked")
    hass.states.async_set("alarm_control_panel.home", "armed_away")
    hass.states.async_set("person.somebody", "home")
    hass.states.async_set("camera.yard", "idle")
    hass.states.async_set("cover.car", "open", {"device_class": "garage"})
    hass.config_entries.async_update_entry(
        entry,
        options={
            CONF_ENTITIES: [
                "lock.door",
                "alarm_control_panel.home",
                "person.somebody",
                "camera.yard",
                "cover.car",
                "not an entity",
                "light.hall",
            ]
        },
    )
    await _connect(hass, server, entry)
    await server.ask("SNAPSHOT", "q1")
    answer = await server.until("homeAnswer")
    assert [entity["id"] for entity in answer["entities"]] == ["light.hall"]


async def test_changes_only_while_somebody_looks(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nobody looks: nothing is sent. Somebody does: the latest, in one message."""
    monkeypatch.setattr(connection_module, "WATCH_FOR", 0.4)
    await _connect(hass, server, entry)
    hass.states.async_set("light.hall", "off")
    await asyncio.sleep(0.15)
    assert server.count("homeChanged") == 0

    await server.ask("WATCH")
    first = await server.until("homeChanged")  # what was missed
    assert {entity["id"] for entity in first["entities"]} == {
        "sensor.kitchen_temperature",
        "light.hall",
    }
    for value in range(20):
        hass.states.async_set("sensor.kitchen_temperature", str(value))
    second = await server.until("homeChanged", 2)
    assert [entity["state"] for entity in second["entities"]] == ["19"]
    hass.states.async_remove("light.hall")
    third = await server.until("homeChanged", 3)
    assert third == {"entities": [], "gone": ["light.hall"]}

    await asyncio.sleep(0.5)
    hass.states.async_set("sensor.kitchen_temperature", "30")
    await asyncio.sleep(0.15)
    assert server.count("homeChanged") == 3


async def test_it_comes_back(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """A dropped connection is made again, by itself."""
    await _connect(hass, server, entry)
    await server.drop()
    await server.until("homeRequests", 2)
    await _until(lambda: entry.runtime_data.connection.connected)
    assert server.connections == 2


async def test_a_dead_connection_is_noticed(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nobody answers the beat: a new connection."""
    monkeypatch.setattr(connection_module, "ANSWER_WITHIN", 0.1)
    server.beats = None
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests", 3)


async def test_the_wait_grows(
    hass: HomeAssistant, entry: MockConfigEntry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each wait is longer than the last, up to a limit, and never exact."""
    waits: list[float] = []
    real = asyncio.sleep

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        await real(0)

    class Nobody:
        async def ws_connect(self, *_args: object, **_kwargs: object) -> None:
            if len(waits) == 12:
                raise connection_module.Revoked
            raise OSError

    monkeypatch.setattr(connection_module, "RETRY_MIN", 2)
    monkeypatch.setattr(connection_module.asyncio, "sleep", sleep)
    connection = connection_module.Connection(
        hass,
        Nobody(),
        connection_module.Server("http://127.0.0.1:1"),
        TOKEN,
        connection_module.Shown(hass, []),
        connection_module.HouseSetup(hass, entry.entry_id),
    )
    with pytest.raises(connection_module.Revoked):
        await connection.run()
    for n, wait in enumerate(waits):
        full = min(2 * 2**n, 300)
        assert full * 0.5 <= wait <= full * 1.5
    assert len(set(waits)) == 12


@pytest.mark.parametrize("how", ["request", "beat", "token"])
async def test_disconnected_by_its_owner(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, how: str
) -> None:
    """However it is told, it stops and asks the person."""
    if how == "beat":
        server.beats = False
    if how == "token":
        server.revoked = True
    await hass.config_entries.async_setup(entry.entry_id)
    if how == "request":
        await server.until("homeRequests")
        await server.ask("REVOKED")
    await _until(lambda: bool(hass.config_entries.flow.async_progress()))
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"
    await asyncio.sleep(0.2)
    assert server.connections == 1


async def test_the_server_can_not_do_anything(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unknown message is refused, and the connection goes on."""
    called: list[ServiceCall] = []
    hass.services.async_register("light", "turn_off", called.append)
    await _connect(hass, server, entry)
    before = len(server.messages)
    for kind in ("CALL_SERVICE", "light.turn_off", "snapshot", "__class__", "run"):
        await server.ask(kind, "q1")
    for strange in (
        {"type": "call_service", "domain": "light", "service": "turn_off"},
        {"type": "data", "id": "7", "payload": {"data": {"homeRequests": 1}}},
        {"type": "data"},
        [],
        "x",
        None,
    ):
        await server.say(strange)
    await server.ask("SNAPSHOT", "q2")
    await server.until("homeAnswer")
    assert len(server.messages) == before + 1
    assert server.connections == 1
    assert called == []
    assert caplog.text.count("something unknown; refused") == 5


def test_there_is_no_way_to_call_a_service() -> None:
    """Not a promise: nothing touches services, but to offer one action of ours."""
    folder = Path(connection_module.__file__).parent
    for file in folder.glob("*.py"):
        text = file.read_text()
        if file.name == "action.py":
            assert text.count(".services") == 1
            text = text.replace("hass.services.async_register(", "")
        assert ".services" not in text, file.name
        assert "async_call" not in text, file.name
        assert "async_set(" not in text, file.name


async def test_too_big_or_unreadable_ends_the_connection(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """And a new one is made."""
    await _connect(hass, server, entry)
    await server.say({"type": "ka", "x": "x" * 70_000})
    await server.until("homeRequests", 2)
    await server._socket.send_str("not json")
    await server.until("homeRequests", 3)


async def test_it_says_nothing_about_the_home_in_the_log(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Our own lines, at the lowest level."""
    caplog.set_level(logging.DEBUG)
    await _connect(hass, server, entry)
    await server.ask("SNAPSHOT", "q1")
    await server.until("homeAnswer")
    await server.drop()
    await server.until("homeRequests", 2)
    ours = [r for r in caplog.records if "lambforge_home.connection" in r.name]
    assert ours
    for record in ours:
        for secret in (TOKEN, "kitchen", "Kitchen", "21.4", server.address):
            assert secret not in record.getMessage()


async def test_unloading_closes_the_connection(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Nothing is left behind."""
    await _connect(hass, server, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await _until(lambda: server._socket.closed)
    await asyncio.sleep(0.1)
    assert server.connections == 1


def test_both_languages_say_the_same_things() -> None:
    """The same keys, and the same things to fill in."""
    folder = Path(connection_module.__file__).parent / "translations"

    def keys(value: object, at: str = "") -> dict[str, int]:
        if isinstance(value, dict):
            return {
                k: v
                for key, one in value.items()
                for k, v in keys(one, f"{at}.{key}").items()
            }
        return {at: str(value).count("{")}

    english, bulgarian = (
        keys(json.loads((folder / f"{lang}.json").read_text())) for lang in ("en", "bg")
    )
    assert english == bulgarian
