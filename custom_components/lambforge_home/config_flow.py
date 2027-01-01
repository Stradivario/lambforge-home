"""Connecting this home with a code, and choosing what may be seen."""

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
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
)

from .address import InsecureAddress, InvalidAddress, parse_address
from .api import CannotConnect, Refused, pair
from .const import (
    CONF_ADD,
    CONF_CODE,
    CONF_DECLINED,
    CONF_ENTITIES,
    CONF_HOME_ID,
    CONF_SERVER,
    CONF_TOKEN,
    DEFAULT_SERVER,
    DOMAIN,
    DOMAINS,
    MAX_ENTITIES,
    MAX_PROPOSED,
)
from .propose import NOTHING, Proposal, news, propose
from .shown import may_be_shown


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
        What was chosen and how the page looks belong to the entry, and stay.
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


class ChooseFlow(OptionsFlowWithReload):
    """Which entities may be seen. None, until the person says so.

    A proposal is only a list that is filled in already: it is here, in the form,
    and nothing of it is kept or sent before the person submits it.
    """

    # what was put in the list for them in this flow
    _offered: frozenset[str] = frozenset()
    # the summary above the list, the same when the form comes back
    _summary: dict[str, str] = {}

    @property
    def _chosen(self) -> list[str]:
        return list(self.config_entry.options.get(CONF_ENTITIES, []))

    @property
    def _declined(self) -> set[str]:
        return set(self.config_entry.options.get(CONF_DECLINED, []))

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask how to begin, or show what is chosen."""
        if self._chosen:
            return await self.async_step_choose()
        return self.async_show_menu(step_id="init", menu_options=["propose", "choose"])

    async def async_step_propose(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what is worth seeing, for the person to confirm."""
        if user_input is not None:
            return self._keep("propose", user_input)
        proposal = await propose(self.hass)
        if not proposal.found:
            return self._form("choose", [], errors={"base": "nothing_found"})
        return self._offer("propose", [], proposal)

    async def async_step_choose(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the list as it is; new things are added to it only when asked."""
        new = await self._news(self._chosen)
        if user_input is None:
            return self._form("choose", self._chosen, new=len(new.found))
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
        self, step: str, chosen: list[str], proposal: Proposal
    ) -> ConfigFlowResult:
        """Put it in the list, with a summary above."""
        offer = proposal.first(min(MAX_PROPOSED, max(0, MAX_ENTITIES - len(chosen))))
        self._offered = frozenset(offer.found)
        self._summary = _counts(offer)
        return self._form(step, [*chosen, *offer.found])

    async def _news(self, chosen: list[str]) -> Proposal:
        """What could be added. What was taken away once is not pushed again."""
        if not self._chosen:
            return NOTHING
        proposal = news(self.hass, await propose(self.hass), chosen)
        return proposal.without(self._declined | (set(self._chosen) - set(chosen)))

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
        return self.async_create_entry(data=data)

    def _form(
        self,
        step: str,
        entities: list[str],
        *,
        errors: dict[str, str] | None = None,
        refused: list[str] | None = None,
        new: int = 0,
    ) -> ConfigFlowResult:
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
                "entities": ", ".join(refused or []),
                **self._summary,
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
                "lights": ("LIGHT",),
                "contacts": ("CONTACT",),
                "heating": ("HEAT",),
                "sun": ("SOLAR",),
                "battery": ("BATTERY",),
                "grid": ("GRID",),
                "load": ("LOAD",),
                "water": ("WATER",),
            }.items()
        },
    }
