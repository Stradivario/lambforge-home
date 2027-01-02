"""When something is worth telling, minute by minute."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.lambforge_home.rules import (
    HOUR,
    MINUTE,
    Each,
    Grid,
    LightLeftOn,
    Low,
    News,
    OpenInRain,
    is_quiet,
)
from custom_components.lambforge_home.tell import is_rain_soon, one_line

ON, OFF = {"light.bath": True}, {"light.bath": False}


class Day:
    """A rule that is looked at every quarter of a minute."""

    def __init__(self, rule) -> None:
        """Begin at some moment."""
        self.rule = rule
        self.now = 1000.0
        self.said: list[News] = []

    def goes(self, minutes: float, *readings) -> list[News]:
        """So it is for this long; return what was said meanwhile."""
        before = len(self.said)
        for _ in range(round(minutes * 4)):
            self.now += 15
            if news := self.rule.look(self.now, *readings):
                self.rule.said(self.now, news)
                self.said.append(news)
        return self.said[before:]


def test_everybody_left_and_a_light_is_on() -> None:
    """After a few minutes, once, and again the next time they leave."""
    day = Day(LightLeftOn())
    assert day.goes(10, True, ON) == []
    assert day.goes(4, False, ON) == []
    assert day.goes(200, False, ON) == [News("LIGHT_LEFT_ON", ("light.bath",))]
    day.goes(10, True, ON)
    assert len(day.goes(10, False, ON)) == 1


def test_who_only_passed_by_did_not_leave() -> None:
    """A phone that is lost for a moment, here or away."""
    day = Day(LightLeftOn())
    day.goes(10, True, ON)
    day.goes(4, False, ON)
    assert day.goes(5, True, ON) == []
    day.goes(6, False, ON)
    assert len(day.said) == 1
    # one minute at home is a phone that jumped, not somebody who came
    day.goes(1, True, ON)
    assert day.goes(60, False, ON) == []


def test_a_restart_while_nobody_is_home() -> None:
    """The light may be known for hours: nothing is said."""
    assert Day(LightLeftOn()).goes(600, False, ON) == []


def test_nobody_says_no_for_somebody_who_is_not_known() -> None:
    """A phone that is off is not a person who left."""
    day = Day(LightLeftOn())
    day.goes(10, True, ON)
    assert day.goes(60, None, ON) == []


def test_lights_that_go_on_and_off_by_themselves() -> None:
    """Only one that was on all the time was forgotten."""
    day = Day(LightLeftOn())
    day.goes(10, True, ON)
    day.goes(2, False, ON)
    day.goes(0.25, False, OFF)
    assert day.goes(60, False, ON) == []

    evening = Day(LightLeftOn())
    evening.goes(10, True, OFF)
    evening.goes(3, False, OFF)
    assert evening.goes(60, False, ON) == []


def test_rain_and_an_open_window() -> None:
    """Once for a rain, and a new rain is new."""
    day = Day(OpenInRain())
    window = {"binary_sensor.window": True}
    closed = {"binary_sensor.window": False}
    assert day.goes(60, None, window) == []
    assert day.goes(30, "soon", window) == [
        News("RAIN_SOON", ("binary_sensor.window",))
    ]
    assert day.goes(200, "now", window) == []
    # it stops for a while: the same rain
    day.goes(30, None, window)
    assert day.goes(30, "now", window) == []
    day.goes(61, None, closed)
    assert day.goes(30, "now", closed) == []
    # opened for a moment, then for good
    day.goes(2, "now", window)
    day.goes(1, "now", closed)
    assert day.goes(2, "now", window) == []
    assert day.goes(2, "now", window) == [News("RAIN_OPEN", ("binary_sensor.window",))]


def test_a_rain_without_an_end() -> None:
    """After half a day it is worth saying again."""
    day = Day(OpenInRain())
    assert len(day.goes(13 * 60, "now", {"binary_sensor.window": True})) == 2


def test_the_power() -> None:
    """Gone, back, and nothing for a blink."""
    day = Day(Grid())
    assert day.goes(10, True) == []
    assert day.goes(0.5, False) == []
    assert day.goes(10, True) == []
    assert day.goes(60, False) == [News("GRID_GONE")]
    # nothing says it now: not "back"
    assert day.goes(60, None) == []
    assert day.goes(0.75, True) == []
    assert day.goes(10, True) == [News("GRID_BACK")]


def test_back_is_said_only_after_gone() -> None:
    """What nobody heard of does not come back."""
    day = Day(Grid())
    for _ in range(4):
        day.now += 15
        day.rule.look(day.now, False)
    assert day.goes(60, True) == []


def test_low() -> None:
    """Once under the limit, whatever it does around it."""
    day = Day(Low("WATER_LOW", 20))
    assert day.goes(10, 20) == []
    assert day.goes(4, 19) == []
    assert day.goes(30, 19) == [News("WATER_LOW", number=19)]
    for level in (21, 19, 24, 12, None, 3):
        assert day.goes(30, level) == []
    day.goes(10, 25)
    assert len(day.goes(10, 19)) == 1


@pytest.mark.parametrize(
    ("now", "start", "end", "quiet"),
    [
        ("23:10:00", "22:00:00", "07:00:00", True),
        ("06:59:59", "22:00:00", "07:00:00", True),
        ("07:00:00", "22:00:00", "07:00:00", False),
        ("12:00:00", "22:00:00", "07:00:00", False),
        ("14:00:00", "13:00:00", "15:00:00", True),
        ("16:00:00", "13:00:00", "15:00:00", False),
        ("03:00:00", None, None, False),
        ("03:00:00", "08:00:00", "08:00:00", False),
    ],
)
def test_quiet_hours(now: str, start: str | None, end: str | None, quiet: bool) -> None:
    """Over midnight too."""
    assert is_quiet(now, start, end) is quiet


def test_rain_within_the_hour() -> None:
    """Of the hours of a forecast, and only if it is sure enough."""
    now = datetime(2027, 1, 1, 14, 20, tzinfo=UTC)

    def hour(ahead: int, **says) -> dict:
        at = datetime(2027, 1, 1, 14, tzinfo=UTC) + timedelta(seconds=ahead * HOUR)
        return {"datetime": at.isoformat(), **says}

    dry = hour(0, condition="cloudy", native_precipitation=0)
    assert not is_rain_soon([dry, hour(2, condition="rainy")], now)
    assert is_rain_soon([dry, hour(1, condition="pouring")], now)
    assert is_rain_soon([hour(0, condition="rainy")], now)
    assert is_rain_soon([hour(1, condition="cloudy", native_precipitation=0.4)], now)
    unsure = hour(1, condition="rainy", precipitation_probability=30)
    assert not is_rain_soon([unsure], now)
    assert not is_rain_soon(None, now)
    assert not is_rain_soon([{"condition": "rainy"}], now)
    assert MINUTE * 60 == HOUR


def test_a_name_is_one_short_line() -> None:
    """As the server takes it (`isNews`)."""
    assert one_line("Kitchen\n  window\u202e") == "Kitchen window"
    assert one_line("https://example.com") == "https example.com"
    assert one_line("я" * 90) == "я" * 60


def test_each_of_several_once_for_every_time() -> None:
    """A second one is told of too; the first again only after it was over."""
    day = Day(Each("LEFT_OPEN", 30 * MINUTE, 10 * MINUTE))
    assert day.goes(29, {"a": True, "b": False}) == []
    assert day.goes(20, {"a": True, "b": True}) == [News("LEFT_OPEN", ("a",))]
    assert day.goes(60, {"a": True, "b": True}) == [News("LEFT_OPEN", ("b",))]
    # closed for a moment: it is the same time
    assert day.goes(5, {"a": False, "b": True}) == []
    assert day.goes(60, {"a": True, "b": True}) == []
    assert day.goes(11, {"a": False, "b": True}) == []
    assert day.goes(40, {"a": True, "b": True}) == [News("LEFT_OPEN", ("a",))]


def test_what_is_not_known_changes_nothing() -> None:
    """A sensor that was away for an hour is neither over nor longer so."""
    day = Day(Each("TOO_COLD", 10 * MINUTE, 10 * MINUTE))
    assert len(day.goes(11, {"a": True})) == 1
    assert day.goes(60, {"a": None}) == []
    assert day.goes(30, {"a": True}) == []
    # taken out of the list, and put back
    assert day.goes(1, {}) == []
    assert len(day.goes(11, {"a": True})) == 1


def test_a_leak_is_told_at_once_and_after_a_restart_not_again() -> None:
    """What was told comes back with the rule."""
    day = Day(Each("LEAK", 0))
    assert len(day.goes(0.25, {"a": True})) == 1
    again = Day(Each("LEAK", 0, told=set(day.rule.told)))
    assert again.goes(60, {"a": True}) == []
