"""The last day: what of it leaves the home, and what is said when it is not known."""

import asyncio
from datetime import datetime, timedelta
import json
from time import sleep
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
)
from sqlalchemy.exc import OperationalError

from custom_components.lambforge_home import day as day_module
from custom_components.lambforge_home.const import CONF_ENTITIES
from custom_components.lambforge_home.day import (
    NoDay,
    Numbers,
    every,
    fitted,
    merged,
    read_day,
    without,
)
from custom_components.lambforge_home.shown import Shown
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.db_schema import RecorderRuns
from homeassistant.components.recorder.util import session_scope
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import FakeServer

LAST = 1442


@pytest.fixture(autouse=True)
def _custom(recorder_db_url: str, enable_custom_integrations: None) -> None:
    """As everywhere, but the database has to be there before Home Assistant."""


def _of(answer: dict[str, Any], entity_id: str, field: str | None = None) -> Any:
    return next(
        (
            one
            for one in answer["series"]
            if one["id"] == entity_id and one.get("field") == field
        ),
        None,
    )


def _was(hass: HomeAssistant, at: datetime, entity_id: str, state: str, **more: Any):
    hass.states.async_set(entity_id, state, more, timestamp=at.timestamp())


# --- without a home ---


def test_only_what_changes_is_said() -> None:
    """Of one minute the last, and nothing twice."""
    assert merged([(0, None), (3, "on"), (3, "off"), (9, "off"), (12, "on")]) == [
        (3, "off"),
        (12, "on"),
    ]
    assert merged([(0, "on"), (5, None), (6, None), (7, "on")]) == [
        (0, "on"),
        (5, None),
        (7, "on"),
    ]


def test_every_few_minutes() -> None:
    """What it was then; before the first change it is not known."""
    assert every(5, [(3, "1"), (10, "2"), (11, "3")], 17) == [None, "1", "2", "3"]


def test_while_it_was_off_nothing_is_known() -> None:
    """And after it what was before comes back, if nothing else was said."""
    assert without([(0, "on")], [(10, 20)]) == [(0, "on"), (10, None), (20, "on")]
    assert without([(0, "on"), (12, "off"), (25, "on")], [(10, 20)]) == [
        (0, "on"),
        (10, None),
        (20, "off"),
        (25, "on"),
    ]
    assert without([(30, "on")], [(0, 20)]) == [(30, "on")]
    assert without(Numbers([1, 2, 3, 4]), [(5, 15)]) == [1, None, None, 4]


def test_a_day_fits_in_one_message() -> None:
    """Coarser first; only what can not be helped is left out, and it is said."""
    numbers = {
        (f"sensor.{i}", None): Numbers([1000 + n for n in range(289)])
        for i in range(9)
    }
    lamp = {("light.a", None): [(n, str(n % 2)) for n in range(0, 200)]}
    whole = {**numbers, **lamp}
    series, step, fits = fitted(whole, LAST)
    assert (len(series), step, fits) == (10, 5, True)
    series, step, fits = fitted(whole, LAST, most=10_000)
    assert (len(series), step, fits) == (10, 10, True)
    assert series[0]["numbers"][:3] == [1000, 1002, 1004]
    # the lamp is as exact as before
    assert len(series[-1]["at"]) == 200
    series, step, fits = fitted(whole, LAST, most=3_000)
    assert (len(series), step, fits) == (10, 30, True)
    series, step, fits = fitted(whole, LAST, most=1_000)
    assert step == 30
    assert not fits
    assert 0 < len(series) < 10
    # what is not known at all is not named
    nothing = {("light.a", None): [], ("sensor.a", None): Numbers([None, None])}
    assert fitted(nothing, LAST) == ([], 5, True)


# --- a home that remembers ---


@pytest.fixture
async def remembers(recorder_mock: Recorder, hass: HomeAssistant) -> Recorder:
    """A recorder that was there all the time."""

    def was_on() -> None:
        with session_scope(hass=hass) as session:
            session.query(RecorderRuns).update(
                {RecorderRuns.start: dt_util.utcnow() - timedelta(days=3)}
            )

    await recorder_mock.async_add_executor_job(was_on)
    return recorder_mock


async def test_what_was_and_when(remembers: Recorder, hass: HomeAssistant) -> None:
    """On and off by the minute, numbers every five, and nothing made up."""
    now = dt_util.utcnow()
    _was(hass, now - timedelta(hours=30), "light.hall", "on")
    _was(hass, now - timedelta(hours=10), "light.hall", "off")
    _was(hass, now - timedelta(hours=9, minutes=58), "light.hall", "on")
    _was(hass, now - timedelta(hours=2), "light.hall", "unavailable")
    # it came in the middle of the day
    _was(hass, now - timedelta(hours=12), "sensor.power", "1234.56")
    _was(hass, now - timedelta(hours=6), "sensor.power", "unknown")
    _was(hass, now - timedelta(hours=3), "sensor.power", "12.345")
    _was(hass, now - timedelta(hours=1), "sensor.covert", "4242")
    _was(hass, now - timedelta(hours=1), "sensor.word", "eco")
    _was(hass, now - timedelta(days=2), "sensor.old", "7")
    await async_wait_recording_done(hass)
    answer = await read_day(
        hass, Shown(hass, ["light.hall", "sensor.power", "sensor.word", "sensor.old"])
    )
    start = datetime.fromisoformat(answer["from"])
    assert start.minute % 5 == 0
    assert answer["whole"]
    assert answer["step"] == 5
    last = answer["minutes"]
    assert 1440 <= last < 1446

    lamp = _of(answer, "light.hall")
    assert lamp["states"] == ["on", "off", "on", None]
    assert lamp["at"][0] == 0
    off, on, gone = lamp["at"][1:]
    assert on - off == 2
    assert start + timedelta(minutes=gone) <= now - timedelta(hours=2)

    power = _of(answer, "sensor.power")["numbers"]
    assert len(power) == last // 5 + 1
    noon = (last - 12 * 60) // 5
    assert power[noon - 1] is None
    assert power[noon + 2] == 1235
    assert power[noon + 75] is None
    assert power[-1] == 12.3
    assert 0 not in power
    assert _of(answer, "sensor.word")["states"] == ["eco"]
    assert set(_of(answer, "sensor.old")["numbers"]) == {7}
    assert "covert" not in json.dumps(answer)


async def test_what_a_thermostat_measured(
    remembers: Recorder, hass: HomeAssistant
) -> None:
    """Its attributes change while its state does not; no other of them leaves."""
    now = dt_util.utcnow()
    more = {"temperature": 22, "preset_mode": "covert"}
    for hours, degrees, doing in (
        (9, 19.5, "heating"),
        (6, 20.5, "heating"),
        (3, 22, "idle"),
    ):
        _was(
            hass,
            now - timedelta(hours=hours),
            "climate.floor",
            "heat",
            current_temperature=degrees,
            hvac_action=doing,
            **more,
        )
    await async_wait_recording_done(hass)
    answer = await read_day(hass, Shown(hass, ["climate.floor"]))
    assert _of(answer, "climate.floor")["states"] == ["heat"]
    assert _of(answer, "climate.floor", "doing")["states"] == ["heating", "idle"]
    assert [*dict.fromkeys(_of(answer, "climate.floor", "temperature")["numbers"])] == [
        None,
        19.5,
        20.5,
        22,
    ]
    assert _of(answer, "climate.floor", "target")["numbers"][-1] == 22
    assert _of(answer, "climate.floor", "humidity") is None
    assert "covert" not in json.dumps(answer)


async def test_numbers_come_from_the_statistics(
    remembers: Recorder, hass: HomeAssistant
) -> None:
    """One question for all of them: their states are not read."""
    assert await async_setup_component(hass, "sensor", {})
    now = dt_util.utcnow()
    period = now.replace(
        minute=now.minute // 5 * 5, second=0, microsecond=0
    ) - timedelta(minutes=10)
    for seconds, watts in ((0, "100"), (150, "300")):
        _was(
            hass,
            period + timedelta(seconds=seconds),
            "sensor.power",
            watts,
            device_class="power",
            state_class="measurement",
            unit_of_measurement="W",
        )
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=period)
    await async_wait_recording_done(hass)
    with patch.object(day_module, "_remembered") as remembered:
        answer = await read_day(hass, Shown(hass, ["sensor.power"]))
    remembered.assert_not_called()
    numbers = _of(answer, "sensor.power")["numbers"]
    # the mean of these minutes; and the ones after them, not counted yet
    assert numbers[-3:] == [200, 200, 200]
    assert numbers[-4] is None


async def test_it_was_off_for_hours(remembers: Recorder, hass: HomeAssistant) -> None:
    """The lamp was on before and after; in between nobody knows."""
    now = dt_util.utcnow()
    _was(hass, now - timedelta(hours=30), "light.hall", "on")
    await async_wait_recording_done(hass)

    def was_off() -> None:
        with session_scope(hass=hass) as session:
            session.query(RecorderRuns).update(
                {RecorderRuns.start: now - timedelta(hours=4)}
            )
            session.add(
                RecorderRuns(
                    start=now - timedelta(days=2),
                    end=now - timedelta(hours=7),
                    created=now - timedelta(days=2),
                )
            )

    await remembers.async_add_executor_job(was_off)
    lamp = _of(await read_day(hass, Shown(hass, ["light.hall"])), "light.hall")
    assert lamp["states"] == ["on", None, "on"]
    _, gone, back = lamp["at"]
    assert back - gone == 180


async def test_why_there_is_no_day(remembers: Recorder, hass: HomeAssistant) -> None:
    """The database is being changed, or cleaned, or is slow."""
    hass.states.async_set("light.hall", "on")
    shown = Shown(hass, ["light.hall"])
    with (
        patch.object(remembers, "migration_in_progress", True),
        pytest.raises(NoDay, match="BUSY"),
    ):
        await read_day(hass, shown)
    broken = OperationalError("x", {}, Exception())
    with (
        patch.object(day_module, "_remembered", side_effect=broken),
        pytest.raises(NoDay, match="FAILED"),
    ):
        await read_day(hass, shown)
    with (
        patch.object(day_module, "DAY_WITHIN", 0.01),
        patch.object(day_module, "_remembered", side_effect=lambda *_: sleep(0.2)),
    ):
        answer = await read_day(hass, shown)
    assert answer["series"] == []
    assert not answer["whole"]


async def test_over_the_wire(
    remembers: Recorder, hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """All who ask while it is read share the next one, and the home goes on talking."""
    await async_wait_recording_done(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeBeat")
    reads = 0
    go = asyncio.Event()

    async def slowly(*args: Any) -> dict[str, Any]:
        nonlocal reads
        reads += 1
        await go.wait()
        return await read_day(*args)

    with patch(
        "custom_components.lambforge_home.connection.read_day", side_effect=slowly
    ):
        await server.ask("DAY", "q1")
        async with asyncio.timeout(5):
            while not reads:
                await asyncio.sleep(0.01)
        await server.ask("DAY", "q2")
        await server.ask("DAY", "q3")
        await server.ask("SNAPSHOT", "q4")
        # it answers other things meanwhile
        assert (await server.until("homeAnswer"))["id"] == "q4"
        assert server.count("homeRemembers") == 0
        go.set()
        last = await server.until("homeRemembers", 3)
    assert reads == 2
    assert last["id"] == "q3"
    assert last["problem"] is None
    # the temperature came a moment ago, after the last five minutes
    said = {one["id"] for one in last["day"]["series"]}
    assert "light.hall" in said
    assert said <= set(entry.options[CONF_ENTITIES])
    for secret in ("covert", "Covert", "4242", "ecret"):
        assert secret not in "\n".join(server.received)


async def test_a_home_without_a_recorder(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """It says so; and a home that was disconnected stops."""
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeBeat")
    await server.ask("DAY", "q1")
    answer = await server.until("homeRemembers")
    assert answer == {"id": "q1", "problem": "NO_RECORDER", "day": None}
    server.revoked = True
    await server.ask("DAY", "q2")
    async with asyncio.timeout(5):
        while not hass.config_entries.flow.async_progress():
            await asyncio.sleep(0.01)
