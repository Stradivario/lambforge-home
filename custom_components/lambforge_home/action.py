"""The one action of this integration: an automation asks that something is told.

It changes nothing in the home and calls nothing in it. It can only name a thing
that was chosen to be seen, as one of the kinds here; the server writes the
sentence. What became of it is the answer, so that the automation can do something
else when nobody heard it.
"""

from typing import Final

import probatio

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN

ACTION: Final = "tell"
ATTR_KIND: Final = "kind"
KINDS: Final = {"did_not_start": "DID_NOT_START"}

_SCHEMA: Final = probatio.Schema(
    {
        probatio.Required(ATTR_KIND): probatio.In(list(KINDS)),
        probatio.Required(ATTR_ENTITY_ID): cv.entity_id,
    }
)


async def _tell(call: ServiceCall) -> ServiceResponse:
    """Tell it to the owner of every home that shows this thing."""
    reasons = [
        await entry.runtime_data.teller.report(
            KINDS[call.data[ATTR_KIND]], call.data[ATTR_ENTITY_ID]
        )
        for entry in call.hass.config_entries.async_loaded_entries(DOMAIN)
    ]
    reason = None if None in reasons else next(iter(reasons), "no_answer")
    if call.return_response:
        return {"told": reason is None, "reason": reason}
    if reason:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key=reason)
    return None


def register(hass: HomeAssistant) -> None:
    """Offer it to the automations, whether a home is connected now or not."""
    hass.services.async_register(
        DOMAIN, ACTION, _tell, _SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
