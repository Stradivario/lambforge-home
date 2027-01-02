"""Lambforge Home: see your home from anywhere, only what you choose."""

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from . import action
from .address import parse_address
from .connection import Connection, Revoked
from .const import (
    CONF_ENTITIES,
    CONF_HINTS,
    CONF_HOME_ID,
    CONF_SERVER,
    CONF_TELL,
    CONF_TOKEN,
    DOMAIN,
)
from .house import HouseSetup
from .shown import Shown
from .tell import Teller, Told

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass(frozen=True, slots=True)
class Running:
    """What lives as long as the entry is loaded."""

    connection: Connection
    teller: Teller


type LambforgeHomeEntry = ConfigEntry[Running]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Offer the action to the automations."""
    action.register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LambforgeHomeEntry) -> bool:
    """Start the connection. It lives as long as the entry is loaded."""
    setup = HouseSetup(hass, entry.entry_id)
    await setup.load()
    shown = Shown(
        hass, entry.options.get(CONF_ENTITIES, []), entry.options.get(CONF_HINTS)
    )
    connection = Connection(
        hass,
        async_get_clientsession(hass),
        # checked again: the rule holds for what was stored, too
        parse_address(entry.data[CONF_SERVER]),
        entry.data[CONF_TOKEN],
        shown,
        setup,
    )
    teller = Teller(
        hass,
        shown,
        setup,
        Told(hass, entry.entry_id),
        entry.options.get(CONF_TELL, {}),
        connection,
    )
    entry.runtime_data = Running(connection, teller)
    entry.async_on_unload(await teller.start(entry.data[CONF_HOME_ID]))

    async def keep() -> None:
        try:
            await connection.run()
        except Revoked:
            # stop, and let the person connect it again if they want to
            entry.async_start_reauth(hass)

    entry.async_create_background_task(hass, keep(), "lambforge_home connection")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LambforgeHomeEntry) -> bool:
    """Nothing to take down: the connection and the rules end with the entry."""
    return True


async def async_remove_entry(hass: HomeAssistant, entry: LambforgeHomeEntry) -> None:
    """How the page looked goes with it, and what was told."""
    await HouseSetup(hass, entry.entry_id).remove()
    await Told(hass, entry.entry_id).remove()
