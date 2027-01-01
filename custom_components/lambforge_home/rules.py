"""When something is worth telling. Only the rules: no Home Assistant in here.

Every rule is asked a few times a minute and answers with what it would say now.
It goes on answering until it is told that it was said, or until it is not true
any more: so what happened in the quiet hours, or while there was no connection,
is said later if it still holds, and never if it does not.
"""

from dataclasses import dataclass, field
from typing import Final

MINUTE: Final = 60
HOUR: Final = 60 * MINUTE

# Somebody who was home for less than this only passed by, or their phone did.
ARRIVED_AFTER: Final = 2 * MINUTE
LEFT_AFTER: Final = 5 * MINUTE
# Airing for a moment is not a window that was forgotten.
OPEN_AFTER: Final = 3 * MINUTE
DRY_AFTER: Final = HOUR
RAIN_AT_MOST: Final = 12 * HOUR
GONE_AFTER: Final = 30
BACK_AFTER: Final = MINUTE
LOW_AFTER: Final = 5 * MINUTE
# A level that trembles around the limit is told once.
WELL_ABOVE: Final = 5


@dataclass(frozen=True, slots=True)
class News:
    """One thing to tell: what happened, and which things it is about."""

    kind: str
    # ids; only chosen ones get here, and tell.py makes names of them
    about: tuple[str, ...] = ()
    number: int | None = None


@dataclass
class Held:
    """Since when something is so."""

    since: float | None = None

    def at(self, now: float, so: bool) -> float:
        """Return for how many seconds it is so, 0 when it is not."""
        if not so:
            self.since = None
            return 0
        if self.since is None:
            self.since = now
        return now - self.since


@dataclass
class LightLeftOn:
    """Everybody left, and a light is on. Once for every leaving."""

    # somebody was seen here since the start: a restart while nobody is home
    # does not tell of a light that was known already
    _was_home: bool = False
    _here: Held = field(default_factory=Held)
    _away: Held = field(default_factory=Held)
    _lights: set[str] = field(default_factory=set)

    def look(
        self, now: float, home: bool | None, lights: dict[str, bool | None]
    ) -> News | None:
        """`home`: is anybody there; None = it is not known."""
        if home is None:
            return None
        if self._here.at(now, home) >= ARRIVED_AFTER:
            self._was_home = True
        on = {one for one, is_on in lights.items() if is_on}
        just_left = self._away.since is None
        away = self._away.at(now, not home)
        if home or not self._was_home:
            return None
        if just_left:
            self._lights = on
        # one that was off in between is switched by something
        self._lights -= {one for one, is_on in lights.items() if is_on is False}
        still = tuple(one for one in lights if one in self._lights & on)
        if away < LEFT_AFTER or not still:
            return None
        return News("LIGHT_LEFT_ON", still)

    def said(self, _now: float, _news: News) -> None:
        """Nothing more until somebody was home again."""
        self._was_home = False


@dataclass
class OpenInRain:
    """It rains or will soon, and something is open. Once for every rain."""

    told_at: float | None = None
    _dry: Held = field(default_factory=Held)
    _open: dict[str, Held] = field(default_factory=dict)

    def look(
        self, now: float, rain: str | None, openings: dict[str, bool]
    ) -> News | None:
        """`rain`: "now", "soon", or None."""
        open_long = tuple(
            one
            for one, is_open in openings.items()
            if self._open.setdefault(one, Held()).at(now, is_open) >= OPEN_AFTER
        )
        dry = self._dry.at(now, rain is None)
        if self.told_at is not None and (
            dry >= DRY_AFTER or now - self.told_at >= RAIN_AT_MOST
        ):
            self.told_at = None
        if rain is None or self.told_at is not None or not open_long:
            return None
        return News("RAIN_OPEN" if rain == "now" else "RAIN_SOON", open_long)

    def said(self, now: float, _news: News) -> None:
        """Nothing more about this rain."""
        self.told_at = now


@dataclass
class Grid:
    """The power went, and it came back. "Back" only after "gone" was said."""

    told_gone: bool = False
    _gone: Held = field(default_factory=Held)
    _there: Held = field(default_factory=Held)

    def look(self, now: float, there: bool | None) -> News | None:
        """`there`: None = nothing says it now."""
        if there is None:
            return None
        gone = self._gone.at(now, not there)
        back = self._there.at(now, there)
        if self.told_gone:
            return News("GRID_BACK") if back >= BACK_AFTER else None
        return News("GRID_GONE") if gone >= GONE_AFTER else None

    def said(self, _now: float, news: News) -> None:
        """Now the other one is waited for."""
        self.told_gone = news.kind == "GRID_GONE"


@dataclass
class Low:
    """The battery or the water fell under the limit of the person."""

    kind: str
    limit: int
    told: bool = False
    _low: Held = field(default_factory=Held)

    def look(self, now: float, level: int | None) -> News | None:
        """`level`: per cent; None = not known now."""
        if level is None:
            return None
        low = self._low.at(now, level < self.limit)
        if level >= self.limit + WELL_ABOVE:
            self.told = False
        if self.told or low < LOW_AFTER:
            return None
        return News(self.kind, number=level)

    def said(self, _now: float, _news: News) -> None:
        """Nothing more until it was filled."""
        self.told = True


type Rule = LightLeftOn | OpenInRain | Grid | Low


def is_quiet(now: str, start: str | None, end: str | None) -> bool:
    """Is it between the two ("22:00:00", "07:00:00"), over midnight too."""
    if not start or not end or start == end:
        return False
    return start <= now < end if start < end else now >= start or now < end
