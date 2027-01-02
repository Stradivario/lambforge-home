"""Connecting this home with a code, choosing what may be seen and what is told."""

import asyncio
from collections.abc import Mapping
from typing import Any

import probatio

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    FlowType,
    OptionsFlowWithReload,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TimeSelector,
)
from homeassistant.util.unit_conversion import TemperatureConverter

from . import ask, guess
from .address import InsecureAddress, InvalidAddress, parse_address
from .api import CannotConnect, Refused, pair
from .connection import Connection
from .const import (
    CONF_ADD,
    CONF_BATTERY,
    CONF_CODE,
    CONF_COLD,
    CONF_DANGER,
    CONF_DECLINED,
    CONF_DEVICES,
    CONF_ENTITIES,
    CONF_GRID,
    CONF_HINTS,
    CONF_HOME_ID,
    CONF_LEFT,
    CONF_LONG,
    CONF_OPEN,
    CONF_QUIET,
    CONF_RAIN,
    CONF_SERVER,
    CONF_START,
    CONF_TELL,
    CONF_TOKEN,
    CONF_WARM,
    CONF_WATER,
    DEFAULT_SERVER,
    DOMAIN,
    DOMAINS,
    MAX_ENTITIES,
    MAX_PROPOSED,
)
from .propose import NOTHING, Proposal, news, propose
from .shown import may_be_shown
from .tell import (
    ALARMS,
    chosen_lights,
    chosen_openings,
    chosen_runners,
    chosen_temperatures,
)


class LambforgeHomeConfigFlow(ConfigFlow, domain=DOMAIN):
    """A code from the page becomes the token of this home."""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "ChooseFlow":
        """Choose what may be seen."""
        return ChooseFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connect for the first time."""
        return await self._async_pair("user", DEFAULT_SERVER, user_input)

    async def async_on_create_entry(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """Connected: go on with what may be seen, in the same window."""
        flow = await self.hass.config_entries.options.async_init(
            result["result"].entry_id
        )
        result["next_flow"] = (FlowType.OPTIONS_FLOW, flow["flow_id"])
        return result

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The home was disconnected on the page."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connect again, with a new code."""
        server = self._get_reauth_entry().data[CONF_SERVER]
        return await self._async_pair("reauth_confirm", server, user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Move to another server, or to another account of the same one."""
        server = self._get_reconfigure_entry().data[CONF_SERVER]
        return await self._async_pair("reconfigure", server, user_input)

    def _known_entry(self) -> ConfigEntry | None:
        """Return the entry that is connected anew, when there is one."""
        if self.source == SOURCE_REAUTH:
            return self._get_reauth_entry()
        if self.source == SOURCE_RECONFIGURE:
            return self._get_reconfigure_entry()
        return None

    def _connect_anew(
        self, entry: ConfigEntry, title: str, data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Put the new home in the place of the old one.

        For the server it is a home it has never seen, so its id is another one.
        What was chosen, what is told and how the page looks belong to the entry,
        and stay.
        """
        flows = self.hass.config_entries.flow
        for flow in flows.async_progress_by_handler(DOMAIN):
            # it was asked to connect again, and now it is
            if flow["flow_id"] != self.flow_id:
                flows.async_abort(flow["flow_id"])
        return self.async_update_reload_and_abort(
            entry, unique_id=data[CONF_HOME_ID], title=title, data=data
        )

    async def _async_pair(
        self, step: str, server: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        reason = ""
        if user_input is not None:
            try:
                at = parse_address(user_input[CONF_SERVER])
                home = await pair(
                    async_get_clientsession(self.hass),
                    at,
                    user_input[CONF_CODE],
                    "bg" if self.hass.config.language == "bg" else "en",
                )
            except InvalidAddress:
                errors[CONF_SERVER] = "invalid_address"
            except InsecureAddress:
                errors[CONF_SERVER] = "insecure_address"
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except Refused as error:
                errors[CONF_CODE] = "refused"
                reason = str(error)
            else:
                data = {
                    CONF_SERVER: at.address,
                    CONF_HOME_ID: home.id,
                    CONF_TOKEN: home.token,
                }
                if entry := self._known_entry():
                    return self._connect_anew(entry, home.name, data)
                await self.async_set_unique_id(home.id)
                return self.async_create_entry(title=home.name, data=data)
        typed = user_input or {}
        return self.async_show_form(
            step_id=step,
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_CODE, default=typed.get(CONF_CODE, probatio.UNDEFINED)
                    ): str,
                    probatio.Required(
                        CONF_SERVER, default=typed.get(CONF_SERVER, server)
                    ): str,
                }
            ),
            errors=errors,
            description_placeholders={"reason": reason, "server": server},
        )


# What may be told, in the order of the form.
TELLS = (
    CONF_DANGER,
    CONF_LEFT,
    CONF_RAIN,
    CONF_OPEN,
    CONF_COLD,
    CONF_WARM,
    CONF_GRID,
    CONF_BATTERY,
    CONF_WATER,
    CONF_DEVICES,
    CONF_LONG,
    CONF_START,
)
# A server of before protocol 6 knows only these.
FIRST_TELLS = (CONF_LEFT, CONF_RAIN, CONF_GRID, CONF_BATTERY, CONF_WATER)
ALARM_KINDS = [kind for kinds in ALARMS.values() for kind in kinds]
QUIET_FROM, QUIET_TO = "quiet_from", "quiet_to"
# What the first form is filled in with: most people sleep then.
QUIET = {"from": "22:00:00", "to": "07:00:00"}
LIMIT = 20
OPEN_MINUTES, LONG_MINUTES = 30, 180
# In degrees Celsius; asked in the unit of this home.
COLD, WARM = 15, 30
# What has to be picked for each that was turned on.
NEEDED = {
    CONF_LEFT: "left_people",
    CONF_RAIN: "rain_weather",
    CONF_GRID: "grid_by",
    CONF_BATTERY: "battery_by",
    CONF_WATER: "water_by",
    CONF_DANGER: "danger_by",
    CONF_OPEN: "open_by",
    CONF_COLD: "cold_by",
    CONF_WARM: "warm_by",
    CONF_LONG: "long_by",
}
# The numbers of the second form, and what each is when it was emptied.
NUMBERS = {
    "battery_limit": LIMIT,
    "water_limit": LIMIT,
    "open_minutes": OPEN_MINUTES,
    "long_minutes": LONG_MINUTES,
}


class ChooseFlow(OptionsFlowWithReload):
    """Which entities may be seen, and what the home tells by itself.

    Nothing of either, until the person says so.

    A proposal is only a list that is filled in already: it is here, in the form,
    and nothing of it is kept or sent before the person submits it.
    """

    # what was put in the list for them in this flow
    _offered: frozenset[str] = frozenset()
    # the summary above the list, the same when the form comes back
    _summary: dict[str, str] = {}
    _names: dict[str, str] = {}
    # what was turned on in the first of the two forms about telling
    _wanted: tuple[str, ...] = ()
    _quiet: dict[str, str] = {}
    # the question to the AI, which the person looks at before it is sent
    _asked: ask.Asked | None = None
    _asking: asyncio.Task[None] | None = None
    _arranged: ask.Arranged | None = None
    # why there is no answer: an error of the form
    _unanswered: str = "ask_failed"

    @property
    def _connection(self) -> Connection | None:
        running = getattr(self.config_entry, "runtime_data", None)
        return running.connection if running else None

    @property
    def _chosen(self) -> list[str]:
        return list(self.config_entry.options.get(CONF_ENTITIES, []))

    @property
    def _declined(self) -> set[str]:
        return set(self.config_entry.options.get(CONF_DECLINED, []))

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask how to begin, or what to change."""
        if self._chosen:
            return await self.async_step_change()
        return self.async_show_menu(
            step_id="init", menu_options=["propose", *await self._ask(), "choose"]
        )

    async def async_step_change(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Something is chosen: ask which of it to change."""
        return self.async_show_menu(
            step_id="change", menu_options=["choose", *await self._ask(), "tell"]
        )

    # --- Arrange with AI (ask.py) ---

    async def _ask(self) -> list[str]:
        """Offered only when the server says that it can."""
        connection = self._connection
        return ["ask"] if connection and await connection.can_ask() else []

    async def async_step_ask(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Say what would be sent. Only the button of this form sends it."""
        if user_input is not None and self._asked:
            return await self.async_step_asking()
        self._asked = await ask.ask_about(self.hass)
        if self._asked is None:
            self._unanswered = "nothing_found"
            return await self.async_step_by_rules()
        return self.async_show_form(
            step_id="ask",
            data_schema=probatio.Schema({}),
            description_placeholders={
                "server": self.config_entry.data[CONF_SERVER],
                "count": str(len(self._asked.things)),
            },
        )

    async def async_step_asking(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait for the answer; the server and the connection both end the wait."""
        if self._asking is None:
            self._asking = self.hass.async_create_task(self._arrange())
        if not self._asking.done():
            return self.async_show_progress(
                step_id="asking",
                progress_action="asking",
                progress_task=self._asking,
            )
        self._asking = None
        return self.async_show_progress_done(
            next_step_id="arranged" if self._arranged else "by_rules"
        )

    async def _arrange(self) -> None:
        # one press, one question
        asked, self._asked = self._asked, None
        connection = self._connection
        answer = await connection.ask(asked.question) if asked and connection else None
        if answer and answer.get("problem") == "TODAY":
            self._unanswered = "ask_today"
        if answer and not answer.get("problem"):
            self._arranged = await ask.arrange(self.hass, asked, answer.get("things"))

    async def async_step_arranged(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what it said, with the choice there is, for the person to confirm."""
        if user_input is not None or self._arranged is None:
            return self._keep("arranged", user_input or {})
        proposal = self._arranged.proposal
        if chosen := self._chosen:
            proposal = news(self.hass, proposal, chosen).without(
                self._declined | set(chosen)
            )
        offer = proposal.first(min(MAX_PROPOSED, max(0, MAX_ENTITIES - len(chosen))))
        there = [one for one in chosen if one in self._arranged.proposal.found]
        self._names = ask.names_of(self.hass, self._arranged, [*there, *offer.found])
        return self._offer("arranged", chosen, proposal)

    async def async_step_by_rules(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """No answer: say so, and go on with what we can tell without it."""
        if user_input is not None:
            return self._keep("by_rules", user_input)
        proposal = await propose(self.hass)
        if chosen := self._chosen:
            proposal = await self._news(chosen)
        return self._offer(
            "by_rules", chosen, proposal, errors={"base": self._unanswered}
        )

    @callback
    def async_remove(self) -> None:
        """The window was closed: nobody waits for the answer any more."""
        if self._asking:
            self._asking.cancel()

    async def async_step_propose(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what is worth seeing, for the person to confirm."""
        if user_input is not None:
            return self._keep("propose", user_input)
        proposal = await propose(self.hass)
        if not proposal.found:
            silent = len(proposal.silent)
            return self._form(
                "choose",
                [],
                errors=None if silent else {"base": "nothing_found"},
                silent=silent,
            )
        return self._offer("propose", [], proposal)

    async def async_step_choose(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the list as it is; new things are added to it only when asked."""
        new = await self._news(self._chosen)
        if user_input is None:
            return self._form(
                "choose", self._chosen, new=len(new.found), silent=len(new.silent)
            )
        if not user_input.get(CONF_ADD):
            return self._keep("choose", user_input, new=len(new.found))
        chosen = user_input.get(CONF_ENTITIES, [])
        return self._offer("more", chosen, await self._news(chosen))

    async def async_step_more(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the choice with what was added to it."""
        return self._keep("more", user_input or {})

    def _offer(
        self,
        step: str,
        chosen: list[str],
        proposal: Proposal,
        errors: dict[str, str] | None = None,
    ) -> ConfigFlowResult:
        """Put it in the list, with a summary above."""
        offer = proposal.first(min(MAX_PROPOSED, max(0, MAX_ENTITIES - len(chosen))))
        self._offered = frozenset(offer.found)
        self._summary = _counts(offer)
        return self._form(
            step, [*chosen, *offer.found], errors=errors, silent=len(offer.silent)
        )

    async def _news(self, chosen: list[str]) -> Proposal:
        """What could be added. What was taken away once is not pushed again."""
        if not self._chosen:
            return NOTHING
        proposal = news(self.hass, await propose(self.hass), chosen)
        return proposal.without(
            self._declined | set(self._chosen) | set(chosen)
        )

    def _keep(
        self, step: str, user_input: dict[str, Any], new: int = 0
    ) -> ConfigFlowResult:
        """Keep the choice here in Home Assistant."""
        # an emptied field does not come at all
        chosen = user_input.get(CONF_ENTITIES, [])
        refused = [one for one in chosen if not may_be_shown(self.hass, one)]
        if refused or len(chosen) > MAX_ENTITIES:
            return self._form(
                step,
                chosen,
                errors={CONF_ENTITIES: "left_out" if refused else "too_many"},
                refused=refused,
                new=new,
            )
        known = self._declined | self._offered | set(self._chosen)
        declined = sorted(known - set(chosen))
        data: dict[str, Any] = {CONF_ENTITIES: chosen}
        # with an empty choice everything starts over
        if chosen and declined:
            data[CONF_DECLINED] = declined
        if chosen and (tell := self.config_entry.options.get(CONF_TELL)):
            data[CONF_TELL] = tell
        said = {
            **self.config_entry.options.get(CONF_HINTS, {}),
            **(self._arranged.hints if self._arranged else {}),
        }
        if hints := ask.kept_hints(said, chosen):
            data[CONF_HINTS] = hints
        return self.async_create_entry(data=data)

    # --- what the home tells by itself ---

    async def async_step_tell(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask what to tell, and when to be quiet."""
        kept = self.config_entry.options.get(CONF_TELL, {})
        errors: dict[str, str] = {}
        if user_input is not None:
            self._wanted = tuple(one for one in TELLS if user_input.get(one))
            start, end = user_input.get(QUIET_FROM), user_input.get(QUIET_TO)
            self._quiet = {"from": start, "to": end} if start and end else {}
            if bool(start) != bool(end):
                errors[QUIET_TO if start else QUIET_FROM] = "both_times"
            errors |= self._missing()
            if not errors:
                if self._wanted:
                    return await self.async_step_tell_how()
                return self._keep_tell({})
        quiet = kept.get(CONF_QUIET, {}) if kept else QUIET
        now = user_input or {
            **{one: one in kept for one in TELLS},
            QUIET_FROM: quiet.get("from"),
            QUIET_TO: quiet.get("to"),
        }
        fields: dict[Any, Any] = {
            **{
                probatio.Optional(one, default=bool(now.get(one))): BooleanSelector()
                for one in TELLS
            },
            probatio.Optional(QUIET_FROM): TimeSelector(),
            probatio.Optional(QUIET_TO): TimeSelector(),
        }
        return self.async_show_form(
            step_id="tell",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(fields), now
            ),
            errors=errors,
            description_placeholders={"server": self.config_entry.data[CONF_SERVER]},
        )

    def _missing(self) -> dict[str, str]:
        """Why something of it can not be told here."""
        connection = self._connection
        if self._wanted and connection and connection.can_tell is False:
            return {"base": "old_server"}
        if connection and connection.can_tell_more is False:
            new = [one for one in self._wanted if one not in FIRST_TELLS]
            if new:
                return {one: "old_server" for one in new}
        chosen = self._chosen
        degrees = chosen_temperatures(self.hass, chosen)
        percents = guess.percents(self.hass, chosen)
        there = {
            CONF_LEFT: ("no_lights", chosen_lights(chosen)),
            CONF_RAIN: ("no_openings", chosen_openings(self.hass, chosen)),
            CONF_BATTERY: ("no_percents", percents),
            CONF_WATER: ("no_percents", percents),
            CONF_DANGER: ("no_alarms", guess.alarms(self.hass, ALARM_KINDS)),
            CONF_OPEN: ("no_openings", chosen_openings(self.hass, chosen)),
            CONF_COLD: ("no_degrees", degrees),
            CONF_WARM: ("no_degrees", degrees),
            CONF_DEVICES: ("nothing_chosen", chosen),
            CONF_LONG: ("no_runners", chosen_runners(self.hass, chosen)),
            CONF_START: ("nothing_chosen", chosen),
        }
        return {
            one: there[one][0]
            for one in self._wanted
            if one in there and not there[one][1]
        }

    async def async_step_tell_how(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask only what is needed for what was turned on, filled in already."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = {
                NEEDED[one]: "pick_one"
                for one in self._wanted
                if one in NEEDED and not user_input.get(NEEDED[one])
            }
            untold = self._untold(user_input.get("left_people", []))
            if untold:
                errors["left_people"] = "no_tracker"
            if not errors:
                return self._keep_tell(self._tell_of(user_input))
        else:
            untold = []
        return self.async_show_form(
            step_id="tell_how",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(self._tell_fields()),
                user_input or await self._tell_now(),
            ),
            errors=errors,
            description_placeholders={"people": ", ".join(untold)},
        )

    def _untold(self, people: list[str]) -> list[str]:
        """Who has nothing that says where they are."""
        return [
            state.name
            for one in people
            if one.startswith("person.")
            and (state := self.hass.states.get(one))
            and not state.attributes.get("device_trackers")
        ]

    def _tell_fields(self) -> dict[Any, Any]:
        def entities(*filters: dict[str, Any]) -> EntitySelector:
            return EntitySelector(
                EntitySelectorConfig(multiple=True, filter=list(filters))
            )

        def of(ids: list[str]) -> EntitySelector:
            return EntitySelector(
                EntitySelectorConfig(multiple=True, include_entities=ids)
            )

        percent = NumberSelector(
            NumberSelectorConfig(
                min=5,
                max=90,
                step=5,
                unit_of_measurement="%",
                mode=NumberSelectorMode.SLIDER,
            )
        )
        degrees = NumberSelector(
            NumberSelectorConfig(
                min=-40,
                max=212,
                step=0.5,
                unit_of_measurement=self.hass.config.units.temperature_unit,
                mode=NumberSelectorMode.BOX,
            )
        )
        minutes = NumberSelector(
            NumberSelectorConfig(
                min=1,
                max=24 * 60,
                step=1,
                unit_of_measurement="min",
                mode=NumberSelectorMode.BOX,
            )
        )
        chosen = self._chosen
        percents = guess.percents(self.hass, chosen)
        warmth = of(chosen_temperatures(self.hass, chosen))
        fields: dict[str, dict[str, Any]] = {
            CONF_LEFT: {
                "left_people": entities(
                    {"domain": ["person", "device_tracker"]},
                    {"domain": ["binary_sensor"], "device_class": ["presence"]},
                ),
                "left_besides": of(chosen_lights(chosen)),
            },
            CONF_RAIN: {
                "rain_weather": entities(
                    {"domain": ["weather"]},
                    {"domain": ["binary_sensor"], "device_class": ["moisture"]},
                ),
                "rain_besides": of(chosen_openings(self.hass, chosen)),
            },
            CONF_GRID: {
                "grid_by": entities(
                    {"domain": ["sensor"], "device_class": ["voltage"]},
                    {
                        "domain": ["binary_sensor"],
                        "device_class": list(guess.POWER_KINDS),
                    },
                ),
            },
            CONF_BATTERY: {"battery_by": of(percents), "battery_limit": percent},
            CONF_WATER: {"water_by": of(percents), "water_limit": percent},
            CONF_DANGER: {
                "danger_by": entities(
                    {"domain": ["binary_sensor"], "device_class": ALARM_KINDS}
                ),
            },
            CONF_OPEN: {
                "open_by": of(chosen_openings(self.hass, chosen)),
                "open_minutes": minutes,
            },
            CONF_COLD: {"cold_by": warmth, "cold_limit": degrees},
            CONF_WARM: {"warm_by": warmth, "warm_limit": degrees},
            CONF_DEVICES: {"devices_besides": of(chosen)},
            CONF_LONG: {
                "long_by": of(chosen_runners(self.hass, chosen)),
                "long_minutes": minutes,
            },
            CONF_START: {"start_quiet": BooleanSelector()},
        }
        return {
            probatio.Optional(name): selector
            for one in self._wanted
            for name, selector in fields[one].items()
        }

    async def _tell_now(self) -> dict[str, Any]:
        """What was kept, else what looks right."""
        hass, chosen = self.hass, self._chosen
        kept = self.config_entry.options.get(CONF_TELL, {})
        now: dict[str, Any] = {}
        for one in self._wanted:
            match one, kept.get(one):
                case "left", None:
                    now["left_people"] = guess.people(hass)
                case "rain", None:
                    now["rain_weather"] = guess.weather(hass)
                    now["rain_besides"] = await guess.not_of_the_house(
                        hass, chosen_openings(hass, chosen)
                    )
                case "grid", None:
                    now["grid_by"] = guess.grid(hass)
                case "battery", None:
                    now["battery_by"] = await guess.battery_of(hass, chosen)
                    now["battery_limit"] = LIMIT
                case "water", None:
                    now["water_by"] = await guess.water_of(hass, chosen)
                    now["water_limit"] = LIMIT
                case "danger", None:
                    now["danger_by"] = guess.alarms(hass, ALARM_KINDS)
                case "open", None:
                    now["open_by"] = chosen_openings(hass, chosen)
                    now["open_minutes"] = OPEN_MINUTES
                case "cold" | "warm", None:
                    now[f"{one}_by"] = guess.of_rooms(
                        hass, chosen_temperatures(hass, chosen)
                    )
                    now[f"{one}_limit"] = self._degrees(one)
                case "long", None:
                    # which of them should not run long, only the person knows
                    now["long_minutes"] = LONG_MINUTES
                case _, dict() as known:
                    now |= {f"{one}_{name}": value for name, value in known.items()}
        # what is not chosen any more can not be picked
        for name in (
            "left_besides",
            "rain_besides",
            "battery_by",
            "water_by",
            "open_by",
            "cold_by",
            "warm_by",
            "devices_besides",
            "long_by",
        ):
            if name in now:
                now[name] = [thing for thing in now[name] if thing in chosen]
        return now

    def _degrees(self, which: str) -> int:
        """Too cold, or too warm, for most; in the unit of this home."""
        return round(
            TemperatureConverter.convert(
                COLD if which == CONF_COLD else WARM,
                UnitOfTemperature.CELSIUS,
                self.hass.config.units.temperature_unit,
            )
        )

    def _tell_of(self, user_input: dict[str, Any]) -> dict[str, Any]:
        """Return it as tell.py reads it."""
        told: dict[str, Any] = {}
        for one in self._wanted:
            told[one] = {
                name.removeprefix(f"{one}_"): value
                for name, value in user_input.items()
                if name.startswith(f"{one}_")
            }
            if one in (CONF_LEFT, CONF_RAIN, CONF_DEVICES):
                # an emptied field does not come at all
                told[one].setdefault("besides", [])
            for name, usual in NUMBERS.items():
                whose, _, short = name.partition("_")
                if whose == one:
                    told[one][short] = round(told[one].get(short, usual))
            if one in (CONF_COLD, CONF_WARM):
                told[one].setdefault("limit", self._degrees(one))
        return told

    def _keep_tell(self, told: dict[str, Any]) -> ConfigFlowResult:
        """Keep it beside the choice, here in Home Assistant."""
        data = {**self.config_entry.options}
        data.pop(CONF_TELL, None)
        if told:
            data[CONF_TELL] = {**told, CONF_QUIET: self._quiet}
        return self.async_create_entry(data=data)

    def _form(
        self,
        step: str,
        entities: list[str],
        *,
        errors: dict[str, str] | None = None,
        refused: list[str] | None = None,
        new: int = 0,
        silent: int = 0,
    ) -> ConfigFlowResult:
        if silent and not errors:
            # said where Home Assistant says what is wrong; it stops nothing
            errors = {"base": "silent_one" if silent == 1 else "silent"}
        fields: dict[Any, Any] = {
            probatio.Optional(CONF_ENTITIES): EntitySelector(
                EntitySelectorConfig(multiple=True, filter=[{"domain": list(DOMAINS)}])
            )
        }
        if new:
            fields[probatio.Optional(CONF_ADD, default=False)] = BooleanSelector()
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(fields), {CONF_ENTITIES: entities}
            ),
            errors=errors or {},
            description_placeholders={
                "max": str(MAX_ENTITIES),
                "server": self.config_entry.data[CONF_SERVER],
                "new": str(new),
                "silent": str(silent),
                "entities": ", ".join(refused or []),
                **self._summary,
                **self._names,
            },
        )


def _counts(proposal: Proposal) -> dict[str, str]:
    """The numbers of the summary above the list."""
    return {
        "count": str(len(proposal.found)),
        "left": str(proposal.more),
        "rooms": str(proposal.count_rooms()),
        **{
            name: str(proposal.count(*kinds))
            for name, kinds in {
                "temperatures": ("TEMPERATURE", "HUMIDITY"),
                "lights": ("LIGHT", "LAMP"),
                "contacts": ("CONTACT",),
                "heating": ("HEAT",),
                "sun": ("SOLAR",),
                "battery": ("BATTERY",),
                "grid": ("GRID",),
                "load": ("LOAD",),
                "water": ("WATER", "WELL", "PUMP"),
                "machines": (
                    "GROW_LAMP",
                    "GROW_FAN",
                    "GROW_PUMP",
                    "GROW",
                    "WASHER",
                    "PRINTER",
                ),
            }.items()
        },
    }
