"""The home tells by itself: what the person asked to be told of, and no more.

Everything is decided here, in Home Assistant. Who is home, what the weather is
and whether there is power is only read for the rule (rules.py) and never sent.
What is sent is one closed message: a kind, the names of things that were chosen
to be seen, a number. The server makes the sentence.
"""

import asyncio
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
from typing import Any, Final, Protocol
import unicodedata

from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_ENTITY_ID,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_HOME,
    STATE_ON,
    STATE_OPEN,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State, callback, split_entity_id
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.importlib import async_import_module
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_BATTERY,
    CONF_COLD,
    CONF_DANGER,
    CONF_DEVICES,
    CONF_GRID,
    CONF_LEFT,
    CONF_LONG,
    CONF_OPEN,
    CONF_QUIET,
    CONF_RAIN,
    CONF_START,
    CONF_WARM,
    CONF_WATER,
    DANGER_AGAIN,
    DANGERS,
    DOMAIN,
    LOOK_EVERY,
    MAX_NAME,
    MAX_NAMES,
    MAX_TOLD_A_DAY,
    TELL_AGAIN,
)
from .guess import battery_of
from .house import HouseSetup
from .rules import (
    HOUR,
    MINUTE,
    RAIN_AT_MOST,
    WELL_ABOVE,
    Each,
    Grid,
    LightLeftOn,
    Low,
    News,
    OpenInRain,
    Rule,
    is_quiet,
)
from .shown import Shown, area_of

_LOGGER = logging.getLogger(__name__)

_VERSION: Final = 1
# The clock of the rules goes at most this far between two looks: after a sleep
# of the machine, or a clock that was set, nothing has "held for minutes".
_STEP: Final = MINUTE
FORECAST_EVERY: Final = 10 * MINUTE

RAINY: Final = frozenset(
    {"hail", "lightning-rainy", "pouring", "rainy", "snowy-rainy"}
)
# As sure as this, where a forecast says how sure it is.
_LIKELY: Final = 50
# Under this there is no power, whatever a meter imagines.
_VOLTS: Final = 50

# What is wrong when it is on, by its device class.
ALARMS: Final[dict[str, tuple[str, ...]]] = {
    "leak": ("moisture",),
    "smoke": ("smoke",),
    "gas": ("gas", "carbon_monoxide"),
}
_RUNS: Final = ("switch", "fan", "light", "valve", "humidifier", "input_boolean")
# A degree that trembles around the limit is told once.
_DEGREES: Final = 1
# A small battery is changed in time from here.
_EMPTY: Final = 15
# Of the house, of a robot, of a phone: it is charged, and not changed.
_CHARGED: Final = frozenset(
    {"power", "apparent_power", "current", "energy", "energy_storage"}
)
_CHARGED_DOMAINS: Final = frozenset({"vacuum", "lawn_mower", "device_tracker"})


@dataclass(frozen=True, slots=True)
class _Watch:
    """One question that is asked of several things (rules.Each)."""

    # the switch of the form it belongs to
    of: str
    kind: str
    # how long it has to be so; None: the person said it
    after: float | None
    over: float = MINUTE


_WATCHES: Final = {
    "leak": _Watch(CONF_DANGER, "LEAK", 0, 10 * MINUTE),
    "smoke": _Watch(CONF_DANGER, "SMOKE", 0, 10 * MINUTE),
    "gas": _Watch(CONF_DANGER, "GAS", 0, 10 * MINUTE),
    "open": _Watch(CONF_OPEN, "LEFT_OPEN", None),
    "cold": _Watch(CONF_COLD, "TOO_COLD", 10 * MINUTE, 10 * MINUTE),
    "warm": _Watch(CONF_WARM, "TOO_WARM", 10 * MINUTE, 10 * MINUTE),
    "device_low": _Watch(CONF_DEVICES, "DEVICE_LOW", HOUR, HOUR),
    "device_gone": _Watch(CONF_DEVICES, "DEVICE_GONE", 2 * HOUR, 10 * MINUTE),
    "long": _Watch(CONF_LONG, "RUNS_LONG", None),
}

# What the server says became of it -> why it was not told.
_REASONS: Final = {
    "SENT": None,
    "NO_DEVICE": "no_device",
    "NOT_WANTED": "not_turned_on",
    "TOO_MANY": "too_many",
}


class Line(Protocol):
    """The connection, as much of it as is needed here."""

    @property
    def can_tell_more(self) -> bool | None:
        """Does the server know what came with protocol 6."""

    async def tell(self, news: dict[str, Any]) -> bool:
        """False: try again."""

    async def report(self, kind: str, name: str, room: str | None) -> str | None:
        """What became of it; None = no answer."""


def _known(state: State | None) -> State | None:
    return (
        None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        else state
    )


def _number(state: State | None) -> float | None:
    try:
        number = float(state.state) if state else math.nan
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def one_line(name: str) -> str:
    """Return a name as the server takes it: one short line of plain text."""
    plain = "".join(
        " " if unicodedata.category(one) in ("Cc", "Cf", "Zl", "Zp") else one
        for one in name.replace("://", " ")
    )
    return " ".join(plain.split())[:MAX_NAME].strip()


def is_rain_soon(forecast: Iterable[dict[str, Any]] | None, now: datetime) -> bool:
    """Does a forecast by the hour say rain for the next one."""
    for hour in forecast or ():
        at = dt_util.parse_datetime(str(hour.get("datetime")))
        if at is None:
            continue
        ahead = (dt_util.as_utc(at) - now).total_seconds()
        if not -HOUR < ahead < HOUR:
            continue
        fall = hour.get("native_precipitation", hour.get("precipitation"))
        sure = hour.get("precipitation_probability")
        if (hour.get("condition") in RAINY or (fall or 0) > 0) and (
            sure is None or sure >= _LIKELY
        ):
            return True
    return False


class Readings:
    """What the rules ask of the home. Nothing in here is ever sent."""

    def __init__(self, hass: HomeAssistant, shown: Shown) -> None:
        """Read only when asked."""
        self._hass = hass
        self._shown = shown
        self._forecast_at: datetime | None = None
        self._rain_soon = False

    def _state(self, entity_id: str) -> State | None:
        return _known(self._hass.states.get(entity_id))

    def is_home(self, people: Iterable[str]) -> bool | None:
        """Is anybody there. Not known for somebody = nobody can say "no"."""
        states = [self._state(one) for one in people]
        if any(one and one.state in (STATE_HOME, STATE_ON) for one in states):
            return True
        return None if not states or None in states else False

    def lights(self, besides: Iterable[str]) -> dict[str, bool | None]:
        """Every chosen light: is it on; None = not known now."""
        chosen = chosen_lights(self._shown.ids)
        left_out = set(besides)
        return {
            one: None if (state := self._state(one)) is None else state.state == STATE_ON
            for one in chosen
            if one not in left_out and not self._is_group_of(one, chosen)
        }

    def _is_group_of(self, light: str, chosen: list[str]) -> bool:
        """A group is on with any of its lights: those say which one it is."""
        state = self._state(light)
        members = state.attributes.get(ATTR_ENTITY_ID) if state else None
        return isinstance(members, (list, tuple)) and any(
            one in chosen for one in members
        )

    def openings(self, besides: Iterable[str]) -> dict[str, bool]:
        """Every chosen window and door: is it open."""
        return {
            one: bool(
                (state := self._state(one)) and state.state in (STATE_ON, STATE_OPEN)
            )
            for one in chosen_openings(self._hass, self._shown.ids)
            if one not in set(besides)
        }

    async def rain(self, sources: list[str], now: datetime) -> str | None:
        """"now", "soon", or None."""
        states = [state for one in sources if (state := self._state(one))]
        if any(one.state in RAINY or one.state == STATE_ON for one in states):
            return "now"
        if (
            self._forecast_at is None
            or not 0 <= (now - self._forecast_at).total_seconds() < FORECAST_EVERY
        ):
            self._forecast_at = now
            self._rain_soon = False
            for one in sources:
                if is_rain_soon(await hourly_forecast(self._hass, one), now):
                    self._rain_soon = True
        return "soon" if self._rain_soon else None

    def is_power(self, sources: Iterable[str]) -> bool | None:
        """Is there any on the grid, by those that say something now."""
        says: list[bool] = []
        for one in sources:
            state = self._state(one)
            if state is None:
                continue
            if split_entity_id(one)[0] == "binary_sensor":
                says.append(state.state == STATE_ON)
            elif (volts := _number(state)) is not None:
                says.append(abs(volts) >= _VOLTS)
        return any(says) if says else None

    def level(self, sources: Iterable[str]) -> int | None:
        """How full, in per cent; the middle of several batteries."""
        levels = [
            level
            for one in sources
            # taken out of the list since: it is not ours to read any more
            if one in self._shown.ids
            and (level := _number(self._state(one))) is not None
            and 0 <= level <= 100
        ]
        return round(sum(levels) / len(levels)) if levels else None


    def each(
        self, name: str, wanted: dict[str, Any]
    ) -> dict[str, bool | None]:
        """Of everything that is watched for this: is it so now."""
        match name:
            case "leak" | "smoke" | "gas":
                return {
                    one: state.state == STATE_ON if (state := self._state(one)) else None
                    for one in wanted["by"]
                    if self._class_of(one) in ALARMS[name]
                }
            case "open":
                return self._on(wanted["by"], chosen_openings)
            case "long":
                return self._on(wanted["by"], chosen_runners)
            case "cold":
                limit = wanted["limit"]
                return {
                    one: _under(degrees, limit, limit + _DEGREES)
                    for one, degrees in self._degrees(wanted["by"])
                }
            case "warm":
                limit = wanted["limit"]
                return {
                    one: _under(
                        None if degrees is None else -degrees, -limit, _DEGREES - limit
                    )
                    for one, degrees in self._degrees(wanted["by"])
                }
            case "device_low":
                return {
                    about: self._is_empty(device)
                    for device, about in self._devices(wanted["besides"])
                    if device
                }
            case _:
                return self._silent(wanted["besides"])

    def _class_of(self, entity_id: str) -> str | None:
        state = self._hass.states.get(entity_id)
        return state.attributes.get(ATTR_DEVICE_CLASS) if state else None

    def _on(
        self,
        by: Iterable[str],
        among: Callable[[HomeAssistant, Iterable[str]], list[str]],
    ) -> dict[str, bool | None]:
        """Is it on, or open. What was taken out of the list is not read."""
        picked = set(by)
        return {
            one: state.state in (STATE_ON, STATE_OPEN)
            if (state := self._state(one))
            else None
            for one in among(self._hass, self._shown.ids)
            if one in picked
        }

    def _degrees(self, by: Iterable[str]) -> Iterable[tuple[str, float | None]]:
        """In the unit of this home, as the limit is."""
        unit = self._hass.config.units.temperature_unit
        picked = set(by)
        for one in chosen_temperatures(self._hass, self._shown.ids):
            if one not in picked:
                continue
            state = self._state(one)
            own = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None
            degrees = _number(state)
            yield one, (
                TemperatureConverter.convert(degrees, own, unit)
                if degrees is not None and own in TemperatureConverter.VALID_UNITS
                else None
            )

    def _devices(self, besides: Iterable[str]) -> Iterable[tuple[str | None, str]]:
        """Every device of which something is chosen, and the first such thing.

        Only that thing can be named; what has no device stands for itself.
        """
        entities = er.async_get(self._hass)
        left_out = set(besides)
        seen: set[str] = set()
        for one in self._shown.ids:
            entry = entities.async_get(one)
            device = entry.device_id if entry else None
            if (device or one) in seen or one in left_out:
                continue
            seen.add(device or one)
            yield device, one

    def _is_empty(self, device_id: str) -> bool | None:
        """Does it need a new battery soon; None also for one that is charged."""
        levels: list[bool | None] = []
        for entry in er.async_entries_for_device(
            er.async_get(self._hass), device_id
        ):
            kind = self._class_of(entry.entity_id)
            if kind in _CHARGED or entry.domain in _CHARGED_DOMAINS:
                return None
            if kind != "battery":
                continue
            state = self._state(entry.entity_id)
            if state and entry.domain == "binary_sensor":
                levels.append(state.state == STATE_ON)
            elif entry.domain == "sensor":
                levels.append(_under(_number(state), _EMPTY, _EMPTY + WELL_ABOVE))
        if any(levels):
            return True
        return None if not levels or None in levels else False

    def _silent(self, besides: Iterable[str]) -> dict[str, bool | None]:
        """Of every device: does nothing of what is chosen of it answer."""
        entities = er.async_get(self._hass)
        says: dict[str, list[bool]] = {}
        for one in self._shown.ids:
            entry = entities.async_get(one)
            if state := self._hass.states.get(one):
                says.setdefault((entry and entry.device_id) or one, []).append(
                    state.state == STATE_UNAVAILABLE
                )
        return {
            about: all(says[device or about]) if (device or about) in says else None
            for device, about in self._devices(besides)
        }


def _under(number: float | None, limit: float, well_above: float) -> bool | None:
    """Under the limit, well above it, or None: in between nothing changes."""
    if number is None or limit <= number < well_above:
        return None
    return number < limit


def chosen_lights(ids: Iterable[str]) -> list[str]:
    """The lights that may be named."""
    return [one for one in ids if split_entity_id(one)[0] == "light"]


def chosen_openings(hass: HomeAssistant, ids: Iterable[str]) -> list[str]:
    """The windows and doors that may be named."""
    return [
        one
        for one in ids
        if split_entity_id(one)[0] in ("binary_sensor", "cover")
        and (state := hass.states.get(one))
        and state.attributes.get(ATTR_DEVICE_CLASS) in ("window", "door", "opening")
    ]


def chosen_temperatures(hass: HomeAssistant, ids: Iterable[str]) -> list[str]:
    """What says how warm something is, of what may be named."""
    return [
        one
        for one in ids
        if split_entity_id(one)[0] == "sensor"
        and (state := hass.states.get(one))
        and state.attributes.get(ATTR_DEVICE_CLASS) == "temperature"
    ]


def chosen_runners(hass: HomeAssistant, ids: Iterable[str]) -> list[str]:
    """What is switched on and off, or says that it runs, of what may be named."""
    return [
        one
        for one in ids
        if split_entity_id(one)[0] in _RUNS
        or (
            split_entity_id(one)[0] == "binary_sensor"
            and (state := hass.states.get(one))
            and state.attributes.get(ATTR_DEVICE_CLASS) in ("running", "power")
        )
    ]


async def hourly_forecast(
    hass: HomeAssistant, entity_id: str
) -> list[dict[str, Any]] | None:
    """Return what the weather service says for the next hours, if it does."""
    if split_entity_id(entity_id)[0] != "weather":
        return None
    try:
        weather = await async_import_module(hass, "homeassistant.components.weather")
        entity = hass.data[weather.DATA_COMPONENT].get_entity(entity_id)
        if entity is None or not (
            (entity.supported_features or 0)
            & weather.WeatherEntityFeature.FORECAST_HOURLY
        ):
            return None
        return await entity.async_forecast_hourly()
    except Exception as error:  # noqa: BLE001
        # the weather of somebody else's integration: without it we know less
        _LOGGER.debug("No forecast: %s", type(error).__name__)
        return None


class Told:
    """What was said already, so that a restart does not say it again.

    Kinds, times and ids, no name. It is here and nowhere else.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Nothing is read yet: that is `load`."""
        self._store: Store[dict[str, Any]] = Store(
            hass,
            _VERSION,
            f"{DOMAIN}.{entry_id}.told",
            private=True,
            atomic_writes=True,
        )
        self._kept: dict[str, Any] = {}
        self.last: dict[str, float] = {}
        self.day = ""
        self.count = 0
        self.rules: dict[str, Any] = {}

    async def load(self, home_id: str) -> None:
        """Read it. What was told to another home's owner does not count."""
        kept = await self._store.async_load()
        if not isinstance(kept, dict) or kept.get("home") != home_id:
            kept = {"home": home_id}
        self._kept = kept
        self.last = dict(kept.get("last", {}))
        self.day, self.count = kept.get("day", ""), kept.get("count", 0)
        self.rules = dict(kept.get("rules", {}))

    async def remove(self) -> None:
        """Leave nothing behind."""
        await self._store.async_remove()

    def why_not(self, kind: str, now: datetime) -> str | None:
        """Too soon after the last of this kind, or too many today."""
        last = self.last.get(kind)
        again = DANGER_AGAIN if kind in DANGERS else TELL_AGAIN
        if last is not None and 0 <= now.timestamp() - last < again:
            return "too_soon"
        today = dt_util.as_local(now).date().isoformat()
        if kind in DANGERS or self.day != today or self.count < MAX_TOLD_A_DAY:
            return None
        return "too_many"

    def add(self, kind: str, now: datetime) -> None:
        """One more was said."""
        today = dt_util.as_local(now).date().isoformat()
        self.count = self.count + 1 if self.day == today else 1
        self.day = today
        self.last[kind] = now.timestamp()

    async def save(self, rules: dict[str, Any]) -> None:
        """Write it down, when it is not what is written."""
        new = {
            "home": self._kept["home"],
            "last": dict(self.last),
            "day": self.day,
            "count": self.count,
            "rules": rules,
        }
        if new != self._kept and (self._kept.keys() != {"home"} or rules or self.last):
            self._kept = new
            await self._store.async_save(new)


class Teller:
    """Looks at the rules that were turned on, and says what they find."""

    def __init__(
        self,
        hass: HomeAssistant,
        shown: Shown,
        setup: HouseSetup,
        told: Told,
        wanted: dict[str, Any],
        line: Line,
    ) -> None:
        """`wanted`: what the person turned on in the form (config_flow.py)."""
        self._hass = hass
        self._shown = shown
        self._setup = setup
        self._told = told
        self._wanted = wanted
        self._line = line
        self._read = Readings(hass, shown)
        self._clock = 0.0
        self._looked: datetime | None = None
        self._busy = False
        self._reports = asyncio.Lock()
        self._rules: dict[str, Rule] = {}
        self._end: Callable[[], None] = lambda: None

    async def start(self, home_id: str) -> Callable[[], None]:
        """Begin; what it returns ends it."""
        await self._told.load(home_id)
        await self._begin()
        return lambda: self._end()

    async def change(self, wanted: dict[str, Any]) -> None:
        """Something else was turned on or off: it counts from now on."""
        self._end()
        self._wanted = wanted
        await self._begin()

    async def _begin(self) -> None:
        """Look once Home Assistant is up; before that nothing is as it is."""
        self._end = lambda: None
        now = dt_util.utcnow()
        self._rules = {
            name: self._make(name, self._told.rules.get(name), now)
            for name in (
                CONF_LEFT,
                CONF_RAIN,
                CONF_GRID,
                CONF_BATTERY,
                CONF_WATER,
                *_WATCHES,
            )
            if self._switch_of(name) in self._wanted
        }
        if not self._rules:
            if CONF_START not in self._wanted:
                # a "the power went" of long ago is not waiting for its end
                await self._told.remove()
            return
        stop: list[Callable[[], None]] = []

        @callback
        def begin(hass: HomeAssistant) -> None:
            stop.append(
                async_track_time_interval(
                    hass,
                    self.look,
                    timedelta(seconds=LOOK_EVERY),
                    name="lambforge_home rules",
                    cancel_on_shutdown=True,
                )
            )

        cancel = async_at_started(self._hass, begin)

        def end() -> None:
            cancel()
            for one in stop:
                one()

        self._end = end

    @staticmethod
    def _switch_of(name: str) -> str:
        return _WATCHES[name].of if name in _WATCHES else name

    def _make(self, name: str, kept: Any, now: datetime) -> Rule:
        """Return a rule as it was before the restart."""
        wanted = self._wanted[self._switch_of(name)]
        if watch := _WATCHES.get(name):
            return Each(
                watch.kind,
                wanted["minutes"] * MINUTE if watch.after is None else watch.after,
                watch.over,
                told=set(kept) if isinstance(kept, list) else set(),
            )
        if name == CONF_LEFT:
            return LightLeftOn()
        if name == CONF_RAIN:
            since = now.timestamp() - kept if isinstance(kept, (int, float)) else None
            known = since is not None and 0 <= since < RAIN_AT_MOST
            return OpenInRain(told_at=-since if known else None)
        if name == CONF_GRID:
            return Grid(told_gone=kept is True)
        kind = "BATTERY_LOW" if name == CONF_BATTERY else "WATER_LOW"
        # with another limit it is another question
        return Low(kind, wanted["limit"], told=kept == wanted["limit"])

    def _state(self, now: datetime) -> dict[str, Any]:
        """What of the rules a restart must not forget."""
        kept: dict[str, Any] = {}
        for name, rule in self._rules.items():
            match rule:
                case OpenInRain(told_at=float() | int() as at):
                    before = self._told.rules.get(name)
                    kept[name] = (
                        before
                        if before is not None
                        else round(now.timestamp() - (self._clock - at))
                    )
                case Grid(told_gone=True):
                    kept[name] = True
                case Low(told=True, limit=limit):
                    kept[name] = limit
                case Each(told=told) if told:
                    kept[name] = sorted(told)
        return kept

    async def look(self, _now: datetime | None = None) -> None:
        """Ask every rule once. One look at a time: a server may be slow."""
        if self._busy:
            return
        self._busy = True
        try:
            await self._look(dt_util.utcnow())
        except Exception as error:  # noqa: BLE001
            # its text may hold something of the home, so only its kind
            _LOGGER.error("Could not look: %s", type(error).__name__)
        finally:
            self._busy = False

    async def _look(self, now: datetime) -> None:
        if self._looked is not None:
            passed = (now - self._looked).total_seconds()
            self._clock += min(max(passed, 0), _STEP)
        self._looked = now
        quiet = self._is_quiet(now)
        for name, rule in self._rules.items():
            news = await self._ask(name, rule, now)
            if (
                news is None
                or (quiet and news.kind not in DANGERS)
                or self._told.why_not(news.kind, now)
            ):
                continue
            if await self._line.tell(self._message(news)):
                rule.said(self._clock, news)
                self._told.add(news.kind, now)
                # of a rain: when this was said, and not the one before it
                self._told.rules.pop(name, None)
        kept = self._state(now)
        self._told.rules = kept
        await self._told.save(kept)

    def _is_quiet(self, now: datetime) -> bool:
        quiet = self._wanted.get(CONF_QUIET, {})
        return is_quiet(
            dt_util.as_local(now).strftime("%H:%M:%S"), quiet.get("from"), quiet.get("to")
        )

    async def report(self, kind: str, entity_id: str) -> str | None:
        """Tell now what an automation asked for; why not, or None: it was told.

        It is not kept and not tried again: the automation is told the reason, and
        does something else.
        """
        wanted = self._wanted.get(CONF_START)
        if wanted is None:
            return "not_turned_on"
        # one after the other: two at once must not both be "the first"
        async with self._reports:
            now = dt_util.utcnow()
            message = self._message(News(kind, (entity_id,)))
            if not message["names"]:
                return "not_chosen"
            if self._is_quiet(now) and not wanted.get("quiet"):
                return "quiet"
            if why := self._told.why_not(kind, now):
                return why
            if self._line.can_tell_more is False:
                return "old_server"
            result = await self._line.report(
                kind, message["names"][0], message["room"]
            )
            why = _REASONS.get(result or "", "no_answer")
            if why is None:
                self._told.add(kind, now)
                await self._told.save(self._told.rules)
            return why

    async def _ask(self, name: str, rule: Rule, now: datetime) -> News | None:
        wanted = self._wanted[self._switch_of(name)]
        read, clock = self._read, self._clock
        match rule:
            case Each():
                return rule.look(clock, read.each(name, wanted))
            case LightLeftOn():
                home = read.is_home(wanted["people"])
                return rule.look(clock, home, read.lights(wanted["besides"]))
            case OpenInRain():
                openings = read.openings(wanted["besides"])
                # nobody is asked for a forecast while everything is closed
                rain = (
                    await read.rain(wanted["weather"], now)
                    if any(openings.values()) or rule.told_at is not None
                    else None
                )
                return rule.look(clock, rain, openings)
            case Grid():
                news = rule.look(clock, read.is_power(wanted["by"]))
                if news is None:
                    return None
                level = read.level(await battery_of(self._hass, self._shown.ids))
                return News(news.kind, number=level)
            case Low():
                return rule.look(clock, read.level(wanted["by"]))

    # --- what is sent ---

    def _message(self, news: News) -> dict[str, Any]:
        room, names = None, []
        if news.about:
            entities, rooms = self._shown.may_be_named()
            about = [one for one in news.about if one in entities]
            room = next(filter(None, (area_of(self._hass, one) for one in about)), None)
            own = self._setup.shown(entities, rooms) or {"rooms": []}
            called = {one["id"]: one["name"] for one in own["rooms"] if one["name"]}
            by_room = news.kind == "LIGHT_LEFT_ON"
            named = (self._name(one, called, by_room) for one in about)
            names = list(dict.fromkeys(filter(None, named)))[:MAX_NAMES]
        return {
            "kind": news.kind,
            "names": names,
            "number": news.number,
            "room": room,
        }

    def _name(self, entity_id: str, called: dict[str, str], by_room: bool) -> str:
        """A light is where it is; a window says which one it is, too."""
        state = self._hass.states.get(entity_id)
        own = one_line(state.name) if state else ""
        area_id = area_of(self._hass, entity_id)
        area = ar.async_get(self._hass).async_get_area(area_id) if area_id else None
        if area is None:
            return own
        room = one_line(called.get(area.id) or area.name)
        if by_room or not own:
            return room
        both = f"{own} ({room})"
        said = room.casefold() in own.casefold()
        return own if said or len(both) > MAX_NAME else both
