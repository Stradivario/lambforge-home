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
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig

from .address import InsecureAddress, InvalidAddress, parse_address
from .api import CannotConnect, Refused, pair
from .const import (
    CONF_CODE,
    CONF_ENTITIES,
    CONF_HOME_ID,
    CONF_SERVER,
    CONF_TOKEN,
    DEFAULT_SERVER,
    DOMAIN,
    DOMAINS,
    MAX_ENTITIES,
)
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
    """Which entities may be seen. None, until the person says so."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the choice, and keep it here in Home Assistant."""
        errors: dict[str, str] = {}
        refused: list[str] = []
        chosen = self.config_entry.options.get(CONF_ENTITIES, [])
        if user_input is not None:
            # an emptied field does not come at all
            chosen = user_input.get(CONF_ENTITIES, [])
            refused = [one for one in chosen if not may_be_shown(self.hass, one)]
            if refused:
                errors[CONF_ENTITIES] = "left_out"
            elif len(chosen) > MAX_ENTITIES:
                errors[CONF_ENTITIES] = "too_many"
            else:
                return self.async_create_entry(data={CONF_ENTITIES: chosen})
        schema = probatio.Schema(
            {
                probatio.Optional(CONF_ENTITIES): EntitySelector(
                    EntitySelectorConfig(
                        multiple=True, filter=[{"domain": list(DOMAINS)}]
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, {CONF_ENTITIES: chosen}
            ),
            errors=errors,
            description_placeholders={
                "max": str(MAX_ENTITIES),
                "entities": ", ".join(refused),
            },
        )
