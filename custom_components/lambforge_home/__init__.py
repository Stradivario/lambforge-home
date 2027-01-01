"""Lambforge Home: see your home from anywhere, only what you choose."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .address import parse_address
from .connection import Connection, Revoked
from .const import CONF_ENTITIES, CONF_SERVER, CONF_TOKEN
from .house import HouseSetup
from .shown import Shown

type LambforgeHomeEntry = ConfigEntry[Connection]


async def async_setup_entry(hass: HomeAssistant, entry: LambforgeHomeEntry) -> bool:
    """Start the connection. It lives as long as the entry is loaded."""
    setup = HouseSetup(hass, entry.entry_id)
    await setup.load()
    connection = Connection(
        hass,
        async_get_clientsession(hass),
        # checked again: the rule holds for what was stored, too
        parse_address(entry.data[CONF_SERVER]),
        entry.data[CONF_TOKEN],
        Shown(hass, entry.options.get(CONF_ENTITIES, [])),
        setup,
    )
    entry.runtime_data = connection

    async def keep() -> None:
        try:
            await connection.run()
        except Revoked:
            # stop, and let the person connect it again if they want to
            entry.async_start_reauth(hass)

    entry.async_create_background_task(hass, keep(), "lambforge_home connection")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LambforgeHomeEntry) -> bool:
    """Nothing to take down: the connection ends with the entry."""
    return True


async def async_remove_entry(hass: HomeAssistant, entry: LambforgeHomeEntry) -> None:
    """How the page looked goes with it."""
    await HouseSetup(hass, entry.entry_id).remove()
