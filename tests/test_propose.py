"""What is proposed in a home, and what never is."""

import json
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lambforge_home.const import (
    CONF_ADD,
    CONF_CODE,
    CONF_DECLINED,
    CONF_ENTITIES,
    CONF_SERVER,
    DOMAIN,
    MAX_PROPOSED,
)
from custom_components.lambforge_home.propose import (
    battery_levels,
    live,
    of_day,
    propose,
    tanks,
    thing,
    water,
)
from custom_components.lambforge_home.shown import may_be_shown
from custom_components.lambforge_home.words import (
    Place,
    object_kind,
    says_it_grows,
    words_of,
)
from homeassistant.config_entries import FlowType
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar

from .big_home import ROOMS, furnish, machines
from .conftest import CODE, FakeServer

NAMES = json.loads((Path(__file__).parent / "names.json").read_text())
OBJECTS = json.loads((Path(__file__).parent / "objects.json").read_text())


@pytest.mark.parametrize("case", NAMES, ids=[case["about"] for case in NAMES])
def test_names_mean_the_same_as_on_the_page(case: dict[str, Any]) -> None:
    """The page reads the same file (`arrange.spec.ts`)."""
    things = [
        thing(f"sensor.n{at}", name, str(state), unit, kind=kind, role=role)
        for at, (name, state, unit, kind, role) in enumerate(case["things"])
    ]
    found = [
        *(
            (kind, one)
            for kind in ("SOLAR", "BATTERY")
            for one in live(kind, things) or of_day(kind, things)
        ),
        *(("BATTERY_LEVEL", one) for one in battery_levels(things)),
        *(
            (kind, one)
            for kind in ("GRID", "LOAD")
            for one in live(kind, things) or of_day(kind, things)
        ),
        *(("WATER", one) for one in water(things)),
    ]
    assert [f"{kind}: {one.name}" for kind, one in found] == case["found"]


@pytest.mark.parametrize("case", OBJECTS, ids=[case["about"] for case in OBJECTS])
def test_objects_mean_the_same_as_on_the_page(case: dict[str, Any]) -> None:
    """The page reads this one too."""
    things = [
        thing(f"{domain}.n{at}", name, state, unit, kind=kind)
        for at, (name, domain, state, unit, kind, _) in enumerate(case["things"])
    ]
    room = words_of(case["room"])
    place = Place(
        tuple(room),
        says_it_grows(room) or any(says_it_grows(one.words) for one in things),
        bool(tanks(things)),
    )
    whole = water(things)
    found = {
        one.name: "WATER"
        if one in whole
        else object_kind(one.words, one.domain, one.unit, one.kind, place)
        for one in things
    }
    assert found == {name: kind for name, *_, kind in case["things"]}


@pytest.fixture
def big(hass: HomeAssistant) -> Any:
    """The invented large home, with its Energy settings."""
    owner = MockConfigEntry(domain="invented")
    owner.add_to_hass(hass)
    settings = furnish(hass, owner)
    hass.config.components.add("energy")

    async def manager(_hass: HomeAssistant) -> Any:
        return SimpleNamespace(data=settings)

    with patch("homeassistant.components.energy.data.async_get_manager", manager):
        yield settings


PROPOSED = {
    "SOLAR": [
        "sensor.voltara_1_pv_power",
        "sensor.voltara_2_pv_power",
        "sensor.voltara_1_pv_energy_total",
        "sensor.voltara_2_pv_energy_total",
    ],
    "BATTERY": [
        "sensor.voltara_1_battery_power",
        "sensor.voltara_2_battery_power",
        "sensor.voltara_pack_1_soc",
        "sensor.voltara_pack_2_soc",
        "sensor.voltara_pack_3_soc",
        "sensor.voltara_pack_4_soc",
    ],
    "GRID": [
        "sensor.voltara_1_grid_power",
        "sensor.voltara_2_grid_power",
        "sensor.voltara_1_grid_import_total",
        "sensor.voltara_2_grid_import_total",
    ],
    "LOAD": ["sensor.voltara_1_load_power", "sensor.voltara_2_load_power"],
    "WATER": ["sensor.water_tank_level"],
    "TEMPERATURE": [
        "sensor.bathroom_sensor_temperature",
        "sensor.bedroom_sensor_temperature",
        "sensor.cellar_sensor_temperature",
        "sensor.hall_thermometer_temperature",
        "sensor.kids_room_air_conditioner_inside_temperature",
        "sensor.kitchen_sensor_temperature",
        "sensor.living_room_sensor_temperature",
        "sensor.office_air_conditioner_inside_temperature",
    ],
    "HEAT": [
        "climate.heat_pump",
        "climate.kids_room_air_conditioner",
        "climate.living_room_air_conditioner",
        "climate.office_air_conditioner",
        "water_heater.heat_pump_hot_water",
    ],
    "LIGHT": [
        "light.bathroom_ceiling",
        "light.bedroom_ceiling",
        "light.hall_ceiling",
        "light.kitchen_ceiling",
        "light.living_room_lamps_all",
        "light.office_ceiling",
    ],
    "HUMIDITY": [
        "sensor.bathroom_sensor_humidity",
        "sensor.bedroom_sensor_humidity",
        "sensor.cellar_sensor_humidity",
        "sensor.kitchen_sensor_humidity",
        "sensor.living_room_sensor_humidity",
    ],
    "CONTACT": ["binary_sensor.bathroom_window", "binary_sensor.front_door"],
}


async def test_a_large_home_comes_out_short_and_right(
    hass: HomeAssistant, big: dict[str, Any]
) -> None:
    """Of some four hundred things the ones a person wants to see."""
    assert len(hass.states.async_all()) > 350
    proposal = await propose(hass)
    found: dict[str, list[str]] = {}
    for one, kind in proposal.found.items():
        found.setdefault(kind, []).append(one)
    assert {kind: sorted(ids) for kind, ids in found.items()} == {
        kind: sorted(ids) for kind, ids in PROPOSED.items()
    }
    assert len(proposal.found) < MAX_PROPOSED
    assert proposal.count_rooms() == len(ROOMS)
    assert all(may_be_shown(hass, one) for one in proposal.found)
    # the sun first, the doors last
    kinds = list(proposal.found.values())
    assert kinds[0] == "SOLAR"
    assert kinds[-1] == "CONTACT"


async def test_what_the_person_said_comes_first(
    hass: HomeAssistant, big: dict[str, Any]
) -> None:
    """The room's own thermometer, and a source that is a detail of a device."""
    areas = ar.async_get(hass)
    kitchen = areas.async_get_area_by_name("Kitchen")
    areas.async_update(
        kitchen.id, temperature_entity_id="sensor.heat_pump_flow_temperature"
    )
    big["energy_sources"].append(
        {"type": "water", "stat_energy_from": "sensor.voltara_1_register_3"}
    )
    # an id of a statistic, and things that are not there
    big["energy_sources"] += [
        {"type": "solar", "stat_energy_from": "x:sun", "stat_rate": "sensor.gone"},
        {"type": "gas", "stat_energy_from": "sensor.voltara_1_status"},
    ]
    found = (await propose(hass)).found
    assert found["sensor.heat_pump_flow_temperature"] == "TEMPERATURE"
    assert "sensor.kitchen_sensor_temperature" not in found
    assert found["sensor.voltara_1_register_3"] == "WATER"
    assert "sensor.voltara_1_status" not in found


async def test_the_power_of_the_energy_settings_is_enough(
    hass: HomeAssistant, big: dict[str, Any]
) -> None:
    """Who said where the power is, is not asked to guess by names."""
    for source in big["energy_sources"]:
        if source["type"] == "solar":
            source["stat_rate"] = source["stat_energy_from"].replace(
                "pv_energy_total", "pv1_power"
            )
    found = (await propose(hass)).found
    assert found["sensor.voltara_1_pv1_power"] == "SOLAR"
    assert "sensor.voltara_1_pv_power" not in found


async def test_a_home_without_energy_settings(
    hass: HomeAssistant, big: dict[str, Any]
) -> None:
    """Names alone find the same power, and no counters."""
    big["energy_sources"].clear()
    found = (await propose(hass)).found
    assert found["sensor.voltara_2_pv_power"] == "SOLAR"
    assert found["sensor.voltara_pack_4_soc"] == "BATTERY"
    assert not [one for one in found if "energy" in one or one.endswith("_total")]


async def test_the_machines_of_a_home(hass: HomeAssistant) -> None:
    """A well, a grow box, a washing machine: by what their makers call them."""
    owner = MockConfigEntry(domain="invented")
    owner.add_to_hass(hass)
    furnish(hass, owner, machines())
    proposal = await propose(hass)
    found: dict[str, list[str]] = {}
    for one, kind in proposal.found.items():
        found.setdefault(kind, []).append(one)
    assert found == {
        # the only level of the tank, although the device calls it a detail
        "WATER": [
            "sensor.level_meter_liquid_volume",
            "sensor.level_meter_liquid_level",
            "sensor.pressure_pump_flow",
        ],
        "WELL": [
            "switch.well_controller_pump_relay_switch",
            "sensor.well_controller_pump_status",
            "binary_sensor.well_controller_pressostat_low_pressure",
        ],
        "TEMPERATURE": ["sensor.box_temperature"],
        "HEAT": ["switch.outdoor_floor_heating"],
        "GROW_LAMP": ["switch.box_hps_lamp_switch"],
        "GROW_FAN": ["switch.box_box_fan_switch", "switch.box_internal_fan_switch"],
        "GROW_PUMP": ["switch.box_water_pump"],
        "GROW": ["switch.box_heating_unit"],
        "WASHER": [
            "sensor.washing_machine_wash_cycle_status",
            "sensor.washing_machine_remaining_time",
        ],
        "PRINTER": ["sensor.printer_print_progress", "sensor.printer_print_status"],
        "LIGHT": ["light.desk_lamp"],
        # not the one that is a light already
        "LAMP": ["switch.island_lighting", "switch.hall"],
        "HUMIDITY": ["sensor.box_humidity"],
    }


async def _options(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    """Open Configure, and go on to the list when something is chosen."""
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    if menu["step_id"] == "init":
        return menu
    return await _send(hass, menu, {"next_step_id": "choose"})


async def _send(hass: HomeAssistant, flow: dict[str, Any], data: Any) -> dict[str, Any]:
    return await hass.config_entries.options.async_configure(flow["flow_id"], data)


def _listed(form: dict[str, Any]) -> list[str]:
    """What the list is filled in with."""
    (field,) = (key for key in form["data_schema"].schema if key == CONF_ENTITIES)
    return field.description["suggested_value"]


async def test_from_the_code_to_a_choice(
    hass: HomeAssistant, server: FakeServer, big: dict[str, Any]
) -> None:
    """One window: the code, "Propose for me", a look, and it is there."""
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {CONF_CODE: CODE, CONF_SERVER: server.address}
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    kind, flow_id = done["next_flow"]
    assert kind is FlowType.OPTIONS_FLOW
    menu = hass.config_entries.options.async_get(flow_id)
    assert menu["step_id"] == "init"
    asked = await _send(hass, menu, {"next_step_id": "propose"})
    entry = hass.config_entries.async_entries(DOMAIN)[0]

    # only the form knows of it: nothing is kept, and nothing has left
    assert len(_listed(asked)) == sum(map(len, PROPOSED.values()))
    said = asked["description_placeholders"]
    assert said["server"] == server.address
    assert (said["rooms"], said["lights"], said["left"]) == ("9", "6", "0")
    assert entry.options == {}
    await server.until("homeRequests")
    await server.ask("SNAPSHOT", "before")
    assert (await server.until("homeAnswer"))["entities"] == []
    assert "voltara" not in "".join(server.received).lower()

    kept = [one for one in _listed(asked) if one != "light.office_ceiling"]
    saved = await _send(hass, asked, {CONF_ENTITIES: kept})
    assert saved["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {
        CONF_ENTITIES: kept,
        CONF_DECLINED: ["light.office_ceiling"],
    }
    await server.until("homeRequests", 2)
    await server.ask("SNAPSHOT", "after")
    answer = await server.until("homeAnswer", 2)
    assert [one["id"] for one in answer["entities"]] == kept
    # not even the name of the one that was taken out
    assert "office_ceiling" not in "".join(server.received)


async def test_adding_what_is_new_to_a_choice(
    hass: HomeAssistant, server: FakeServer, big: dict[str, Any]
) -> None:
    """Only when asked, with what was chosen, without what was taken out."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SERVER: server.address, "home_id": "h1", "token": "lfh_test"},
        options={
            CONF_ENTITIES: [
                "sensor.router_cpu_temperature",
                "light.living_room_lamps_left_lamp",
                "switch.office_air_conditioner_display_light",
            ],
            CONF_DECLINED: ["sensor.water_tank_level"],
        },
    )
    entry.add_to_hass(hass)
    form = await _options(hass, entry)
    assert form["step_id"] == "choose"
    chosen = _listed(form)
    assert chosen == entry.options[CONF_ENTITIES]

    # one is taken out in the same go: it is not put back either
    chosen = [one for one in chosen if not one.startswith("switch")]
    more = await _send(hass, form, {CONF_ENTITIES: chosen, CONF_ADD: True})
    assert more["step_id"] == "more"
    listed = _listed(more)
    assert listed[:2] == chosen
    assert "sensor.voltara_1_pv_power" in listed
    for not_again in (
        "sensor.water_tank_level",
        "switch.office_air_conditioner_display_light",
        # the office has a temperature, the lamps were chosen one by one
        "sensor.office_air_conditioner_inside_temperature",
        "light.living_room_lamps_all",
    ):
        assert not_again not in listed
    assert entry.options[CONF_DECLINED] == ["sensor.water_tank_level"]

    bad = await _send(hass, more, {CONF_ENTITIES: ["cover.car_gate"]})
    assert bad["errors"] == {CONF_ENTITIES: "left_out"}
    assert bad["description_placeholders"]["entities"] == "cover.car_gate"
    assert bad["description_placeholders"]["sun"] == "4"
    await _send(hass, more, {CONF_ENTITIES: listed})
    assert entry.options[CONF_ENTITIES] == listed

    # everything that fits is there or was refused: nothing to add
    again = await _options(hass, entry)
    assert CONF_ADD not in again["data_schema"].schema
    # an empty choice starts from the beginning
    await _send(hass, again, {})
    assert entry.options == {CONF_ENTITIES: []}
    assert (await _options(hass, entry))["type"] is FlowResultType.MENU


async def test_a_long_proposal_is_cut(
    hass: HomeAssistant, server: FakeServer, big: dict[str, Any]
) -> None:
    """The most useful stay, every room has some, and the form says the rest."""
    from .big_home import Device

    lamps = [
        Device(f"{room} spot {at}", room).has("light", "", "on")
        for room in ROOMS
        for at in range(10)
    ]
    owner = hass.config_entries.async_entries("invented")[0]
    with patch("tests.big_home.devices", return_value=lamps):
        furnish(hass, owner)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SERVER: server.address, "home_id": "h1", "token": "lfh_test"},
    )
    entry.add_to_hass(hass)
    form = await _send(
        hass, await _options(hass, entry), {"next_step_id": "propose"}
    )
    listed = _listed(form)
    assert len(listed) == MAX_PROPOSED
    everything = sum(map(len, PROPOSED.values())) + len(lamps)
    assert form["description_placeholders"]["left"] == str(everything - MAX_PROPOSED)
    assert "sensor.water_tank_level" in listed
    assert all(f"light.{room.lower().replace(' ', '_')}_spot_0" in listed for room in ROOMS)


def _inverters(hass: HomeAssistant, answer: bool, *without: str) -> None:
    """Both of them, as they are in the first minute of Home Assistant."""
    for state in hass.states.async_all("sensor"):
        if re.match(r"sensor\.voltara_[12]_", state.entity_id):
            quiet = not answer and state.entity_id not in without
            hass.states.async_set(
                state.entity_id, "unavailable" if quiet else "1500", state.attributes
            )


async def test_what_does_not_answer_yet_is_said(
    hass: HomeAssistant, server: FakeServer, big: dict[str, Any]
) -> None:
    """Right after a start: no sun and no grid, and the form says so."""
    _inverters(hass, answer=False)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SERVER: server.address, "home_id": "h1", "token": "lfh_test"},
    )
    entry.add_to_hass(hass)
    form = await _send(hass, await _options(hass, entry), {"next_step_id": "propose"})
    assert form["step_id"] == "propose"
    assert form["description_placeholders"]["sun"] == "0"
    assert form["errors"] == {"base": "silent"}
    # of each inverter: three counters, and the power of four
    assert form["description_placeholders"]["silent"] == "14"
    listed = _listed(form)
    assert not [one for one in listed if re.match(r"sensor\.voltara_[12]_", one)]
    # the sentence stops nothing
    done = await _send(hass, form, {CONF_ENTITIES: listed})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    # still nothing: said again, and nothing is offered
    again = await _options(hass, entry)
    assert again["errors"] == {"base": "silent"}
    assert CONF_ADD not in again["data_schema"].schema

    # all but one, and then all of them
    last = "sensor.voltara_2_pv_energy_total"
    _inverters(hass, answer=True)
    hass.states.async_set(last, "unknown", hass.states.get(last).attributes)
    some = await _options(hass, entry)
    assert some["errors"] == {"base": "silent_one"}
    _inverters(hass, answer=True)
    form = await _options(hass, entry)
    assert form["errors"] == {}
    assert form["description_placeholders"]["new"] == "12"
    more = await _send(hass, form, {CONF_ENTITIES: listed, CONF_ADD: True})
    assert more["description_placeholders"]["sun"] == "4"
    assert "sensor.voltara_1_pv_power" in _listed(more)


async def test_only_the_energy_settings_are_waited_for(
    hass: HomeAssistant, big: dict[str, Any]
) -> None:
    """A lamp without power is not news, nor one string of a whole that speaks."""
    for one in ("light.hall_ceiling", "sensor.voltara_1_pv1_power"):
        hass.states.async_set(one, "unavailable", hass.states.get(one).attributes)
    assert (await propose(hass)).silent == frozenset()
    _inverters(hass, answer=False)
    big["energy_sources"].clear()
    assert (await propose(hass)).silent == frozenset()


async def test_an_empty_home(hass: HomeAssistant, server: FakeServer) -> None:
    """Nothing to propose: it says so, and the person picks."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SERVER: server.address, "home_id": "h1", "token": "lfh_test"},
    )
    entry.add_to_hass(hass)
    form = await _send(
        hass, await _options(hass, entry), {"next_step_id": "propose"}
    )
    assert (form["step_id"], form["errors"]) == ("choose", {"base": "nothing_found"})
