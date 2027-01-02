"""What the names of things say, in English and Bulgarian.

A name proves nothing, so it is used only to propose: the person sees it in the
list and confirms. The page reads names by the same words when it proposes how
the house looks; `tests/names.json` holds both to the same answers.
"""

from collections.abc import Callable
from dataclasses import dataclass
import re

type Is = Callable[[str], bool]


def _words(whole: str = "", begins: str = "") -> Is:
    """Whole words, and the beginnings of words (Bulgarian bends its endings)."""
    every = frozenset(whole.split())
    starts = tuple(begins.split())
    return lambda word: word in every or (bool(starts) and word.startswith(starts))


def words_of(name: str) -> list[str]:
    """"Inverter 1 PV1 power" -> inverter, 1, pv, 1, power."""
    apart = re.sub(r"([^\W\d_])(\d)", r"\1 \2", name.lower())
    return re.findall(r"[^\W_]+", apart)


def _is_number(word: str) -> bool:
    return word.isdecimal()


KINDS: dict[str, Is] = {
    "SOLAR": _words(
        "pv mppt sun string стринг",
        "solar photovolt panel солар фотоволт слънц слънч панел",
    ),
    "BATTERY": _words(
        "battery batteries batt bat bms akku accumulator powerwall bess soc",
        "батери акумулатор",
    ),
    "GRID": _words("grid mains utility", "мреж електромреж"),
    "LOAD": _words("load loads consumption usage", "товар консум потребл"),
    "WATER": _words(
        "water tank cistern well liquid reservoir",
        "резервоар вода водн водата водосъдърж цистерн бидон кладен течност",
    ),
}
_HOUSE = _words("house home household", "дом къщ")
_LOAD_ITSELF = _words("load loads", "товар")
# not what is now: a limit, a forecast, how worn a battery is, one cell of it
_NOT_NOW = _words(
    "limit max min maximum minimum rated nominal setpoint target forecast "
    "estimated estimate predicted expected peak average avg reserve cutoff "
    "cut soh health factor loss losses available tomorrow yesterday month "
    "monthly year yearly week weekly remaining cell cells",
    "прогноз лимит максимал минимал пиков средн очакван вчера утре месеч "
    "годиш седмич загуб огранич здраве резервен резервн клетк",
)
_DAY = _words("today daily day", "днес дневн")
_TOTAL = _words("total sum overall", "общ сум")
_IN = _words(
    "export exported feed feedin sold sell returned injection charge charging",
    "износ изнес продад върнат отдад подад заряд зарежд",
)
_OUT = _words(
    "import imported bought buy purchased consumption discharge discharging",
    "внос внес купен взет консум разряд разрежд",
)
_LEVEL = _words("soc level percent percentage state", "ниво заряд процент")
# a battery of the house, not the one of a door sensor or a phone
_STORE = _words(
    "soc bms pack bess powerwall inverter storage lifepo", "инвертор пакет"
)
_PLAIN = _words(
    "power active now current instant instantaneous of the from to inverter "
    "pack bank phase l a b c w energy electricity на от към в за с",
    "мощност енерги текущ момент инвертор пакет фаза ток електр",
)
# followed by a number (or a letter of a phase): one part of something
_PART = _words("pv mppt string phase l стринг фаза ct")
_PACK = _words(
    "battery pack bms module bat batt", "батери пакет модул акумулатор"
)

# what watches one battery, also when it says no number
_WATCHER = _words("bms pack", "пакет")
_INVERTER = _words("inverter", "инвертор")
# what is measured where the panels come in
_AT_PANELS = _words("pv mppt string стринг", "photovolt фотоволт")
# all that an inverter gives, and nothing of what it is made of
_GIVEN = _words("total output ac", "общ изход")
# of a sensor of "yes" or "no" that speaks of a machine: not that it is connected
_OF_MACHINES = (None, "running", "power", "moving")

# A temperature or a humidity that is not the one of a room.
_NOT_A_ROOM = _words(
    "cpu gpu chip chipset processor board soc battery inverter heatsink "
    "radiator mosfet transformer module flow return supply outlet inlet tank "
    "water boiler compressor coil evaporator condenser discharge suction gas "
    "exhaust duct dew feels apparent target setpoint max min average "
    "fridge refrigerator freezer oven grill washer washing dryer dishwasher "
    "printer nozzle car trunk hood aquarium pool soil internal device outdoor outside "
    "outdoors external cell pack bms",
    "процесор чип платк батери инвертор радиатор подаващ връщащ "
    "резервоар вод бойлер компресор изпарител кондензатор целев зададен "
    "хладилник фризер фурн перал сушил миял принтер басейн багажник почв външн навън",
)
_OUTDOORS = _words(
    "outdoor outside outdoors garden yard terrace balcony patio porch",
    "навън двор градин терас балкон веранд",
)
_OF_A_ROOM = _words("inside indoor indoors room", "вътрешн стая")
# a light that only says that something is on
_ONLY_A_SIGN = _words(
    "indicator status backlight display screen", "индикатор екран диспле подсветк"
)

# --- the objects of a house: a pump, a grow box, a washing machine ---
_GROW = _words(
    "grow growing growbox growroom growtent tent hps hydroponic hydroponics greenhouse",
    "парник оранжери гроу разсад хидропон",
)
_LAMP = _words(
    "lamp lamps light lights lighting bulb chandelier sconce spotlight spotlights hps",
    "ламп осветлен светлин полилей аплик крушк",
)
_FAN = _words("fan fans ventilator exhaust extractor", "вентилатор смукател")
_WATERING = _words("irrigation watering sprinkler drip mister", "полив напоява капков")
_PUMP = _words("pump pumps", "помп")
_WELL = _words("well borehole submersible", "сондаж кладен потопяем")
_BOOST = _words("pressure booster hydrophore pressurizer", "хидрофор налягане напорн")
# these move no water to drink or to grow with
_OTHER_PUMP = _words(
    "heat heating circulation circulating circulator pool drain drainage "
    "condensate sump sewage solar washing dish aquarium fountain",
    "отоплен циркулац басейн дренаж канализац аквариум фонтан подов",
)
# what only warns, or speaks of the device: on is not that it runs
_WARNING = _words(
    "low high fault alarm error problem dry leak firmware update connection "
    "wifi network signal battery",
    "ниск висок грешк авари аларм сух теч фърмуер обновяв връзк мреж сигнал батери",
)
_WASH = _words("washer washing wash laundry", "перал пране")
_DISH = _words("dish dishes dishwasher", "съд")
_PRINT = _words("printer print printing", "принтер печат")
_STATUS = _words("status state stage cycle running", "статус състоян етап цикъл работи")
_PROGRESS = _words("progress", "прогрес напредък")
_REMAINS = _words("remaining left", "остава")
_HEATING = _words(
    "heating heater boiler radiator underfloor",
    "отоплен бойлер радиатор нагревател подгряв",
)
_TANK = _words(
    "tank cistern reservoir level liquid volume",
    "резервоар цистерн бидон водосъдърж контейнер течност ниво обем",
)
_NOT_WATER = _words(
    "fuel oil gas diesel petrol pellet pellets salt",
    "горив нафта газ дизел бензин пелет сол",
)


def _some(words: list[str], which: Is) -> bool:
    return any(which(word) for word in words)


def _is_plain(words: list[str]) -> bool:
    """Does it say nothing that only the home knows ("Oven consumption")."""
    known = (_PLAIN, _HOUSE, _LEVEL, _TOTAL, _DAY, _IN, _OUT, *KINDS.values())
    return all(
        _is_number(word) or any(which(word) for which in known) for word in words
    )


def is_of_now(words: list[str]) -> bool:
    """Not a limit, a forecast or a memory."""
    return not _some(words, _NOT_NOW)


def named_kind(words: list[str]) -> str | None:
    """The last word that means a kind: "Solar inverter grid power" is the grid."""
    if not is_of_now(words):
        return None
    found = [kind for word in words for kind, which in KINDS.items() if which(word)]
    if not found:
        return "LOAD" if _some(words, _HOUSE) and _is_plain(words) else None
    # "Oven consumption" is an oven; "Load" is what an inverter calls the home
    if found[-1] == "LOAD" and not (_some(words, _LOAD_ITSELF) or _is_plain(words)):
        return None
    return found[-1]


def is_at_panels(words: list[str]) -> bool:
    """What the panels give: "PV1 power", and not "PV inverter power"."""
    return named_kind(words) == "SOLAR" and any(
        _AT_PANELS(word) and not _INVERTER(after)
        for word, after in zip(words, [*words[1:], ""], strict=True)
    )


def is_given(words: list[str]) -> bool:
    """"Total power", "Output power": of what, it does not say."""
    return named_kind(words) is None and _some(words, _GIVEN)


def is_battery_level(words: list[str]) -> bool:
    """How full the battery of the house is."""
    return (
        is_of_now(words)
        and _some(words, KINDS["BATTERY"])
        and (_some(words, _STORE) or _is_plain(words))
    )


def is_of_day(words: list[str]) -> bool:
    """What was gathered since midnight."""
    return _some(words, _DAY)


def is_pack(words: list[str]) -> bool:
    """One of several batteries: by its number, or by what watches over it."""
    return any(
        _PACK(word) and _is_number(after)
        for word, after in zip(words, words[1:], strict=False)
    ) or (_some(words, _WATCHER) and not _some(words, _INVERTER))


def is_of_a_room(words: list[str], room: list[str]) -> bool:
    """A temperature or a humidity of the air in this room."""
    said = [word for word in words if word not in room]
    if _some(room, _OUTDOORS):
        said = [word for word in said if not _OUTDOORS(word)]
    return not _some(said, _NOT_A_ROOM)


def says_inside(words: list[str]) -> bool:
    """An air conditioner measures the room, and much more."""
    return _some(words, _OF_A_ROOM)


def is_only_a_sign(words: list[str]) -> bool:
    """A light that lights nothing."""
    return _some(words, _ONLY_A_SIGN)


def is_tank(words: list[str]) -> bool:
    """What is in a tank of water, in per cent or in litres."""
    return (
        named_kind(words) == "WATER"
        and _some(words, _TANK)
        and not _some(words, _NOT_WATER)
    )


def says_it_grows(words: list[str]) -> bool:
    """A grow box, a tent, a greenhouse: by its room or by its lamp."""
    return _some(words, _GROW)


def says_well(words: list[str]) -> bool:
    """The water of a well, and not of a tank."""
    return _some(words, _WELL)


def says_it_warns(words: list[str]) -> bool:
    """Of a pump: its pressure is low, it is dry."""
    return _some(words, _WARNING) or _some(words, _BOOST)


def is_flow(unit: str | None, kind: str | None) -> bool:
    """Water that runs: litres in a minute."""
    return kind == "volume_flow_rate" or (not kind and unit in FLOWS)


@dataclass(frozen=True, slots=True)
class Place:
    """What is around a thing: the same name means another thing elsewhere."""

    # the words of its room
    room: tuple[str, ...] = ()
    # something grows in this room
    grows: bool = False
    # the home has a tank, so a pump without another word fills it
    tank: bool = False


FLOWS = ("L/min", "L/h", "L/s", "m³/h", "gal/min", "gal/h")
TIMES = ("s", "min", "h")
SWITCHES = ("switch", "input_boolean")


def object_kind(
    words: list[str],
    domain: str,
    unit: str | None,
    kind: str | None,
    place: Place,
) -> str | None:
    """What a thing of the house does, which Home Assistant has no word for."""

    def has(*which: Is) -> bool:
        return any(_some(words, one) for one in which)

    switch = domain in SWITCHES
    # a plug is on also when what is in it does nothing
    yes_or_no = domain == "binary_sensor" and kind in _OF_MACHINES
    tells = yes_or_no or (domain == "sensor" and not unit)
    status = tells and (has(_STATUS) or kind == "running")
    if place.grows or has(_GROW):
        if (switch or domain == "light") and has(_LAMP):
            return "GROW_LAMP"
        if domain == "fan" or (switch and has(_FAN)):
            return "GROW_FAN"
        if (switch or domain == "valve") and has(_PUMP, _WATERING):
            return "GROW_PUMP"
        if switch:
            return None
    if has(_WASH) and not has(_DISH):
        left = domain == "sensor" and has(_REMAINS)
        timed = unit in TIMES or kind in ("duration", "timestamp")
        return "WASHER" if (status or (left and timed)) and not has(_WARNING) else None
    if has(_PRINT):
        done = domain == "sensor" and unit == "%" and has(_PROGRESS)
        return "PRINTER" if (status or done) and not has(_WARNING) else None
    if domain == "sensor" and is_flow(unit, kind):
        return "WELL" if has(_WELL) else None
    if has(_PUMP, _WELL) and not has(_OTHER_PUMP):
        runs = (switch or status or yes_or_no) and not has(_WARNING)
        if not runs or not (has(_PUMP) or switch or status):
            return None
        if has(_WELL):
            return "WELL"
        return "PUMP" if has(_BOOST) or not place.tank else "WELL"
    if not switch:
        return None
    if has(_HEATING):
        return "HEAT"
    if is_only_a_sign(words):
        return None
    # the switch on the wall of a hall is called as the hall
    of_the_room = bool(words) and kind != "outlet" and set(words) <= set(place.room)
    return "LAMP" if has(_LAMP) or of_the_room else None


@dataclass(frozen=True, slots=True)
class Shape:
    """Which part of what it is."""

    # what it is about, without the words that say which part of it
    key: frozenset[str]
    # a string, a phase: one part of something
    part: bool
    total: bool
    # 1 = out of it, -1 = into it, 0 = both, or nothing is said
    way: int


def shape_of(words: list[str]) -> Shape:
    """The total and its parts have the same key: "Inverter 1 PV", "... PV2"."""
    into, out = _some(words, _IN), _some(words, _OUT)
    after = [*words[1:], ""]
    key: set[str] = set()
    for index, word in enumerate(words):
        number = _is_number(word) or word in ("a", "b", "c")
        if number and index and _PART(words[index - 1]):
            continue
        kind = next(
            (
                kind
                for kind in ("SOLAR", "BATTERY", "GRID", "LOAD")
                if KINDS[kind](word)
            ),
            None,
        )
        if kind:
            key.add(kind.lower())
        elif any(which(word) for which in (_PLAIN, _TOTAL, _IN, _OUT, _PART, _LEVEL)):
            # the inverter a number belongs to stays with it
            if _is_number(after[index]) and not _PART(word):
                key.add(word)
        else:
            key.add(word)
    return Shape(
        key=frozenset(key),
        part=any(
            _PART(word) and (_is_number(next_) or next_ in ("a", "b", "c"))
            for word, next_ in zip(words, after, strict=True)
        ),
        total=_some(words, _TOTAL),
        way=0 if into == out else -1 if into else 1,
    )
