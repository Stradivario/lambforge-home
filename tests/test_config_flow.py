"""Connecting with a code, connecting again, choosing."""

import asyncio
import logging

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lambforge_home.const import (
    CONF_CODE,
    CONF_ENTITIES,
    CONF_HOME_ID,
    CONF_SERVER,
    CONF_TOKEN,
    DEFAULT_SERVER,
    DOMAIN,
)
from custom_components.lambforge_home.house import HouseSetup
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import CODE, TOKEN, FakeServer


async def _start(hass: HomeAssistant) -> dict:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def test_a_code_becomes_a_home(
    hass: HomeAssistant, server: FakeServer, caplog: pytest.LogCaptureFixture
) -> None:
    """The token is kept here, nothing is chosen, nothing is logged."""
    caplog.set_level(logging.DEBUG)
    hass.config.language = "bg"
    form = await _start(hass)
    assert form["type"] is FlowResultType.FORM
    assert form["data_schema"]({CONF_CODE: "x"})[CONF_SERVER] == DEFAULT_SERVER

    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {CONF_CODE: CODE, CONF_SERVER: server.address}
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["title"] == "Test home"
    assert done["data"] == {
        CONF_SERVER: server.address,
        CONF_HOME_ID: "h1",
        CONF_TOKEN: TOKEN,
    }
    assert done["options"] == {}
    assert server.language == "bg"
    await server.until("homeRequests")
    assert CODE not in caplog.text
    assert TOKEN not in caplog.text

    again = await _start(hass)
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "single_instance_allowed"


async def test_what_can_go_wrong(hass: HomeAssistant, server: FakeServer) -> None:
    """Each says what it is, and the form stays."""
    form = await _start(hass)

    async def send(address: str) -> dict:
        return await hass.config_entries.flow.async_configure(
            form["flow_id"], {CONF_CODE: CODE, CONF_SERVER: address}
        )

    assert (await send("ftp://x"))["errors"] == {CONF_SERVER: "invalid_address"}
    plain = await send("http://home.example.com")
    assert plain["errors"] == {CONF_SERVER: "insecure_address"}
    assert server.received == []

    good, server.pairing = server.pairing, {
        "data": None,
        "errors": [{"message": "This code is not valid."}],
    }
    refused = await send(server.address)
    assert refused["errors"] == {CONF_CODE: "refused"}
    assert refused["description_placeholders"]["reason"] == "This code is not valid."

    for strange in ([], {"data": {"pairHome": {"id": 1}}}, {"errors": []}, "x"):
        server.pairing = strange
        assert (await send(server.address))["errors"] == {"base": "cannot_connect"}

    # a code is never carried on to another address
    server.status = 307
    assert (await send(server.address))["errors"] == {"base": "cannot_connect"}
    server.status = 500
    assert (await send(server.address))["errors"] == {"base": "cannot_connect"}
    assert (await send("http://127.0.0.1:1"))["errors"] == {"base": "cannot_connect"}

    server.status, server.pairing = 200, good
    assert (await send(server.address))["type"] is FlowResultType.CREATE_ENTRY
    await server.until("homeRequests")


async def test_connecting_again_keeps_the_choice(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """Revoked, a new code, and the home is there with what was chosen."""
    server.revoked = True
    await hass.config_entries.async_setup(entry.entry_id)
    flow = await _reauth(hass)
    assert flow["step_id"] == "reauth_confirm"
    connections = server.connections
    await hass.async_block_till_done()
    assert server.connections == connections  # it stopped trying

    server.revoked = False
    server.pairing["data"]["pairHome"] |= {"id": "h2", "name": "Again"}
    done = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_CODE: CODE, CONF_SERVER: server.address}
    )
    assert done["reason"] == "reauth_successful"
    assert (entry.unique_id, entry.title) == ("h2", "Again")
    assert entry.data[CONF_HOME_ID] == "h2"
    assert len(entry.options[CONF_ENTITIES]) == 2
    await server.until("homeRequests")


async def _arranged(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    """Keep how the page looks, as the connection does when it is asked to."""
    setup = {
        "parts": [
            {
                "kind": "HEAT",
                "id": "sensor.kitchen_temperature",
                "turned": False,
                "full": None,
            }
        ],
        "rooms": [],
        "known": None,
    }
    kept = HouseSetup(hass, entry.entry_id)
    assert await kept.keep(setup, entry.options[CONF_ENTITIES], []) is None
    return setup


async def test_connecting_again_keeps_how_the_page_looks(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """A new code after a revoke: the first answer has the choice and the setup."""
    setup = await _arranged(hass, entry)
    server.revoked = True
    await hass.config_entries.async_setup(entry.entry_id)
    flow = await _reauth(hass)
    server.revoked = False
    await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_CODE: CODE, CONF_SERVER: server.address}
    )
    await server.until("homeRequests")
    await server.ask("SNAPSHOT", "q")
    answer = await server.until("homeAnswer")
    assert len(answer["entities"]) == 2
    assert answer["setup"] == setup


async def test_moving_to_another_server(
    hass: HomeAssistant,
    server: FakeServer,
    other: FakeServer,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The choice and the setup go along; the old server hears nothing more."""
    caplog.set_level(logging.DEBUG)
    setup = await _arranged(hass, entry)
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests")
    form = await entry.start_reconfigure_flow(hass)
    assert form["step_id"] == "reconfigure"
    # where it is now, and the address in the field is the one that will see it
    assert form["description_placeholders"]["server"] == server.address
    assert form["data_schema"]({CONF_CODE: "x"})[CONF_SERVER] == server.address

    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {CONF_CODE: CODE, CONF_SERVER: other.address}
    )
    assert (done["type"], done["reason"]) == (
        FlowResultType.ABORT,
        "reconfigure_successful",
    )
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert (entry.unique_id, entry.title) == ("h9", "Moved home")
    assert entry.data == {
        CONF_SERVER: other.address,
        CONF_HOME_ID: "h9",
        CONF_TOKEN: "lfh_other",
    }
    await other.until("homeRequests")
    await other.ask("SNAPSHOT", "q")
    answer = await other.until("homeAnswer")
    assert len(answer["entities"]) == 2
    assert answer["setup"] == setup
    # neither server sees the token of the other, and no log does
    assert TOKEN not in "".join(other.received)
    assert "lfh_other" not in "".join(server.received)
    assert server.connections == 1
    for secret in (CODE, TOKEN, "lfh_other"):
        assert secret not in caplog.text


async def test_a_move_that_fails_changes_nothing(
    hass: HomeAssistant,
    server: FakeServer,
    other: FakeServer,
    entry: MockConfigEntry,
) -> None:
    """Whatever the new server says, the home stays connected where it was."""
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests")
    before = (entry.unique_id, entry.title, dict(entry.data), dict(entry.options))
    form = await entry.start_reconfigure_flow(hass)

    async def send(address: str) -> dict:
        return await hass.config_entries.flow.async_configure(
            form["flow_id"], {CONF_CODE: CODE, CONF_SERVER: address}
        )

    other.pairing = {"errors": [{"message": "This code is not valid."}]}
    assert (await send(other.address))["errors"] == {CONF_CODE: "refused"}
    other.status = 500
    assert (await send(other.address))["errors"] == {"base": "cannot_connect"}
    plain = await send("http://home.example.com")
    assert plain["errors"] == {CONF_SERVER: "insecure_address"}
    # the form keeps saying where the home is now
    assert plain["description_placeholders"]["server"] == server.address
    hass.config_entries.flow.async_abort(form["flow_id"])
    await hass.async_block_till_done()

    after = (entry.unique_id, entry.title, dict(entry.data), dict(entry.options))
    assert after == before
    assert server.connections == 1
    await server.ask("SNAPSHOT", "q")
    assert len((await server.until("homeAnswer"))["entities"]) == 2


async def test_moving_answers_the_question_of_a_revoked_home(
    hass: HomeAssistant,
    server: FakeServer,
    other: FakeServer,
    entry: MockConfigEntry,
) -> None:
    """Nobody is asked to connect again when it just was."""
    server.revoked = True
    await hass.config_entries.async_setup(entry.entry_id)
    await _reauth(hass)
    form = await entry.start_reconfigure_flow(hass)
    await hass.config_entries.flow.async_configure(
        form["flow_id"], {CONF_CODE: CODE, CONF_SERVER: other.address}
    )
    await other.until("homeRequests")
    assert hass.config_entries.flow.async_progress() == []


async def _reauth(hass: HomeAssistant) -> dict:
    """Wait until Home Assistant asks the person."""
    for _ in range(200):
        await hass.async_block_till_done()
        if flows := hass.config_entries.flow.async_progress():
            return flows[0]
        await asyncio.sleep(0.01)
    raise AssertionError("nobody was asked")


async def test_choosing(
    hass: HomeAssistant, server: FakeServer, entry: MockConfigEntry
) -> None:
    """What may not be shown is refused; an emptied field is an empty choice."""
    await hass.config_entries.async_setup(entry.entry_id)
    await server.until("homeRequests")
    hass.states.async_set("cover.car", "open", {"device_class": "garage"})
    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert form["menu_options"] == ["choose", "tell"]

    async def send(data: dict) -> dict:
        return await hass.config_entries.options.async_configure(form["flow_id"], data)

    await send({"next_step_id": "choose"})
    bad = await send({CONF_ENTITIES: ["cover.car", "light.hall"]})
    assert bad["errors"] == {CONF_ENTITIES: "left_out"}
    assert bad["description_placeholders"]["entities"] == "cover.car"
    many = await send({CONF_ENTITIES: [f"light.n{i}" for i in range(301)]})
    assert many["errors"] == {CONF_ENTITIES: "too_many"}
    assert (await send({}))["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_ENTITIES: []}
    await hass.async_block_till_done()
    await server.until("homeRequests", 2)  # the new choice is in use
