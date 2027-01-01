"""Where the server is, and whether it may be spoken to unencrypted."""

from dataclasses import dataclass
from ipaddress import ip_address

from yarl import URL

from homeassistant.util.network import is_local

_SECURE = {"https": "https", "wss": "https"}
_PLAIN = {"http": "http", "ws": "http"}


class InvalidAddress(ValueError):
    """This is not an address of a server."""


class InsecureAddress(ValueError):
    """Unencrypted, and not inside the home."""


@dataclass(frozen=True, slots=True)
class Server:
    """A server: one address that a person types, two that are used."""

    address: str

    @property
    def api(self) -> URL:
        """Where a code is changed for a token."""
        return URL(f"{self.address}/api")

    @property
    def socket(self) -> URL:
        """Where the connection is opened."""
        url = URL(f"{self.address}/subscriptions")
        return url.with_scheme("wss" if url.scheme == "https" else "ws")


def _is_home_network(host: str) -> bool:
    """Is this host inside the home, by its address or by a reserved name."""
    try:
        return is_local(ip_address(host))
    except ValueError:
        name = host.rstrip(".").lower()
        # names that the public DNS does not have (RFC 6761, 6762, 8375)
        return name == "localhost" or name.endswith((".local", ".home.arpa"))


def parse_address(typed: str) -> Server:
    """Read what was typed. The token is only ever sent to what this allows."""
    text = typed.strip()
    if "://" not in text:
        text = f"https://{text}"
    try:
        url = URL(text)
        port = url.explicit_port
    except ValueError as error:
        raise InvalidAddress from error
    scheme = _SECURE.get(url.scheme) or _PLAIN.get(url.scheme)
    if (
        not scheme
        or not url.host
        or url.user is not None
        or url.password is not None
        or url.query_string
        or url.fragment
    ):
        raise InvalidAddress
    if scheme == "http" and not _is_home_network(url.host):
        raise InsecureAddress
    clean = URL.build(
        scheme=scheme, host=url.host, port=port, path=url.path.rstrip("/")
    )
    return Server(str(clean).rstrip("/"))
