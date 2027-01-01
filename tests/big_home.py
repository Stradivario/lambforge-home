"""An invented large home, as real ones are: most of it is of no interest.

Two hybrid inverters of an invented maker with about a hundred things each, four
batteries with their cells, a heat pump, air conditioners, a washing machine, a
tank in per cent, nine rooms of which three are on a floor, and Energy settings
that know only the energy of the day.
"""

from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

MAKER = "Voltara"
FLOORS = {"Ground floor": 0, "First floor": 1}
ROOMS = {
    "Living room": "Ground floor",
    "Kitchen": "Ground floor",
    "Bedroom": "First floor",
    "Kids room": None,
    "Office": None,
    "Bathroom": None,
    "Hall": None,
    "Utility room": None,
    "Cellar": None,
}
DIAGNOSTIC = EntityCategory.DIAGNOSTIC
CONFIG = EntityCategory.CONFIG

KIND = {
    "W": "power",
    "kWh": "energy",
    "V": "voltage",
    "A": "current",
    "°C": "temperature",
    "Hz": "frequency",
    "dBm": "signal_strength",
}


@dataclass
class Device:
    """One machine, with its things."""

    name: str
    room: str | None = None
    maker: str | None = None
    via: str | None = None
    platform: str = "invented"
    # (domain, name, state, unit or None, more)
    things: list[tuple[str, str, Any, str | None, dict[str, Any]]] = field(
        default_factory=list
    )

    def has(
        self, domain: str, name: str, state: Any, unit: str | None = None, **more: Any
    ) -> Device:
        """Add a thing."""
        self.things.append((domain, name, state, unit, more))
        return self

    def measures(self, unit: str, **more: Any) -> Device:
        """Add sensors of one unit: the name, with `_` for a space."""
        for name, state in more.items():
            self.has("sensor", name.replace("_", " "), state, unit)
        return self


def _inverter(n: int, sun: int, battery: int, grid: int, load: int) -> Device:
    made = Device(f"{MAKER} {n}", "Utility room", MAKER)
    for string in range(1, 5):
        made.measures(
            "W", **{f"PV{string}_power": sun // 4}
        ).measures("V", **{f"PV{string}_voltage": 380}).measures(
            "A", **{f"PV{string}_current": 2}
        )
    for phase in (1, 2, 3):
        for what, watts in (("Grid", grid), ("Load", load), ("Output", load)):
            made.measures("W", **{f"{what}_L{phase}_power": watts // 3})
            made.measures("V", **{f"{what}_L{phase}_voltage": 231})
            made.measures("A", **{f"{what}_L{phase}_current": 1.4})
    made.measures(
        "W",
        PV_power=sun,
        Battery_power=battery,
        Grid_power=grid,
        Load_power=load,
        Max_charge_power=5000,
        Peak_PV_power_today=4100,
        Rated_power=6000,
    ).measures(
        "kWh",
        PV_energy_today=11.5 + n,
        PV_energy_total=8123,
        Grid_import_today=2.5,
        Grid_import_total=3121,
        Grid_export_today=4.5,
        Grid_export_total=5121,
        Battery_charge_today=6.5,
        Battery_discharge_today=5.5,
        Battery_discharge_total=2212,
        Load_energy_today=14.5,
        PV_forecast_tomorrow=21,
    ).measures(
        "°C", Temperature=44, Radiator_temperature=47, Battery_temperature=21
    ).measures("V", Battery_voltage=52, Bus_voltage=390).measures(
        "A", Battery_current=8
    ).measures("Hz", Grid_frequency=50, Output_frequency=50)
    made.has("sensor", "Battery SOC", 68, "%", kind="battery")
    made.has("sensor", "Battery SOH", 99, "%")
    made.has("sensor", "Status", "running")
    made.has("sensor", "Signal strength", -61, "dBm", category=DIAGNOSTIC)
    made.has("sensor", "Firmware", "4.2.1", category=DIAGNOSTIC)
    made.has("update", "Firmware", "off")
    made.has("button", "Restart", "unknown")
    for at in range(1, 13):
        made.has("number", f"Time slot {at} power", 3000, "W", category=CONFIG)
        made.has("switch", f"Time slot {at} charge", "off", category=CONFIG)
        made.has("sensor", f"Register {at}", at, category=DIAGNOSTIC)
    made.has("select", "Work mode", "Self use", category=CONFIG)
    return made


def _pack(n: int, level: int) -> Device:
    made = Device(f"{MAKER} pack {n}", "Utility room", MAKER, via=f"{MAKER} 1")
    made.has("sensor", "SOC", level, "%", kind="battery")
    made.has("sensor", "SOH", 98, "%")
    made.measures("W", Power=300).measures("V", Voltage=52.1).measures(
        "°C", Temperature=20, Highest_cell_temperature=21
    )
    for cell in range(1, 17):
        made.measures("V", **{f"Cell_{cell}_voltage": 3.31})
    made.has("sensor", "Cell 1 SOC", level, "%", kind="battery")
    return made


def _air(room: str, warm: float, damp: int) -> Device:
    """A small sensor on a wall."""
    return (
        Device(f"{room} sensor", room)
        .has("sensor", "Temperature", warm, "°C")
        .has("sensor", "Humidity", damp, "%", kind="humidity")
        .has("sensor", "Battery", 81, "%", kind="battery", category=DIAGNOSTIC)
        .has("sensor", "Link quality", 120, "lqi", category=DIAGNOSTIC)
    )


def _cooler(room: str, warm: float) -> Device:
    return (
        Device(f"{room} air conditioner", room)
        .has("climate", "", "cool")
        .measures(
            "°C", Inside_temperature=warm, Outside_temperature=31, Coil_temperature=9
        )
        .measures("W", Compressor_power=420)
        .has("switch", "Display light", "on")
        .has("light", "Display", "on")
    )


def devices() -> list[Device]:
    """Everything in the home."""
    return [
        # 5400 W from the sun, 1200 into the batteries, 600 into the grid
        _inverter(1, sun=3200, battery=-700, grid=-360, load=2140),
        _inverter(2, sun=2200, battery=-500, grid=-240, load=1460),
        *(_pack(n, level) for n, level in ((1, 62), (2, 66), (3, 70), (4, 74))),
        Device("Heat pump", "Cellar", "Warmth")
        .has("climate", "", "heat")
        .has("water_heater", "Hot water", "eco")
        .measures("°C", Flow_temperature=38, Return_temperature=33, Outdoor=4)
        .measures("W", Power=900)
        .measures("kWh", Energy_today=9),
        _cooler("Living room", 23.1),
        _cooler("Office", 22.4),
        _cooler("Kids room", 21.9),
        Device("Washing machine", "Utility room", "Suds")
        .measures("W", Power=410)
        .measures("kWh", Energy_today=0.7)
        .measures("°C", Water_temperature=40)
        .has("binary_sensor", "Door", "off", kind="door")
        .has("select", "Programme", "Cotton"),
        Device("Water tank", "Cellar").has("sensor", "Level", 80, "%"),
        *(
            _air(room, warm, damp)
            for room, warm, damp in (
                ("Living room", 22.4, 46),
                ("Kitchen", 21.1, 51),
                ("Bedroom", 19.6, 48),
                ("Bathroom", 23.5, 63),
                ("Cellar", 12.3, 70),
            )
        ),
        Device("Hall thermometer", "Hall").measures("°C", Temperature=18.9),
        Device("Living room lamps", "Living room")
        .has("light", "Left lamp", "on")
        .has("light", "Right lamp", "off")
        .has(
            "light",
            "All",
            "on",
            of=["light.living_room_lamps_left_lamp", "light.living_room_lamps_right_lamp"],
        ),
        Device("All the lights", "Hall").has(
            "light",
            "",
            "on",
            of=["light.living_room_lamps_left_lamp", "light.kitchen_ceiling"],
        ),
        *(
            Device(f"{room} ceiling", room).has("light", "", "off")
            for room in ("Kitchen", "Bedroom", "Bathroom", "Hall", "Office")
        ),
        Device("Hidden lamp", "Hall").has("light", "", "on", hidden=True),
        Device("Broken lamp", "Hall").has("light", "", "unavailable"),
        Device("Bathroom window", "Bathroom").has("binary_sensor", "", "off", kind="window"),
        Device("Front door", "Hall")
        .has("binary_sensor", "", "off", kind="door")
        .has("lock", "Lock", "locked"),
        Device("Car gate", "Hall").has("cover", "", "closed", kind="garage"),
        Device("Hall eye", "Hall")
        .has("binary_sensor", "Motion", "on", kind="motion")
        .has("binary_sensor", "Presence", "on", kind="occupancy"),
        Device("Ana's phone", platform="mobile_app")
        .has("sensor", "Battery level", 41, "%", kind="battery")
        .has("sensor", "Geocoded location", "Somewhere 1"),
        Device("Router", "Office")
        .measures("°C", CPU_temperature=61)
        .has("sensor", "Connected people", 3),
    ]


def machines() -> list[Device]:
    """A well with its tank, a grow box and machines, as their makers name them."""
    return [
        Device("Well controller", "Basement")
        .has("switch", "Pump Relay Switch", "on")
        .has("sensor", "Pump Status", "running", kind="enum", category=DIAGNOSTIC)
        .has("binary_sensor", "Pressostat Low Pressure", "off", category=DIAGNOSTIC)
        .has("sensor", "Last Run Duration", 12, "min")
        .has("number", "Run limit", 30, "min", category=CONFIG),
        Device("Level meter", "Basement")
        .has("sensor", "Liquid level", 64, "%", category=DIAGNOSTIC)
        .has("sensor", "Liquid volume", 3200, "L", category=DIAGNOSTIC),
        Device("Pressure pump", "Basement")
        .has("sensor", "Flow", 0, "L/min", kind="volume_flow_rate")
        .has("sensor", "Firmware status", "ok", category=DIAGNOSTIC),
        Device("Box", "Floor 0")
        .has("switch", "HPS Lamp Switch", "on")
        .has("switch", "Box Fan Switch", "on")
        .has("switch", "Internal Fan Switch", "off")
        .has("switch", "Water Pump", "off")
        .has("switch", "Heating Unit", "off")
        .has("switch", "LED", "on", category=CONFIG)
        .measures("°C", Temperature=26.1)
        .has("sensor", "Humidity", 55, "%", kind="humidity"),
        Device("Washing machine", "Laundry")
        .has("sensor", "Wash cycle status", "rinse", kind="enum")
        .has("sensor", "Remaining time", 24, "min", kind="duration")
        .has("switch", "Child lock", "off"),
        Device("Printer", "Studio")
        .has("sensor", "Print progress", 40, "%")
        .has("sensor", "Print status", "printing"),
        Device("Island lighting", "Kitchen").has("switch", "", "on"),
        Device("Hall", "Hall").has("switch", "", "off"),
        Device("Desk lamp", "Studio").has("light", "", "on").has("switch", "", "on"),
        Device("Outdoor floor heating").has("switch", "", "off"),
        Device("Television", "Studio").has("switch", "", "on", kind="outlet"),
    ]


def furnish(
    hass: HomeAssistant, owner: ConfigEntry, made: list[Device] | None = None
) -> dict[str, Any]:
    """Put it all in the home; the Energy settings that go with it are returned."""
    made = made or devices()
    floors, areas = fr.async_get(hass), ar.async_get(hass)
    for name, level in FLOORS.items():
        if not floors.async_get_floor_by_name(name):
            floors.async_create(name, level=level)
    room_of: dict[str | None, str | None] = {None: None}
    rooms = {one.room: None for one in made if one.room} | ROOMS
    for name, floor in rooms.items():
        on = floors.async_get_floor_by_name(floor) if floor else None
        room = areas.async_get_area_by_name(name) or areas.async_create(
            name, floor_id=on.floor_id if on else None
        )
        room_of[name] = room.id

    ids: dict[str | None, str] = {}
    entities = er.async_get(hass)
    for one in made:
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=owner.entry_id,
            identifiers={("invented", one.name)},
            name=one.name,
            manufacturer=one.maker,
        )
        ids[one.name] = device.id
        dr.async_get(hass).async_update_device(
            device.id, area_id=room_of[one.room], via_device_id=ids.get(one.via)
        )
        for domain, name, state, unit, more in one.things:
            full = f"{one.name} {name}".strip()
            entry = entities.async_get_or_create(
                domain,
                one.platform,
                f"{one.name} {domain} {name}",
                device_id=device.id,
                config_entry=owner,
                suggested_object_id=full.replace("'", ""),
                entity_category=more.get("category"),
                hidden_by=er.RegistryEntryHider.USER if more.get("hidden") else None,
            )
            said = {
                "friendly_name": full,
                "unit_of_measurement": unit,
                "device_class": more.get("kind") or KIND.get(unit or ""),
                "entity_id": more.get("of"),
            }
            hass.states.async_set(
                entry.entity_id,
                str(state),
                {key: value for key, value in said.items() if value is not None},
            )

    def source(n: int, kind: str, **fields: str) -> dict[str, Any]:
        return {
            "type": kind,
            **{key: f"sensor.voltara_{n}_{name}" for key, name in fields.items()},
        }

    return {
        "energy_sources": [
            source(n, kind, **fields)
            for n in (1, 2)
            for kind, fields in {
                "solar": {"stat_energy_from": "pv_energy_total"},
                "grid": {
                    "stat_energy_from": "grid_import_total",
                    "stat_energy_to": "grid_export_total",
                },
                "battery": {
                    "stat_energy_from": "battery_discharge_total",
                    "stat_energy_to": "battery_charge_today",
                },
            }.items()
        ]
    }
