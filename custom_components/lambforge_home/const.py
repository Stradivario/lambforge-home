"""What the integration and its server agree on, and its own numbers."""

from typing import Final

DOMAIN: Final = "lambforge_home"

DEFAULT_SERVER: Final = "https://home.lambforge.com"

CONF_SERVER: Final = "server"
CONF_CODE: Final = "code"
CONF_TOKEN: Final = "token"
CONF_HOME_ID: Final = "home_id"
CONF_ENTITIES: Final = "entities"
# Offered and not taken, or taken away: not offered again.
CONF_DECLINED: Final = "declined"
CONF_ADD: Final = "add"

# The server takes no more.
MAX_ENTITIES: Final = 300
MAX_AREAS: Final = 100
MAX_FLOORS: Final = 20
MAX_TEXT: Final = 255

# What we speak: 2 = keeps how the page looks. The lower of the two is used.
PROTOCOL: Final = 2

# A proposal a person can look through.
MAX_PROPOSED: Final = 60

# How the page of the house looks (house.py; `SETUP_LIMITS` of the server).
MAX_PARTS: Final = 60
MAX_ROOMS: Final = MAX_AREAS + 1
MAX_ROOM_VALUES: Final = 2
MAX_ROOM_NAME: Final = 60
MAX_SAVES_A_MINUTE: Final = 20

# Seconds.
BEAT_EVERY: Final = 30
ANSWER_WITHIN: Final = 15
BATCH: Final = 1
# How long one "somebody is looking" lasts; the server repeats it.
WATCH_FOR: Final = 45
# The wait before trying again: grows, and is never the same twice, so that
# many homes do not all come back in the same second.
RETRY_MIN: Final = 2
RETRY_MAX: Final = 300
# A connection that lived this long was a good one: the wait starts over.
STEADY_AFTER: Final = 60

# What may be chosen at all. Left out on purpose: locks, alarms, garage doors
# and gates, cameras, people and where they are, free texts.
DOMAINS: Final = (
    "binary_sensor",
    "climate",
    "cover",
    "fan",
    "humidifier",
    "input_boolean",
    "input_number",
    "input_select",
    "light",
    "media_player",
    "number",
    "select",
    "sensor",
    "switch",
    "vacuum",
    "valve",
    "water_heater",
    "weather",
)
# (domain, device class) that is left out although its domain is not.
LEFT_OUT: Final = frozenset(
    {
        ("binary_sensor", "garage_door"),
        ("binary_sensor", "lock"),
        ("cover", "garage"),
        ("cover", "gate"),
    }
)
