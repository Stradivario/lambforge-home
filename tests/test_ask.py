"""Arrange with AI: what leaves, when, and what of the answer is believed."""

import asyncio
import json
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lambforge_home import ask, config_flow, connection as connection_module
from custom_components.lambforge_home.const import (
    CONF_DECLINED,
    CONF_ENTITIES,
    CONF_HINTS,
    CONF_SERVER,
    DOMAIN,
    MAX_ASKED,
    MAX_ASKED_BYTES,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

from .big_home import Device
from .conftest import FakeServer
from .test_propose import _listed, _send, big  # noqa: F401

# Nobody may hear of these, asked or not.
PRIVATE = (
    "Front door lock",
    "Alarm siren",
    "Garage door relay",
    "Hall motion",
    "Motion in the cellar",
    "Ana is at home",
    "Ana phone battery",
    "Pool camera led",
    "Hidden relay",
    "Türschloss Flur",
    "Videoüberwachung Hof",
    "Serrure entrée",
    "Cerradura principal",
    "Präsenzmelder",
    "Détecteur de mouvement",
    "Домофон вход",
    "Camera room",
    "Motion floor",
)


def _add(
    hass: HomeAssistant,
    entity_id: str,
    name: str,
    state: str = "on",
    unit: str | None = None,
    kind: str | None = None,
    device: str | None = None,
    area: str | None = None,
    **more: Any,
) -> str:
    """Put a thing into the home, on a device when it is said."""
    owner = hass.config_entries.async_entries("test")
    if not owner:
        made = MockConfigEntry(domain="test")
        made.add_to_hass(hass)
        owner = [made]
    domain, _, object_id = entity_id.partition(".")
    devices = dr.async_get(hass)
    on = (
        devices.async_get_or_create(
            config_entry_id=owner[0].entry_id, identifiers={("test", device)}, name=device
        )
        if device
        else None
    )
    entities = er.async_get(hass)
    entities.async_get_or_create(
        domain,
        more.pop("platform", "test"),
        object_id,
        suggested_object_id=object_id,
        device_id=on.id if on else None,
        **more,
    )
    if area:
        place = ar.async_get(hass).async_get_or_create(area)
        entities.async_update_entity(entity_id, area_id=place.id)
    hass.states.async_set(
        entity_id,
        state,
        {
            "friendly_name": name,
            **({"unit_of_measurement": unit} if unit else {}),
            **({"device_class": kind} if kind else {}),
        },
    )
    return entity_id


@pytest.fixture
def borehole(hass: HomeAssistant) -> None:
    """A tank with two relays which say nothing of what they are, and secrets."""
    ar.async_get(hass).async_get_or_create("Yard")
    _add(hass, "switch.relay_1", "Pump Relay Switch", device="ESP tank")
    _add(hass, "switch.relay_2", "Relay 2", device="ESP tank")
    _add(
        hass,
        "sensor.level",
        "Level",
        "71",
        "%",
        device="ESP tank",
        entity_category=EntityCategory.DIAGNOSTIC,
    )
    _add(hass, "sensor.warm", "Hall air", "21.4", "°C", "temperature", area="Hall")
    _add(hass, "lock.front", PRIVATE[0])
    _add(hass, "switch.siren", PRIVATE[1])
    _add(hass, "switch.garage", PRIVATE[2])
    _add(hass, "binary_sensor.hall", PRIVATE[3], kind="motion")
    _add(hass, "switch.sensing", PRIVATE[4])
    _add(hass, "binary_sensor.ana", PRIVATE[5])
    _add(hass, "sensor.ana", PRIVATE[6], "50", "%", "battery", platform="mobile_app")
    _add(hass, "switch.led", PRIVATE[7])
    for number, name in enumerate(PRIVATE[9:16]):
        _add(hass, f"switch.private_{number}", name)
    hidden_floor = fr.async_get(hass).async_create(PRIVATE[17])
    ar.async_get(hass).async_create(PRIVATE[16], floor_id=hidden_floor.floor_id)
    ar.async_get(hass).async_create("Guest room")
    ar.async_get(hass).async_create("Clock tower")
    _add(
        hass,
        "switch.hidden",
        PRIVATE[8],
        hidden_by=er.RegistryEntryHider.USER,
    )


@pytest.fixture
def paired(hass: HomeAssistant, server: FakeServer) -> MockConfigEntry:
    """Connected, and nothing is chosen."""
    made = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SERVER: server.address, "home_id": "h1", "token": "lfh_test"},
    )
    made.add_to_hass(hass)
    return made


ANSWERS: dict[str, Any] = {
    "Pump Relay Switch": {"kind": "WELL", "name": "Borehole pump", "room": "Yard"},
    "Relay 2": {"kind": "PUMP", "name": "see http://evil.example"},
    "Level": {"kind": "WATER", "name": "Water tank"},
    "Hall air": {"kind": "TEMPERATURE", "name": "Hall air", "room": "Yard"},
    "Never asked": {"kind": "WELL"},
}


async def _open(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    assert await hass.config_entries.async_setup(entry.entry_id)
    return await hass.config_entries.options.async_init(entry.entry_id)


async def _press(hass: HomeAssistant, form: dict[str, Any]) -> dict[str, Any]:
    """Press "Send and arrange", and wait as the page of Home Assistant does."""
    waiting = await _send(hass, form, {})
    assert waiting["type"] is FlowResultType.SHOW_PROGRESS
    assert waiting["progress_action"] == "asking"
    await hass.async_block_till_done()
    return await _send(hass, waiting, None)


async def test_it_is_offered_only_by_a_server_that_can(
    hass: HomeAssistant, server: FakeServer, paired: MockConfigEntry, borehole: None
) -> None:
    """One of before, or without an agent: the form is as it always was."""
    menu = await _open(hass, paired)
    assert menu["menu_options"] == ["propose", "choose"]
    await server.until("homeRequests")
    server.protocol = 4
    await server.drop()
    await server.until("homeRequests", 2)
    await hass.async_block_till_done()
    menu = await hass.config_entries.options.async_init(paired.entry_id)
    assert menu["menu_options"] == ["propose", "choose"]
    assert server.count("homeAsks") == 1
    # and with one that does not answer at all it does not wait for ever
    server.answers = {}
    paired.runtime_data.connection._went()  # noqa: SLF001
    menu = await hass.config_entries.options.async_init(paired.entry_id)
    assert menu["menu_options"] == ["propose", "choose"]


async def test_nothing_leaves_before_the_press(
    hass: HomeAssistant, server: FakeServer, paired: MockConfigEntry, borehole: None
) -> None:
    """Then names, once; no value, no id, nothing that is private."""
    server.answers = ANSWERS
    menu = await _open(hass, paired)
    assert menu["menu_options"] == ["propose", "ask", "choose"]
    form = await _send(hass, menu, {"next_step_id": "ask"})
    assert form["step_id"] == "ask"
    assert form["description_placeholders"] == {
        "server": server.address,
        "count": "4",
    }
    assert server.questions == []
    assert "Relay" not in "".join(server.received)

    await _press(hass, form)
    (question,) = server.questions
    assert {one["name"] for one in question["things"]} == {
        "Pump Relay Switch",
        "Relay 2",
        "Level",
        "Hall air",
    }
    assert set(question) == {"lang", "floors", "rooms", "things"}
    assert set(question["things"][0]) == {
        *("id", "name", "device", "domain", "deviceClass", "unit", "room", "role")
    }
    sent = "".join(server.received)
    # a room in which guests sleep is only a room; a clock is not a lock
    assert {"Guest room", "Clock tower"} <= {one["name"] for one in question["rooms"]}
    for private in (*PRIVATE, "switch.relay_1", "21.4", '"71"', "sensor.level"):
        assert private not in sent


async def test_from_the_press_to_the_page(
    hass: HomeAssistant, server: FakeServer, paired: MockConfigEntry, borehole: None
) -> None:
    """A filled in list; what is submitted of it goes with the chosen things."""
    server.answers = ANSWERS
    menu = await _open(hass, paired)
    form = await _press(hass, await _send(hass, menu, {"next_step_id": "ask"}))
    assert form["step_id"] == "arranged"
    assert not form["errors"]
    assert _listed(form) == [
        *("sensor.level", "switch.relay_1", "switch.relay_2", "sensor.warm")
    ]
    said = form["description_placeholders"]
    assert said["named_water"] == "Water tank, Borehole pump, Relay 2"
    assert (said["named_sun"], said["rooms"], said["temperatures"]) == ("–", "2", "1")
    assert paired.options == {}

    kept = ["switch.relay_1", "sensor.level", "sensor.warm"]
    done = await _send(hass, form, {CONF_ENTITIES: kept})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    yard = ar.async_get(hass).async_get_area_by_name("Yard")
    assert yard
    assert paired.options == {
        CONF_ENTITIES: kept,
        CONF_DECLINED: ["switch.relay_2"],
        CONF_HINTS: {
            "switch.relay_1": {
                **{"kind": "WELL", "name": "Borehole pump", "turned": False},
                **{"area": yard.id, "of": "Pump Relay Switch"},
            },
            "sensor.level": {
                **{"kind": "WATER", "name": "Water tank", "turned": False},
                **{"area": None, "of": "Level"},
            },
        },
    }

    await server.until("homeRequests", 2)
    await server.ask("SNAPSHOT", "s1")
    answer = await server.until("homeAnswer")
    pump, level, warm = answer["entities"]
    assert pump["hint"] == {"kind": "WELL", "name": "Borehole pump", "turned": False}
    assert (pump["name"], pump["areaId"]) == ("Pump Relay Switch", yard.id)
    assert level["hint"]["name"] == "Water tank"
    # where Home Assistant has it is where it is, and there is nothing to say
    assert "hint" not in warm
    assert {one["name"] for one in answer["areas"]} == {"Hall", "Yard"}

    # renamed and moved by the person since: that is better than any proposal
    hass.states.async_set("switch.relay_1", "on", {"friendly_name": "My pump"})
    hall = ar.async_get(hass).async_get_area_by_name("Hall")
    assert hall
    device = er.async_get(hass).async_get("switch.relay_1")
    assert device and device.device_id
    dr.async_get(hass).async_update_device(device.device_id, area_id=hall.id)
    await server.ask("SNAPSHOT", "s2")
    pump = (await server.until("homeAnswer", 2))["entities"][0]
    assert (pump["hint"]["name"], pump["areaId"]) == (None, hall.id)

    # telling keeps it, an empty choice forgets it
    menu = await hass.config_entries.options.async_init(paired.entry_id)
    assert menu["menu_options"] == ["choose", "ask", "tell"]
    form = await _send(hass, menu, {"next_step_id": "choose"})
    await _send(hass, form, {CONF_ENTITIES: ["sensor.level"]})
    assert list(paired.options[CONF_HINTS]) == ["sensor.level"]


async def test_a_server_of_before_gets_no_hints(
    hass: HomeAssistant, server: FakeServer, paired: MockConfigEntry, borehole: None
) -> None:
    """It would refuse the whole answer for a field that it does not know."""
    server.protocol = 4
    hass.config_entries.async_update_entry(
        paired,
        options={
            CONF_ENTITIES: ["switch.relay_1"],
            CONF_HINTS: {"switch.relay_1": {"kind": "WELL", "of": "x"}},
        },
    )
    assert await hass.config_entries.async_setup(paired.entry_id)
    await server.until("homeRequests")
    await server.ask("SNAPSHOT", "s1")
    (pump,) = (await server.until("homeAnswer"))["entities"]
    assert "hint" not in pump


@pytest.mark.parametrize(
    ("answers", "error"),
    [
        ("TODAY", "ask_today"),
        ("FAILED", "ask_failed"),
        ("DISCONNECTED", "ask_failed"),
        ({}, "ask_failed"),
        ({"Never asked": {"kind": "WELL"}}, "ask_failed"),
        ({"Relay 2": {"kind": "UNLOCK"}}, "ask_failed"),
    ],
)
async def test_without_an_answer_there_is_our_own_list(
    hass: HomeAssistant,
    server: FakeServer,
    paired: MockConfigEntry,
    borehole: None,
    answers: Any,
    error: str,
) -> None:
    """Never an empty form, and it says why."""
    server.answers = answers
    menu = await _open(hass, paired)
    form = await _press(hass, await _send(hass, menu, {"next_step_id": "ask"}))
    assert form["step_id"] == "by_rules"
    assert form["errors"] == {"base": error}
    assert "sensor.warm" in _listed(form)
    done = await _send(hass, form, {CONF_ENTITIES: ["sensor.warm"]})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_HINTS not in paired.options
    assert len(server.questions) == 1


async def test_it_does_not_wait_for_ever(
    hass: HomeAssistant,
    server: FakeServer,
    paired: MockConfigEntry,
    borehole: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Too long, or the connection went meanwhile: our own list, and no retry."""
    server.answers, server.thought = ANSWERS, asyncio.Event()
    monkeypatch.setattr(connection_module, "ASKED_WITHIN", 0.1)
    menu = await _open(hass, paired)
    form = await _press(hass, await _send(hass, menu, {"next_step_id": "ask"}))
    assert form["errors"] == {"base": "ask_failed"}

    monkeypatch.setattr(connection_module, "ASKED_WITHIN", 30)
    menu = await hass.config_entries.options.async_init(paired.entry_id)
    form = await _send(hass, menu, {"next_step_id": "ask"})
    waiting = await _send(hass, form, {})
    await server.until("homeAsks", 3)
    await server.drop()
    await hass.async_block_till_done()
    form = await _send(hass, waiting, None)
    assert form["errors"] == {"base": "ask_failed"}
    assert len(server.questions) == 2
    server.thought.set()


async def test_closing_the_window_ends_the_wait(
    hass: HomeAssistant, server: FakeServer, paired: MockConfigEntry, borehole: None
) -> None:
    """Nobody waits for the answer any more."""
    server.answers, server.thought = ANSWERS, asyncio.Event()
    menu = await _open(hass, paired)
    form = await _send(hass, menu, {"next_step_id": "ask"})
    waiting = await _send(hass, form, {})
    await server.until("homeAsks", 2)
    hass.config_entries.options.async_abort(waiting["flow_id"])
    server.thought.set()
    await hass.async_block_till_done()
    assert paired.options == {}


# --- the merge ---


def _answers(asked: ask.Asked, **kinds: str) -> list[dict[str, Any]]:
    numbers = {entity_id: number for number, entity_id in asked.things.items()}
    return [
        {"id": numbers[f"sensor.{one}"], "kind": kind, "name": None, "room": None}
        for one, kind in kinds.items()
    ]


async def test_what_home_assistant_says_wins(hass: HomeAssistant, big: Any) -> None:  # noqa: F811
    """The model fills the gaps, and does not move what is sure."""
    sun, _, *rest = big["energy_sources"]
    big["energy_sources"] = [{**sun, "stat_rate": "sensor.voltara_1_pv_power"}, *rest]
    asked = await ask.ask_about(hass)
    assert asked
    roles = {asked.things[one["id"]]: one["role"] for one in asked.question["things"]}
    assert roles["sensor.voltara_1_pv_power"] == "SOLAR"
    before = (await ask.propose(hass)).found
    assert before["sensor.voltara_1_load_power"] == "LOAD"
    said = await ask.arrange(
        hass,
        asked,
        _answers(
            asked,
            # the person said what this is, and that it is all of the sun
            voltara_1_pv_power="LOAD",
            voltara_2_pv_power="SOLAR",
            # nobody said this: the model knows better than our words
            voltara_2_load_power="LOAD",
            water_tank_level="WATER",
        ),
    )
    assert said
    found = said.proposal.found
    assert found["sensor.voltara_1_pv_power"] == "SOLAR"
    assert "sensor.voltara_2_pv_power" not in found
    assert "sensor.voltara_1_load_power" not in found
    assert found["sensor.voltara_2_load_power"] == "LOAD"
    assert found["sensor.water_tank_level"] == "WATER"
    assert said.hints["sensor.voltara_1_pv_power"]["kind"] is None
    assert said.hints["sensor.voltara_2_load_power"]["kind"] == "LOAD"
    # everything that it did not speak of is as our rules have it
    assert said.proposal.count("LIGHT", "HEAT", "CONTACT") == sum(
        kind in ("LIGHT", "HEAT", "CONTACT") for kind in before.values()
    )


async def test_a_large_home_asks_little(hass: HomeAssistant, big: Any) -> None:  # noqa: F811
    """Hundreds of cells, limits and settings are not worth a question."""
    for device in (
        *(Device(f"Plug {n}", "Office") for n in range(300)),
    ):
        number = device.name.removeprefix("Plug ")
        _add(hass, f"switch.plug_{number}", device.name, device=device.name)
        _add(
            hass,
            f"sensor.plug_{number}",
            f"{device.name} power",
            "3",
            "W",
            device=device.name,
        )
    asked = await ask.ask_about(hass)
    assert asked
    things = asked.question["things"]
    assert len(things) == MAX_ASKED
    size = len(json.dumps(asked.question, ensure_ascii=False).encode())
    assert size < MAX_ASKED_BYTES
    ids = set(asked.things.values())
    # all that matters is among them
    assert {"sensor.voltara_1_pv_power", "sensor.water_tank_level"} <= ids
    assert not [one for one in ids if "cell" in one or "register" in one]


def test_a_name_leads_nowhere() -> None:
    """The form draws markdown, the page text."""
    for name in (
        *("[a](b)", "http://x", "www.x", "a.com", "a@b", "<b>", "a\nb", "**a**"),
        *("", " ", "x" * 61, "a\u202eb"),
    ):
        assert not ask.is_plain(name)
    assert ask.is_plain("Помпа 2 (двор) 3.6 kW")
    assert ask.PARTS
    assert config_flow.ask is ask


@pytest.fixture
def two_inverters(hass: HomeAssistant) -> None:
    """The strings are measured, and "Total Power" is all that an inverter gives."""
    for n in (1, 2):
        for name, state in {
            "PV1 Power": "0",
            "PV2 Power": "0",
            "Total Power": "410",
            "Total Load Power": "1260",
            "Total Grid Power": "840",
            "Battery Power": "460",
        }.items():
            _add(
                hass,
                f"sensor.maker_{n}_{name.lower().replace(' ', '_')}",
                f"Maker-{n} {name}",
                state,
                "W",
                "power",
                device=f"Maker-{n}",
            )


async def test_what_an_inverter_gives_is_not_the_sun(
    hass: HomeAssistant, two_inverters: None
) -> None:
    """With it the sun would shine in the dark, out of the batteries."""
    asked = await ask.ask_about(hass)
    assert asked
    said = await ask.arrange(
        hass, asked, _answers(asked, maker_2_total_power="SOLAR", maker_1_battery_power="BATTERY")
    )
    assert said
    sun = [one for one, kind in said.proposal.found.items() if kind == "SOLAR"]
    # both halves of it, also when they say the same
    assert sun == [
        "sensor.maker_1_pv1_power",
        "sensor.maker_1_pv2_power",
        "sensor.maker_2_pv1_power",
        "sensor.maker_2_pv2_power",
    ]
    assert "sensor.maker_2_total_power" not in said.proposal.found
    # a word of the sun is enough for the model to be believed
    better = await ask.arrange(
        hass, asked, _answers(asked, maker_2_pv1_power="SOLAR")
    )
    assert better
    assert better.hints["sensor.maker_2_pv1_power"]["kind"] == "SOLAR"


@pytest.mark.parametrize(
    ("now", "watts", "is_sun"),
    [
        # the home of the tests is in California
        ("2027-01-02 20:00:00+00:00", "410", True),
        ("2027-01-02 08:00:00+00:00", "410", False),
        ("2027-01-02 08:00:00+00:00", "3", True),
        ("2027-01-02 20:00:00+00:00", "-1350", False),
    ],
)
async def test_nothing_gives_in_the_dark(
    hass: HomeAssistant, freezer: Any, now: str, watts: str, is_sun: bool
) -> None:
    """Where the panels are not measured, what it says tells it."""
    freezer.move_to(now)
    _add(hass, "sensor.roof", "Kraftwerk", watts, "W", "power")
    _add(hass, "sensor.home", "House load", "500", "W", "power")
    asked = await ask.ask_about(hass)
    assert asked
    said = await ask.arrange(hass, asked, _answers(asked, roof="SOLAR", home="LOAD"))
    assert said
    assert ("sensor.roof" in said.proposal.found) is is_sun


async def test_the_settings_of_a_heat_pump_heat_nothing(hass: HomeAssistant) -> None:
    """A floor that is switched on does."""
    _add(hass, "climate.pump", "Heat pump Zone 1", "heat", device="Heat pump")
    _add(hass, "switch.eco", "Heat pump heating ECO mode", device="Heat pump")
    _add(hass, "switch.floor", "Floor heating socket", device="Floor")
    rules = await ask.propose(hass)
    assert {one for one, kind in rules.found.items() if kind == "HEAT"} == {
        "climate.pump",
        "switch.floor",
    }
    asked = await ask.ask_about(hass)
    assert asked
    numbers = {one: number for number, one in asked.things.items()}
    said = await ask.arrange(
        hass,
        asked,
        [
            {"id": numbers[one], "kind": "HEAT", "name": None, "room": None}
            for one in ("switch.eco", "switch.floor")
        ],
    )
    assert said
    assert "switch.eco" not in said.proposal.found
    assert said.proposal.found["switch.floor"] == "HEAT"


async def test_a_pump_that_measures_the_flow_gives_the_home(hass: HomeAssistant) -> None:
    """Beside a tank any other pump fills it."""
    _add(hass, "sensor.tank", "Tank volume", "315", "L", "volume_storage")
    for entity_id, name, state, unit, device in (
        ("sensor.mini_status", "Mini Pump status", "Standby", None, "Mini"),
        ("sensor.mini_flow", "Mini Flow", "0", "L/min", "Mini"),
        ("sensor.esp_status", "Controller Pump Status", "Stopped", None, "ESP"),
    ):
        _add(hass, entity_id, name, state, unit, device=device)
    found = (await ask.propose(hass)).found
    assert found["sensor.mini_status"] == "PUMP"
    assert found["sensor.esp_status"] == "WELL"
