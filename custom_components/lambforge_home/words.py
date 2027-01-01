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
        "water tank cistern well",
        "резервоар вода водн водата водосъдърж цистерн бидон кладен",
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
    """One of several batteries, by its number."""
    return any(
        _PACK(word) and _is_number(after)
        for word, after in zip(words, words[1:], strict=False)
    )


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
