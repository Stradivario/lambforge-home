"""Plain connections are for the home network only."""

import pytest

from custom_components.lambforge_home.address import (
    InsecureAddress,
    InvalidAddress,
    parse_address,
)


@pytest.mark.parametrize(
    ("typed", "address", "socket"),
    [
        (
            "https://home.example.com",
            "https://home.example.com",
            "wss://home.example.com/subscriptions",
        ),
        (
            " home.example.com/ ",
            "https://home.example.com",
            "wss://home.example.com/subscriptions",
        ),
        (
            "wss://home.example.com:8443/base/",
            "https://home.example.com:8443/base",
            "wss://home.example.com:8443/base/subscriptions",
        ),
        ("http://127.0.0.1:9", "http://127.0.0.1:9", "ws://127.0.0.1:9/subscriptions"),
        ("ws://10.0.0.2:9", "http://10.0.0.2:9", "ws://10.0.0.2:9/subscriptions"),
        ("http://172.16.0.2", "http://172.16.0.2", "ws://172.16.0.2/subscriptions"),
        ("http://[fd00::2]:9", "http://[fd00::2]:9", "ws://[fd00::2]:9/subscriptions"),
        ("http://localhost:9", "http://localhost:9", "ws://localhost:9/subscriptions"),
        ("http://box.local:9", "http://box.local:9", "ws://box.local:9/subscriptions"),
    ],
)
def test_accepted(typed: str, address: str, socket: str) -> None:
    """One address, in whichever way it is typed."""
    server = parse_address(typed)
    assert server.address == address
    assert str(server.socket) == socket
    assert str(server.api) == f"{address}/api"


@pytest.mark.parametrize(
    "typed",
    [
        "http://home.example.com",
        "ws://home.example.com",
        "http://203.0.113.7",
        "http://[2001:db8::1]",
        "http://0.0.0.0",
        "http://172.32.0.1",
        "http://10.0.0.2.example.com",
        "http://localhost.example.com",
        "http://notlocal",
        "http://box.local.example.com",
    ],
)
def test_plain_is_refused_outside(typed: str) -> None:
    """The token must not travel in the open."""
    with pytest.raises(InsecureAddress):
        parse_address(typed)


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "https://",
        "ftp://home.example.com",
        "file:///etc/passwd",
        "https://me:secret@home.example.com",
        "http://10.0.0.2@home.example.com",
        "https://home.example.com/?a=1",
        "https://home.example.com/#a",
        "https://home.example.com:99999",
    ],
)
def test_not_an_address(typed: str) -> None:
    """Anything else is no address at all."""
    with pytest.raises(InvalidAddress):
        parse_address(typed)
