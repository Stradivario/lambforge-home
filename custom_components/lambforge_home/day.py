"""The last day of what was chosen, as the recorder of this home remembers it.

Read when somebody asks for it, sent, and forgotten: nothing of it is kept here.
Only of what is shown anyway (`Shown.visible`), and only what is shown of it: the
state, and what a thermostat measures.

Numbers are taken every five minutes, from the statistics that Home Assistant
makes for itself: one short question for all of them, whatever the size of the
database. Everything else, and a number without statistics, is read from its
states, one thing at a time, so that whoever looks at the history of Home
Assistant meanwhile does not wait for us.

What was not known is said to be unknown. It is never a zero, and never the value
before it.
"""

import asyncio
from collections.abc import Iterable
from datetime import datetime, timedelta
import logging
import math
from types import ModuleType
from typing import Any, Final, NamedTuple

from homeassistant.const import (
    COMPRESSED_STATE_ATTRIBUTES,
    COMPRESSED_STATE_LAST_UPDATED,
    COMPRESSED_STATE_STATE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, split_entity_id
from homeassistant.helpers.importlib import async_import_module
from homeassistant.util import dt as dt_util

from .const import (
    DAY_BYTES,
    DAY_COARSER,
    DAY_MAX_CHANGES,
    DAY_MINUTES,
    DAY_STEP,
    DAY_WITHIN,
)
from .shown import Shown, climate_of, compact, cut, measures

_LOGGER = logging.getLogger(__name__)

_RECORDER: Final = "homeassistant.components.recorder"
_NUMBERS: Final = {"sensor", "number", "input_number"}
_MISSING: Final = {STATE_UNKNOWN, STATE_UNAVAILABLE, "none", ""}


class NoDay(Exception):
    """There is no day to tell; the code says why."""

    def __init__(self, problem: str) -> None:
        """NO_RECORDER, BUSY or FAILED: `DAY_PROBLEMS` of the server."""
        super().__init__(problem)
        self.problem = problem


class Numbers(list[float | None]):
    """What it measured, every five minutes of the day; None = not known."""


# From which minute of the day -> what it was. Before the first one it is not known.
type Changes = list[tuple[int, str | None]]
# Of a thing: its state (None), or something that a thermostat says besides it.
type Of = tuple[str, str | None]
type Day = dict[Of, Changes | Numbers]
type Gaps = list[tuple[int, int]]


class _Recorder(NamedTuple):
    """The parts of the recorder we read with; loaded only when it is there."""

    core: ModuleType
    history: ModuleType
    statistics: ModuleType
    schema: ModuleType
    util: ModuleType


async def _recorder(hass: HomeAssistant) -> _Recorder:
    if "recorder" not in hass.config.components:
        raise NoDay("NO_RECORDER")
    try:
        core, history, statistics, schema, util = [
            await async_import_module(hass, name)
            for name in (
                _RECORDER,
                f"{_RECORDER}.history",
                f"{_RECORDER}.statistics",
                f"{_RECORDER}.db_schema",
                f"{_RECORDER}.util",
            )
        ]
    except ImportError as error:
        raise NoDay("NO_RECORDER") from error
    instance = core.get_instance(hass)
    # the database is being changed for a new version of Home Assistant
    if instance.migration_in_progress or not instance.async_db_ready.done():
        raise NoDay("BUSY")
    return _Recorder(core, history, statistics, schema, util)


# --- what a day is made of; all of it without the home ---


def _rounded(value: float) -> float:
    """Return it as short as the page can use it: 1723, 21.4, 0.413."""
    size = abs(value)
    digits = 0 if size >= 100 else 1 if size >= 10 else 2 if size >= 1 else 3
    short = round(value, digits)
    return int(short) if short == int(short) else short


def _number(state: str | None) -> float | None:
    try:
        value = float(state) if state is not None else None
    except ValueError:
        return None
    return value if value is not None and math.isfinite(value) else None


def _known(state: str) -> str | None:
    return None if state.lower() in _MISSING else cut(state)


def merged(changes: Iterable[tuple[int, str | None]]) -> Changes:
    """Only what really changes; of one minute the last."""
    result: Changes = []
    for minute, said in changes:
        if result and result[-1][0] == minute:
            result.pop()
        if said != (result[-1][1] if result else None):
            result.append((minute, said))
    return result


def every(step: int, changes: Changes, last: int) -> list[str | None]:
    """What it was at every `step` minutes, whatever was in between."""
    result: list[str | None] = []
    now, at = None, 0
    for minute in range(0, last + 1, step):
        while at < len(changes) and changes[at][0] <= minute:
            now = changes[at][1]
            at += 1
        result.append(now)
    return result


def _thinner(step: int, changes: Changes, last: int) -> Changes:
    return merged(
        (i * step, said) for i, said in enumerate(every(step, changes, last))
    )


def without(of_one: Changes | Numbers, gaps: Gaps) -> Changes | Numbers:
    """While Home Assistant was off nothing was known, whatever it was before."""
    for begins, ends in gaps:
        if isinstance(of_one, Numbers):
            of_one = Numbers(
                None if begins <= i * DAY_STEP < ends else value
                for i, value in enumerate(of_one)
            )
            continue
        back = next(
            (said for minute, said in reversed(of_one) if minute <= ends), None
        )
        of_one = merged(
            [
                *(one for one in of_one if one[0] < begins),
                (begins, None),
                (ends, back),
                *(one for one in of_one if one[0] > ends),
            ]
        )
    return of_one


def _series(of: Of, said: Changes | Numbers) -> dict[str, Any]:
    entity_id, field = of
    return {
        "id": entity_id,
        **({"field": field} if field else {}),
        **(
            {"numbers": said}
            if isinstance(said, Numbers)
            else {"at": [at for at, _ in said], "states": [one for _, one in said]}
        ),
    }


def fitted(
    day: Day, last: int, most: int = DAY_BYTES
) -> tuple[list[dict[str, Any]], int, bool]:
    """Return the day, the step of its numbers, and whether all of it is in it.

    Too big for one message: first the numbers get coarser, then everything, and
    at the very end what takes most is left out.
    """

    def made(step: int, thinner: bool = False) -> list[dict[str, Any]]:
        return [
            _series(
                of,
                Numbers(said[:: step // DAY_STEP])
                if isinstance(said, Numbers)
                else _thinner(step, said, last)
                if thinner
                else said,
            )
            for of, said in day.items()
            # nothing is known of it: that is said by not naming it
            if any(one is not None for one in said)
        ]

    def size(what: Any) -> int:
        return len(compact(what))

    for step in (DAY_STEP, *DAY_COARSER):
        series = made(step)
        if size(series) <= most:
            return series, step, True
    series = sorted(made(step, thinner=True), key=size)
    whole = True
    while size(series) > most:
        series.pop()
        whole = False
    return series, step, whole


# --- what is read; each of these runs where the recorder wants it ---


def _gaps(hass: HomeAssistant, recorder: _Recorder, start: datetime) -> Gaps:
    """When Home Assistant did not run. Of a power cut it does not know."""
    runs = recorder.schema.RecorderRuns
    with recorder.util.session_scope(hass=hass, read_only=True) as session:
        rows = (
            session.query(runs.start, runs.end)
            .filter((runs.end.is_(None)) | (runs.end > start))
            .order_by(runs.start)
            .all()
        )
    gaps: Gaps = []
    ran_until = start
    for begins, ends in rows:
        begins = _utc(begins)
        if begins - ran_until >= timedelta(minutes=DAY_STEP):
            gaps.append((_minute(ran_until, start), _minute(begins, start)))
        if ends is None:
            break
        ran_until = max(ran_until, _utc(ends))
    return gaps


def _utc(at: datetime) -> datetime:
    """Some databases give it back without saying that it is UTC."""
    return at if at.tzinfo else at.replace(tzinfo=dt_util.UTC)


def _minute(at: datetime, start: datetime) -> int:
    return max(0, int((at - start).total_seconds() // 60))


def _measured(
    hass: HomeAssistant,
    recorder: _Recorder,
    ids: set[str],
    start: datetime,
    last: int,
) -> Day:
    """Return the numbers Home Assistant makes statistics of, all at once."""
    begins = start.timestamp()
    said: dict[str, dict[int, float]] = {}
    for one, rows in recorder.statistics.statistics_during_period(
        hass, start, None, ids, "5minute", None, {"mean", "state"}
    ).items():
        said[one] = {
            int((row["start"] - begins) // 60 // DAY_STEP): value
            for row in rows
            # what is counted up has a state, and no mean
            if (value := _mean(row)) is not None
        }
    # the last minutes are not in the statistics yet: it is as it was before them
    until = max((i for of_one in said.values() for i in of_one), default=0)
    return {
        (one, None): Numbers(
            None if (value := of_one.get(min(i, until))) is None else _rounded(value)
            for i in range(last // DAY_STEP + 1)
        )
        for one, of_one in said.items()
        if of_one
    }


def _mean(row: Any) -> float | None:
    mean = row.get("mean")
    return row.get("state") if mean is None else mean


def _remembered(
    hass: HomeAssistant,
    recorder: _Recorder,
    entity_id: str,
    start: datetime,
    last: int,
) -> Day:
    """Return what one thing was, by its states."""
    domain = split_entity_id(entity_id)[0]
    rows = recorder.history.get_significant_states(
        hass,
        start,
        None,
        [entity_id],
        no_attributes=not measures(domain),
        compressed_state_format=True,
    ).get(entity_id, [])
    begins = start.timestamp()
    said: dict[str | None, list[tuple[int, str | None]]] = {None: []}
    for row in rows:
        at = int((row[COMPRESSED_STATE_LAST_UPDATED] - begins) // 60)
        at = min(last, max(0, at))
        state = _known(row[COMPRESSED_STATE_STATE])
        said[None].append((at, state))
        attributes = row.get(COMPRESSED_STATE_ATTRIBUTES) or {}
        for field, value in (climate_of(domain, attributes) or {}).items():
            # what does not answer measures nothing, whatever it said before
            known = None if state is None or value is None else str(value)
            said.setdefault(field, []).append((at, known))
    return {
        (entity_id, field): _as_series(
            of_it, last, may_measure=domain in _NUMBERS or field is not None
        )
        for field, of_it in said.items()
    }


def _as_series(said: Changes, last: int, *, may_measure: bool) -> Changes | Numbers:
    """Return numbers as they were every five minutes, the rest when it changed."""
    known = {one for _, one in said if one is not None}
    if may_measure and known and all(_number(one) is not None for one in known):
        return Numbers(
            None if (value := _number(one)) is None else _rounded(value)
            for one in every(DAY_STEP, said, last)
        )
    changes = merged(said)
    return (
        _thinner(DAY_STEP, changes, last)
        if len(changes) > DAY_MAX_CHANGES
        else changes
    )


async def read_day(hass: HomeAssistant, shown: Shown) -> dict[str, Any]:
    """Read the last day. Raises NoDay.

    What could not be read in time is left out, and `whole` says so.
    """
    recorder = await _recorder(hass)
    now = dt_util.utcnow()
    step = DAY_STEP * 60
    start = dt_util.utc_from_timestamp(
        now.timestamp() // step * step
    ) - timedelta(minutes=DAY_MINUTES)
    last = _minute(now, start)
    job = recorder.core.get_instance(hass).async_add_executor_job
    ids = shown.visible()
    day: Day = {}
    gaps: Gaps = []
    whole = True
    try:
        async with asyncio.timeout(DAY_WITHIN):
            gaps = await job(_gaps, hass, recorder, start)
            if sensors := {one for one in ids if split_entity_id(one)[0] == "sensor"}:
                day |= await job(_measured, hass, recorder, sensors, start, last)
            for one in ids:
                if (one, None) not in day:
                    day |= await job(_remembered, hass, recorder, one, start, last)
    except TimeoutError:
        whole = False
    except Exception as error:  # noqa: BLE001
        # its database is broken, or this Home Assistant keeps it another way: that
        # is no reason to lose the connection. The text of an error may hold
        # something of the home, so only its kind is said
        _LOGGER.warning("The last day could not be read: %s", type(error).__name__)
        raise NoDay("FAILED") from None
    series, step, fits = await hass.async_add_executor_job(
        fitted, {of: without(said, gaps) for of, said in day.items()}, last
    )
    return {
        "from": start.isoformat(),
        "minutes": last,
        "step": step,
        "whole": whole and fits,
        "series": series,
    }
