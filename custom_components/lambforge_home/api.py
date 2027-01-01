"""Changing a pairing code for the token of this home."""

from dataclasses import dataclass, field
from http import HTTPStatus

from aiohttp import ClientError, ClientSession, ClientTimeout

from .address import Server
from .const import ANSWER_WITHIN, MAX_TEXT

_PAIR = "mutation ($code: String!) { pairHome(code: $code) { id name token } }"


class CannotConnect(Exception):
    """The server did not answer, or something else did."""


class Refused(Exception):
    """The server said no; the text is its own, in the language we asked for."""


@dataclass(frozen=True, slots=True)
class Paired:
    """What a code became."""

    id: str
    name: str
    # never in a log, not even by accident
    token: str = field(repr=False)


async def pair(
    session: ClientSession, server: Server, code: str, language: str
) -> Paired:
    """Use a code. It works once."""
    try:
        async with session.post(
            server.api,
            json={"query": _PAIR, "variables": {"code": code}},
            headers={"x-lang": language},
            timeout=ClientTimeout(total=ANSWER_WITHIN),
            # a code goes to the address that was typed, and to no other
            allow_redirects=False,
        ) as response:
            if response.status != HTTPStatus.OK:
                raise CannotConnect
            answer = await response.json()
    except (ClientError, TimeoutError, ValueError) as error:
        raise CannotConnect from error
    match answer:
        case {"errors": [{"message": str(message)}, *_]}:
            raise Refused(message[:MAX_TEXT])
        case {
            "data": {
                "pairHome": {"id": str(home), "name": str(name), "token": str(token)}
            }
        }:
            return Paired(home, name, token)
    raise CannotConnect
