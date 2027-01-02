"""What the home tells by itself, and what of it leaves."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
import json
from typing import Any

from freezegun import api as freezegun_api
from freezegun.api import FrozenDateTimeFactory
import probatio
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.lambforge_home import connection as connection_module
from custom_components.lambforge_home.config_flow import TELLS
from custom_components.lambforge_home.const import (
    CONF_ENTITIES,
    CONF_TELL,
    DOMAIN,
    LOOK_EVERY,
)
from custom_components.lambforge_home.propose import propose
from custom_components.lambforge_home.tell import Teller
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .big_home import furnish
from .conftest import FakeServer

pytestmark = pytest.mark.freeze_time("2027-01-01 12:00:00+00:00")

LEFT = {"left": {"people": ["person.covert_ana"], "besides": []}, "quiet": {}}
NIGHT = {"from": "22:00:00", "to": "07:00:00"}


@pytest.fixture(autouse=True)
async def _real_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the day of the home is ours: the connection lives in real time."""
    # through its module: a name of ours would be frozen with the rest
    asyncio.get_running_loop().time = freezegun_api.real_monotonic
    monkeypatch.setattr(connection_module, "ANSWER_WITHIN", 5)


@pytest.fixture(autouse=True)
async def _utc(_real_connection: None, hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("UTC")


class Days:
    """Time goes, and the rules are looked at."""

    def __init__(
        self, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Know every teller that runs, and look instead of its timer."""
        self._freezer = freezer
        self._run: list[Teller] = []
        start = Teller.start

        async def known(teller: Teller, home_id: str) -> Callable[[], None]:
            end = await start(teller, home_id)
            self._run.append(teller)

            def ended() -> None:
                self._run.remove(teller)
                end()

            return ended

        monkeypatch.setattr(Teller, "start", known)

    async def go(self, minutes: float) -> None:
        """So many minutes pass."""
        for _ in range(round(minutes * 60 / LOOK_EVERY)):
            self._freezer.tick(timedelta(seconds=LOOK_EVERY))
            for teller in list(self._run):
                await teller.look()
            await asyncio.sleep(0)


@pytest.fixture
def days(freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch) -> Days:
    """The clock of this home."""
    return Days(freezer, monkeypatch)


def _put(hass: HomeAssistant, entry: MockConfigEntry, tell: dict, *more: str) -> None:
    hass.config_entries.async_update_entry(
        entry,
        options={
            CONF_ENTITIES: [*entry.options[CONF_ENTITIES], *more],
            CONF_TELL: tell,
        },
    )


async def _start(hass: HomeAssistant, server: FakeServer, entry: Any) -> None:
    before = server.count("homeRequests {")
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests {", before + 1)
    await server.until("homeBeat", before + 1)


def _is(hass: HomeAssistant, entity_id: str, state: str, **attributes: Any) -> None:
    hass.states.async_set(entity_id, state, attributes)


def _told(server: FakeServer) -> list[dict[str, Any]]:
    return [
        message["payload"]["variables"]
        for message in server.messages
        if "homeTells" in message["payload"]["query"]
    ]


async def test_everybody_left(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """A kind and the room of a chosen light; nobody is named, nothing is called."""
    services: list[Any] = []
    hass.bus.async_listen(EVENT_CALL_SERVICE, services.append)
    _put(hass, entry, LEFT)
    _is(hass, "person.covert_ana", "home", friendly_name="Covert Ana")
    _is(hass, "light.covert_lamp", "on", friendly_name="Covert lamp")
    await _start(hass, server, entry)
    await days.go(5)
    _is(hass, "person.covert_ana", "Covert office", friendly_name="Covert Ana")
    await days.go(4)
    assert _told(server) == []
    await days.go(120)
    assert _told(server) == [
        {"kind": "LIGHT_LEFT_ON", "names": ["Hall"], "number": None, "room": "hall"}
    ]
    assert "covert" not in "".join(server.received).lower()
    assert services == []


async def test_a_group_of_lights(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """Its lights are named, not the room it was put in."""
    _put(hass, entry, LEFT, "light.all", "light.own")
    _is(hass, "person.covert_ana", "home")
    for name, label, member in (
        ("light.all", "All", "light.hall"),
        ("light.own", "Garden", "light.covert"),
    ):
        hass.states.async_set(
            name, "on", {"friendly_name": label, "entity_id": [member]}
        )
    await _start(hass, server, entry)
    await days.go(5)
    _is(hass, "person.covert_ana", "not_home")
    await days.go(10)
    assert _told(server)[0]["names"] == ["Hall", "Garden"]


async def test_it_looks_by_itself_until_it_is_taken_out(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every few seconds, and not after the entry is unloaded."""
    looks: list[int] = []

    async def look(_teller: Teller, _now: Any = None) -> None:
        looks.append(1)

    monkeypatch.setattr(Teller, "look", look)
    _put(hass, entry, LEFT)
    await _start(hass, server, entry)

    async def later() -> None:
        ahead = dt_util.utcnow() + timedelta(seconds=LOOK_EVERY + 1)
        async_fire_time_changed(hass, ahead)
        await hass.async_block_till_done()

    await later()
    assert len(looks) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    await later()
    assert len(looks) == 1


async def test_a_light_that_may_stay_on(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """The person said so in the form."""
    _put(hass, entry, {**LEFT, "left": {**LEFT["left"], "besides": ["light.hall"]}})
    _is(hass, "person.covert_ana", "home")
    await _start(hass, server, entry)
    await days.go(5)
    _is(hass, "person.covert_ana", "not_home")
    await days.go(30)
    assert _told(server) == []


async def test_rooms_are_called_as_on_the_page(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """A room that was renamed there has that name here too; a window has its own."""
    _put(
        hass,
        entry,
        {"rain": {"weather": ["weather.covert"], "besides": []}, "quiet": {}},
        "binary_sensor.pane",
        "binary_sensor.kitchen_door",
        "binary_sensor.free",
    )
    kitchen = ar.async_get(hass).async_get_area_by_name("Kitchen")
    for name in ("pane", "kitchen_door"):
        er.async_get(hass).async_get_or_create(
            "binary_sensor", "test", name, suggested_object_id=name
        )
        er.async_get(hass).async_update_entity(
            f"binary_sensor.{name}", area_id=kitchen.id
        )
    _is(hass, "binary_sensor.pane", "on", device_class="window", friendly_name="Pane")
    _is(
        hass,
        "binary_sensor.kitchen_door",
        "on",
        device_class="door",
        friendly_name="Door of the COOKERY",
    )
    _is(hass, "binary_sensor.free", "on", device_class="window", friendly_name="Roof\n")
    _is(hass, "binary_sensor.covert", "on", device_class="window")
    _is(hass, "weather.covert", "sunny")
    await _start(hass, server, entry)
    room = {
        "id": kitchen.id,
        "name": "Cookery",
        "level": None,
        "hidden": False,
        "temperatureId": None,
        "shows": [],
    }
    await server.ask("SETUP", "q1", setup={"parts": [], "rooms": [room]})
    await server.until("homeKept")
    await days.go(10)
    assert _told(server) == []
    _is(hass, "weather.covert", "pouring")
    await days.go(1)
    assert _told(server) == [
        {
            "kind": "RAIN_OPEN",
            "names": ["Pane (Cookery)", "Door of the COOKERY", "Roof"],
            "number": None,
            "room": kitchen.id,
        }
    ]
    assert "covert" not in "".join(server.received).lower()


async def test_a_forecast_by_the_hour(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """It is asked of a real weather entity, and only while something is open."""
    from homeassistant.components import weather

    asked: list[int] = []

    class Sky(weather.WeatherEntity):
        entity_id = "weather.sky"
        _attr_condition = "cloudy"
        _attr_native_temperature = 20
        _attr_native_temperature_unit = "°C"
        _attr_supported_features = weather.WeatherEntityFeature.FORECAST_HOURLY

        async def async_forecast_hourly(self) -> list[Any]:
            asked.append(1)
            at = dt_util.utcnow() + timedelta(minutes=40)
            return [{"datetime": at.isoformat(), "condition": "rainy"}]

    assert await async_setup_component(hass, "weather", {})
    await hass.data[weather.DATA_COMPONENT].async_add_entities([Sky()])
    _put(
        hass,
        entry,
        {"rain": {"weather": ["weather.sky"], "besides": []}, "quiet": {}},
        "binary_sensor.pane",
    )
    _is(hass, "binary_sensor.pane", "off", device_class="window", friendly_name="Pane")
    await _start(hass, server, entry)
    await days.go(20)
    assert asked == []
    _is(hass, "binary_sensor.pane", "on", device_class="window", friendly_name="Pane")
    await days.go(19)
    assert [one["kind"] for one in _told(server)] == ["RAIN_SOON"]
    # every ten minutes, not every look
    assert len(asked) == 2


async def test_the_power_and_the_battery(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """How full the battery is, if it was chosen; the meter itself is not named."""
    _put(
        hass,
        entry,
        {"grid": {"by": ["sensor.covert_l1", "sensor.covert_l2"]}, "quiet": {}},
        "sensor.house_battery_soc",
    )
    _is(
        hass,
        "sensor.house_battery_soc",
        "61.6",
        friendly_name="House battery SOC",
        unit_of_measurement="%",
        device_class="battery",
    )
    for phase in ("l1", "l2"):
        _is(hass, f"sensor.covert_{phase}", "231.4")
    await _start(hass, server, entry)
    await days.go(5)
    _is(hass, "sensor.covert_l1", "0")
    await days.go(5)
    # one phase is not the power
    assert _told(server) == []
    _is(hass, "sensor.covert_l2", "unavailable")
    await days.go(5)
    gone = {"kind": "GRID_GONE", "names": [], "number": 62, "room": None}
    assert _told(server) == [gone]

    # a restart in the dark says nothing again, and "back" is still waited for
    assert await hass.config_entries.async_unload(entry.entry_id)
    await _start(hass, server, entry)
    await days.go(60)
    assert _told(server) == [gone]
    hass.states.async_remove("sensor.house_battery_soc")
    _is(hass, "sensor.covert_l1", "229")
    await days.go(5)
    assert _told(server)[1:] == [
        {"kind": "GRID_BACK", "names": [], "number": None, "room": None}
    ]
    assert "covert" not in "".join(server.received).lower()


async def test_low_and_only_while_it_is_chosen(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """The middle of several; one that was taken out of the list is not read."""
    _put(
        hass,
        entry,
        {
            "battery": {"by": ["sensor.a", "sensor.b", "sensor.covert"], "limit": 30},
            "water": {"by": ["sensor.covert"], "limit": 50},
            "quiet": {},
        },
        "sensor.a",
        "sensor.b",
    )
    for name, level in (("a", "20"), ("b", "31"), ("covert", "1")):
        _is(hass, f"sensor.{name}", level, unit_of_measurement="%")
    await _start(hass, server, entry)
    await days.go(30)
    assert _told(server) == [
        {"kind": "BATTERY_LOW", "names": [], "number": 26, "room": None}
    ]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await _start(hass, server, entry)
    await days.go(60)
    assert len(_told(server)) == 1


async def test_quiet_hours(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    days: Days,
    freezer: FrozenDateTimeFactory,
) -> None:
    """At night nothing; in the morning what still holds."""
    freezer.move_to("2027-01-01 21:50:00+00:00")
    _put(
        hass,
        entry,
        {
            **LEFT,
            "water": {"by": ["sensor.a"], "limit": 30},
            "quiet": NIGHT,
        },
        "sensor.a",
    )
    _is(hass, "person.covert_ana", "home")
    _is(hass, "sensor.a", "80", unit_of_measurement="%")
    await _start(hass, server, entry)
    await days.go(15)
    _is(hass, "person.covert_ana", "not_home")
    _is(hass, "sensor.a", "9", unit_of_measurement="%")
    await days.go(60)
    _is(hass, "sensor.a", "90", unit_of_measurement="%")
    await days.go(7 * 60 + 40)
    assert _told(server) == []
    await days.go(20)
    assert [one["kind"] for one in _told(server)] == ["LIGHT_LEFT_ON"]


async def test_not_all_the_time(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """Half an hour between two of a kind, a dozen a day."""
    _put(hass, entry, {"grid": {"by": ["binary_sensor.plug"]}, "quiet": {}})
    await _start(hass, server, entry)
    for _ in range(20):
        _is(hass, "binary_sensor.plug", "on")
        await days.go(3)
        _is(hass, "binary_sensor.plug", "off")
        await days.go(3)
    kinds = [one["kind"] for one in _told(server)]
    # two hours: every half an hour it went, and it came back
    assert kinds == ["GRID_GONE", "GRID_BACK"] * 4
    for _ in range(40):
        _is(hass, "binary_sensor.plug", "on")
        await days.go(3)
        _is(hass, "binary_sensor.plug", "off")
        await days.go(3)
    assert len(_told(server)) == 12


async def test_what_did_not_arrive(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    days: Days,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It is said again until the server answers; "no" is an answer."""
    monkeypatch.setattr(connection_module, "ANSWER_WITHIN", 0.05)
    _put(hass, entry, {"grid": {"by": ["binary_sensor.plug"]}, "quiet": {}})
    _is(hass, "binary_sensor.plug", "on")
    await _start(hass, server, entry)
    await days.go(1)
    server.tells = None
    _is(hass, "binary_sensor.plug", "off")
    await days.go(1)
    assert len(_told(server)) > 1
    server.tells = "Too many messages."
    await days.go(1)
    count = len(_told(server))
    await days.go(60)
    assert len(_told(server)) == count


async def test_disconnected_by_its_owner(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """The answer says so, and nothing more is told."""
    _put(hass, entry, {"grid": {"by": ["binary_sensor.plug"]}, "quiet": {}})
    _is(hass, "binary_sensor.plug", "off")
    await _start(hass, server, entry)
    server.tells = False
    server.revoked = True
    await days.go(60)
    assert len(_told(server)) == 1
    assert hass.config_entries.flow.async_progress()[0]["context"]["source"] == "reauth"


async def test_a_server_of_before(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """It hears nothing it does not know; the form says why."""
    server.protocol = 2
    _put(hass, entry, {"grid": {"by": ["binary_sensor.plug"]}, "quiet": {}})
    _is(hass, "binary_sensor.plug", "off")
    await _start(hass, server, entry)
    await days.go(10)
    assert _told(server) == []
    form = await _open(hass, await _form(hass, entry), "grid")
    bad = await _send(hass, form, _filled(form))
    assert bad["errors"] == {"on": "old_server"}
    # turning it off is always possible
    assert _marked(await _send(hass, bad, {"on": False})) == set()
    assert "grid" not in entry.options[CONF_TELL]


async def test_nothing_is_left_behind(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    days: Days,
    hass_storage: dict[str, Any],
) -> None:
    """What was told is kept here, as kinds and times, and goes with the entry."""
    _put(hass, entry, LEFT)
    _is(hass, "person.covert_ana", "home")
    await _start(hass, server, entry)
    await days.go(5)
    kept = f"{DOMAIN}.{entry.entry_id}.told"
    assert kept not in hass_storage
    _is(hass, "person.covert_ana", "not_home")
    await days.go(10)
    text = json.dumps(hass_storage[kept]["data"])
    assert "LIGHT_LEFT_ON" in text
    assert "hall" not in text.lower()
    assert "ana" not in text
    await hass.config_entries.async_remove(entry.entry_id)
    assert kept not in hass_storage


# --- more that any home can tell of (protocol 6) ---


async def test_water_on_the_floor(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    days: Days,
    freezer: FrozenDateTimeFactory,
) -> None:
    """At once and at night; named only when it was chosen."""
    freezer.move_to("2027-01-01 23:00:00+00:00")
    _put(
        hass,
        entry,
        {
            "danger": {"by": ["binary_sensor.leak", "binary_sensor.covert_smoke"]},
            "quiet": NIGHT,
        },
        "binary_sensor.leak",
    )
    leak = {"device_class": "moisture", "friendly_name": "Under the sink"}
    smoke = {"device_class": "smoke", "friendly_name": "Covert cellar"}
    _is(hass, "binary_sensor.leak", "off", **leak)
    _is(hass, "binary_sensor.covert_smoke", "off", **smoke)
    await _start(hass, server, entry)
    await days.go(5)
    assert _told(server) == []
    _is(hass, "binary_sensor.leak", "on", **leak)
    _is(hass, "binary_sensor.covert_smoke", "on", **smoke)
    await days.go(0.25)
    assert _told(server) == [
        {"kind": "LEAK", "names": ["Under the sink"], "number": None, "room": None},
        {"kind": "SMOKE", "names": [], "number": None, "room": None},
    ]
    await days.go(120)
    assert len(_told(server)) == 2
    assert "covert" not in "".join(server.received).lower()


async def test_open_cold_warm_and_long(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """Each after its time, only of what is chosen, in the degrees of the home."""
    temperature = {"device_class": "temperature", "unit_of_measurement": "°F"}
    _put(
        hass,
        entry,
        {
            "open": {"by": ["binary_sensor.fridge", "binary_sensor.covert"], "minutes": 5},
            "cold": {"by": ["sensor.cellar", "sensor.covert"], "limit": 15},
            "warm": {"by": ["sensor.freezer"], "limit": -10},
            "long": {"by": ["switch.pump"], "minutes": 60},
            "quiet": {},
        },
        *("binary_sensor.fridge", "sensor.cellar", "sensor.freezer", "switch.pump"),
    )
    door = {"device_class": "door"}
    _is(hass, "binary_sensor.fridge", "on", friendly_name="Fridge", **door)
    _is(hass, "binary_sensor.covert", "on", friendly_name="Covert", **door)
    # 10 degrees Celsius, and 10 under zero less a bit
    _is(hass, "sensor.cellar", "50", friendly_name="Cellar", **temperature)
    _is(hass, "sensor.freezer", "0", friendly_name="Freezer", **temperature)
    _is(hass, "switch.pump", "on", friendly_name="Pump")
    await _start(hass, server, entry)
    await days.go(6)
    assert [(one["kind"], one["names"]) for one in _told(server)] == [
        ("LEFT_OPEN", ["Fridge"])
    ]
    await days.go(5)
    _is(hass, "sensor.freezer", "30", friendly_name="Freezer", **temperature)
    await days.go(40)
    assert [(one["kind"], one["names"]) for one in _told(server)[1:]] == [
        ("TOO_COLD", ["Cellar"]),
        ("TOO_WARM", ["Freezer"]),
    ]
    await days.go(15)
    assert _told(server)[-1]["kind"] == "RUNS_LONG"
    # once: also after a restart
    assert await hass.config_entries.async_unload(entry.entry_id)
    await _start(hass, server, entry)
    await days.go(120)
    assert len(_told(server)) == 4


async def test_a_device_that_needs_something(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """Its battery need not be chosen; what is charged by itself is no news."""
    owner = hass.config_entries.async_entries("test")[0]
    entities = er.async_get(hass)
    things = {}
    for name in ("door", "inverter", "plug", "left_out"):
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=owner.entry_id, identifiers={("test", name)}
        )
        for kind in ("thing", "battery", "power"):
            things[name, kind] = entities.async_get_or_create(
                "sensor", "test", f"{name}{kind}", device_id=device.id
            ).entity_id
    chosen = [things[name, "thing"] for name in ("door", "inverter", "plug", "left_out")]
    _put(
        hass,
        entry,
        {"devices": {"besides": [things["left_out", "thing"]]}, "quiet": {}},
        *chosen,
    )
    battery = {"device_class": "battery", "unit_of_measurement": "%"}
    for name in ("door", "inverter", "plug", "left_out"):
        _is(hass, things[name, "thing"], "1", friendly_name=f"The {name}")
    _is(hass, things["door", "battery"], "9", **battery)
    _is(hass, things["inverter", "battery"], "9", **battery)
    _is(hass, things["inverter", "power"], "100", device_class="power")
    _is(hass, things["plug", "thing"], "unavailable", friendly_name="The plug")
    _is(hass, things["left_out", "thing"], "unavailable", friendly_name="The left_out")
    await _start(hass, server, entry)
    await days.go(59)
    assert _told(server) == []
    await days.go(180)
    assert [(one["kind"], one["names"]) for one in _told(server)] == [
        ("DEVICE_LOW", ["The door"]),
        ("DEVICE_GONE", ["The plug"]),
    ]


async def test_a_server_that_knows_only_the_first_kinds(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """It hears those; the others wait for it, and the form says why."""
    server.protocol = 5
    _put(
        hass,
        entry,
        {
            "grid": {"by": ["binary_sensor.plug"]},
            "danger": {"by": ["binary_sensor.leak"]},
            "start": {"quiet": False},
            "quiet": {},
        },
    )
    _is(hass, "binary_sensor.plug", "off")
    _is(hass, "binary_sensor.leak", "on", device_class="moisture")
    await _start(hass, server, entry)
    await days.go(5)
    assert [one["kind"] for one in _told(server)] == ["GRID_GONE"]
    assert await _tell(hass, "light.hall") == "old_server"
    menu = await _form(hass, entry)
    # what was turned on stays in the list, what is new to the server is not there
    assert {"danger", "start"} < set(_listed(menu))
    assert {"cold", "devices"}.isdisjoint(_listed(menu))
    form = await _open(hass, menu, "danger")
    bad = await _send(hass, form, _filled(form))
    assert bad["errors"] == {"on": "old_server"}


# --- what an automation asks for ---


async def _tell(hass: HomeAssistant, entity_id: str) -> str | None:
    said = await hass.services.async_call(
        DOMAIN,
        "tell",
        {"kind": "did_not_start", "entity_id": entity_id},
        blocking=True,
        return_response=True,
    )
    assert said
    assert said["told"] is (said["reason"] is None)
    return said["reason"]


async def test_an_automation_asks(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A kind and the name of a chosen thing leave, and it hears what became of it."""
    _put(hass, entry, {"start": {"quiet": False}, "quiet": NIGHT})
    await _start(hass, server, entry)
    assert await _tell(hass, "sensor.covert") == "not_chosen"
    assert server.count("homeReports") == 0
    server.reports = "NO_DEVICE"
    assert await _tell(hass, "light.hall") == "no_device"
    server.reports = "NOT_WANTED"
    assert await _tell(hass, "light.hall") == "not_turned_on"
    server.reports = "SENT"
    # two at once: one of them is the first
    both = await asyncio.gather(_tell(hass, "light.hall"), _tell(hass, "light.hall"))
    assert sorted(both, key=str) == [None, "too_soon"]
    assert await server.until("homeReports", 3) == {
        "kind": "DID_NOT_START",
        "name": "Hall light",
        "room": "hall",
    }
    assert server.count("homeReports") == 3
    freezer.move_to("2027-01-01 23:00:00+00:00")
    assert await _tell(hass, "light.hall") == "quiet"
    assert "covert" not in "".join(server.received).lower()


async def test_an_automation_that_does_not_listen(
    hass: HomeAssistant,
    server: FakeServer,
    entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Then the reason is an error; what it asks wrongly is one, too."""
    monkeypatch.setattr(connection_module, "ANSWER_WITHIN", 0.05)
    call = {"kind": "did_not_start", "entity_id": "light.hall"}
    await _start(hass, server, entry)
    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(DOMAIN, "tell", call, blocking=True)
    assert error.value.translation_key == "not_turned_on"
    for wrong in ({"kind": "turn_on"}, {"entity_id": ["light.hall"]}, {"text": "Hi"}):
        with pytest.raises(probatio.Invalid):
            await hass.services.async_call(
                DOMAIN, "tell", {**call, **wrong}, blocking=True
            )
    _put(hass, entry, {"start": {"quiet": True}, "quiet": {}})
    await hass.config_entries.async_reload(entry.entry_id)
    await server.until("homeBeat", 2)
    server.reports = None
    assert await _tell(hass, "light.hall") == "no_answer"
    assert await hass.config_entries.async_unload(entry.entry_id)
    # it stays while nothing is connected: an automation never fails to load
    assert await _tell(hass, "light.hall") == "no_answer"


async def test_an_automation_of_a_home_that_was_disconnected(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """The answer says so, and the home asks to be connected again."""
    _put(hass, entry, {"start": {"quiet": False}, "quiet": {}})
    await _start(hass, server, entry)
    server.reports = "DISCONNECTED"
    server.revoked = True
    assert await _tell(hass, "light.hall") == "no_answer"
    await hass.async_block_till_done()
    assert hass.config_entries.flow.async_progress()[0]["context"]["source"] == "reauth"


# --- the form ---


async def _send(hass: HomeAssistant, flow: dict[str, Any], data: Any) -> dict[str, Any]:
    return await hass.config_entries.options.async_configure(flow["flow_id"], data)


async def _form(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    return await _send(hass, menu, {"next_step_id": "tell"})


def _listed(menu: dict[str, Any]) -> list[str]:
    """What the list offers to be told of."""
    return [
        one
        for option in menu["menu_options"]
        if (one := option.removeprefix("tell_")) in TELLS
    ]


def _marked(menu: dict[str, Any]) -> set[str]:
    """What the list shows as turned on."""
    return {one for one in TELLS if menu["description_placeholders"][one]}


async def _open(hass: HomeAssistant, menu: dict[str, Any], one: str) -> dict[str, Any]:
    form = await _send(hass, menu, {"next_step_id": f"tell_{one}"})
    assert form["step_id"] == f"tell_{one}"
    return form


def _filled(form: dict[str, Any]) -> dict[str, Any]:
    """What the form is filled in with, as the browser sends it back."""
    return {
        str(key): key.description["suggested_value"]
        for key in form["data_schema"].schema
        if (key.description or {}).get("suggested_value") is not None
    }


async def test_the_form_in_a_big_home(
    hass: HomeAssistant, server: FakeServer, days: Days
) -> None:
    """Off at first; what is turned on comes filled in with what fits."""
    owner = MockConfigEntry(domain="invented")
    owner.add_to_hass(hass)
    furnish(hass, owner)
    _is(
        hass,
        "person.ana",
        "home",
        device_trackers=["device_tracker.ana"],
        friendly_name="Ana",
    )
    _is(hass, "person.guest", "unknown", device_trackers=[], friendly_name="Guest")
    _is(hass, "weather.by_day", "sunny", supported_features=1)
    _is(hass, "weather.by_hour", "sunny", supported_features=3)
    chosen = [
        *(await propose(hass)).found,
        "binary_sensor.washing_machine_door",
    ]
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"server": server.address, "home_id": "h1", "token": "lfh_test"},
        options={CONF_ENTITIES: chosen, "declined": ["light.hall_ceiling"]},
    )
    entry.add_to_hass(hass)

    menu = await _form(hass, entry)
    assert menu["type"] is FlowResultType.MENU
    assert _marked(menu) == set()
    assert menu["description_placeholders"]["hours"] == "22:00 - 07:00"
    hours = await _send(hass, menu, {"next_step_id": "tell_hours"})
    assert _filled(hours) == {"quiet_from": "22:00:00", "quiet_to": "07:00:00"}
    half = await _send(hass, hours, {"quiet_from": "22:00:00"})
    assert half["errors"] == {"quiet_to": "both_times"}
    menu = await _send(
        hass, half, {"quiet_from": "22:00:00", "quiet_to": "06:30:00"}
    )
    assert menu["description_placeholders"]["hours"] == "22:00 - 06:30"

    filled = {
        "left": {"left_people": ["person.ana"]},
        "rain": {
            "rain_weather": ["weather.by_hour"],
            "rain_besides": ["binary_sensor.washing_machine_door"],
        },
        "grid": {
            "grid_by": [
                f"sensor.voltara_{n}_grid_l{phase}_voltage"
                for n in (1, 2)
                for phase in (1, 2, 3)
            ]
        },
        "battery": {
            "battery_by": [f"sensor.voltara_pack_{n}_soc" for n in (1, 2, 3, 4)],
            "battery_limit": 20,
        },
        "water": {"water_by": ["sensor.water_tank_level"], "water_limit": 20},
    }
    # opened, and left without it
    form = await _open(hass, menu, "grid")
    menu = await _send(hass, form, {**_filled(form), "on": False})
    assert _marked(menu) == set()
    # what is wrong is said in the form of the one it is about
    form = await _open(hass, menu, "left")
    bad = await _send(
        hass, form, {"on": True, "left_people": ["person.ana", "person.guest"]}
    )
    assert bad["errors"] == {"left_people": "no_tracker"}
    assert bad["description_placeholders"]["people"] == "Guest"
    menu = await _send(hass, bad, {"on": False})
    form = await _open(hass, menu, "grid")
    bad = await _send(hass, form, {"on": True, "grid_by": []})
    assert bad["errors"] == {"grid_by": "pick_one"}
    menu = await _send(hass, bad, {"on": False})

    for one, fits in filled.items():
        form = await _open(hass, menu, one)
        assert _filled(form) == {"on": False, **fits}
        menu = await _send(
            hass, form, {"on": True, **fits, **({"battery_limit": 35.0} if one == "battery" else {})}
        )
        # kept at once, and marked
        assert one in _marked(menu)
        assert one in entry.options[CONF_TELL]
    done = await _send(hass, menu, {"next_step_id": "tell_done"})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    told = entry.options[CONF_TELL]
    assert told["battery"] == {"by": filled["battery"]["battery_by"], "limit": 35}
    assert told["left"] == {"people": ["person.ana"], "besides": []}
    assert told["quiet"] == {"from": "22:00:00", "to": "06:30:00"}
    assert entry.options[CONF_ENTITIES] == chosen
    assert entry.options["declined"] == ["light.hall_ceiling"]

    # another choice does not forget it, and it comes back as it was
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    listed = await _send(hass, menu, {"next_step_id": "choose"})
    fewer = [one for one in chosen if one != "sensor.voltara_pack_4_soc"]
    await _send(hass, listed, {CONF_ENTITIES: fewer})
    assert entry.options[CONF_TELL] == told
    menu = await _form(hass, entry)
    assert _marked(menu) == set(filled)
    form = await _open(hass, menu, "battery")
    assert _filled(form) == {
        "on": True,
        "battery_by": filled["battery"]["battery_by"][:3],
        "battery_limit": 35,
    }

    # and off again; the quiet hours stay as they were set
    menu = await _send(hass, form, {"on": False})
    for one in set(filled) - {"battery"}:
        menu = await _send(hass, await _open(hass, menu, one), {"on": False})
    assert _marked(menu) == set()
    assert entry.options[CONF_TELL] == {"quiet": told["quiet"]}


async def test_it_counts_at_once(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry, days: Days
) -> None:
    """With the window still open, and on the same connection."""
    await _start(hass, server, entry)
    running = entry.runtime_data
    assert await _tell(hass, "light.hall") == "not_turned_on"
    form = await _open(hass, await _form(hass, entry), "start")
    # only looked at: it is off, and stays off
    assert _filled(form)["on"] is False
    menu = await _send(hass, form, _filled(form))
    assert _marked(menu) == set()
    assert await _tell(hass, "light.hall") == "not_turned_on"
    form = await _open(hass, menu, "start")
    menu = await _send(hass, form, {"on": True, "start_quiet": True})
    assert await _tell(hass, "light.hall") is None
    # a rule begins to be looked at, and ends
    _is(hass, "binary_sensor.plug", "off", device_class="power")
    form = await _open(hass, menu, "grid")
    menu = await _send(hass, form, {"on": True, "grid_by": ["binary_sensor.plug"]})
    await days.go(5)
    assert [one["kind"] for one in _told(server)] == ["GRID_GONE"]
    form = await _open(hass, menu, "grid")
    assert _filled(form)["on"] is True
    await _send(hass, form, {"on": False})
    _is(hass, "binary_sensor.plug", "on", device_class="power")
    await days.go(5)
    assert len(_told(server)) == 1
    assert entry.runtime_data is running


async def test_what_can_not_be_told(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Without a light, a window or a tank among the chosen it is not asked about."""
    hass.config_entries.async_update_entry(
        entry, options={CONF_ENTITIES: ["sensor.kitchen_temperature"]}
    )
    menu = await _form(hass, entry)
    assert _listed(menu) == ["cold", "warm", "grid", "devices", "start"]
    # turned on before the light was taken out: it stays, to be turned off
    _put(hass, entry, LEFT)
    menu = await _form(hass, entry)
    assert _listed(menu)[0] == "left"
    form = await _open(hass, menu, "left")
    bad = await _send(hass, form, _filled(form))
    assert bad["errors"] == {"on": "no_lights"}
    menu = await _send(hass, bad, {"on": False})
    assert "left" not in _listed(menu)
    assert "left" not in entry.options[CONF_TELL]


async def test_the_form_of_the_rest(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Filled in with rooms and not with a boiler; kept as the rules read it."""
    new = ("danger", "open", "cold", "warm", "devices", "long", "start")
    assert {"danger", "open"}.isdisjoint(_listed(await _form(hass, entry)))
    chosen = [*entry.options[CONF_ENTITIES], "sensor.boiler", "binary_sensor.window"]
    hass.config_entries.async_update_entry(entry, options={CONF_ENTITIES: chosen})
    _is(hass, "sensor.boiler", "60", device_class="temperature", friendly_name="Boiler")
    _is(hass, "binary_sensor.window", "off", device_class="window")
    _is(hass, "binary_sensor.leak", "off", device_class="moisture")
    _is(hass, "binary_sensor.r", "off", device_class="moisture", friendly_name="Rain")
    fits = {
        "danger": {"danger_by": ["binary_sensor.leak"]},
        "open": {"open_by": ["binary_sensor.window"], "open_minutes": 30},
        "cold": {"cold_by": ["sensor.kitchen_temperature"], "cold_limit": 15},
        "warm": {"warm_by": ["sensor.kitchen_temperature"], "warm_limit": 30},
        "devices": {},
        "long": {"long_minutes": 180},
        "start": {},
    }
    said = {
        "open": {"open_by": ["binary_sensor.window"]},
        "cold": {"cold_by": ["sensor.kitchen_temperature"], "cold_limit": 7.5},
        "long": {"long_by": ["light.hall"], "long_minutes": 180},
        "start": {"start_quiet": True},
    }
    menu = await _form(hass, entry)
    for one in new:
        form = await _open(hass, menu, one)
        assert _filled(form) == {"on": False, **fits[one]}
        if one == "long":
            form = await _send(hass, form, {**_filled(form), "on": True})
            assert form["errors"] == {"long_by": "pick_one"}
        menu = await _send(hass, form, {"on": True, **said.get(one, fits[one])})
    assert _marked(menu) == set(new)
    told = entry.options[CONF_TELL]
    assert {one: told[one] for one in new} == {
        "danger": {"by": ["binary_sensor.leak"]},
        "open": {"by": ["binary_sensor.window"], "minutes": 30},
        "cold": {"by": ["sensor.kitchen_temperature"], "limit": 7.5},
        "warm": {"by": ["sensor.kitchen_temperature"], "limit": 30},
        "devices": {"besides": []},
        "long": {"by": ["light.hall"], "minutes": 180},
        "start": {"quiet": True},
    }
    assert _filled(await _open(hass, menu, "cold"))["cold_limit"] == 7.5
