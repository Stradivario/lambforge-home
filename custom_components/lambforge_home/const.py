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
# What "Arrange with AI" said of the chosen ones, once it was submitted (ask.py).
CONF_HINTS: Final = "hints"
# What the person wants to be told (tell.py); what is not there is off.
CONF_TELL: Final = "tell"
CONF_LEFT: Final = "left"
CONF_RAIN: Final = "rain"
CONF_GRID: Final = "grid"
CONF_BATTERY: Final = "battery"
CONF_WATER: Final = "water"
CONF_QUIET: Final = "quiet"
CONF_DANGER: Final = "danger"
CONF_OPEN: Final = "open"
CONF_COLD: Final = "cold"
CONF_WARM: Final = "warm"
CONF_DEVICES: Final = "devices"
CONF_LONG: Final = "long"
# What an automation of the person may ask to be told (action.py).
CONF_START: Final = "start"

# The server takes no more.
MAX_ENTITIES: Final = 300
MAX_AREAS: Final = 100
MAX_FLOORS: Final = 20
MAX_TEXT: Final = 255

# What we speak: 2 = keeps how the page looks, 3 = tells by itself, 4 = keeps the
# objects of the house and what was known when it was arranged, and says what a
# thermostat measures, 5 = may ask once what its things are (ask.py), and says what
# was submitted of the answer, 6 = tells of more, and says at once what became of
# what an automation asked to be told, 7 = says how the last day was (day.py). The
# lower of the two is used.
PROTOCOL: Final = 7
TELL_PROTOCOL: Final = 3
OBJECTS_PROTOCOL: Final = 4
ASK_PROTOCOL: Final = 5
MORE_PROTOCOL: Final = 6

# A proposal a person can look through.
MAX_PROPOSED: Final = 60

# How the page of the house looks (house.py; `SETUP_LIMITS` of the server).
MAX_PARTS: Final = 60
MAX_ROOMS: Final = MAX_AREAS + 1
MAX_ROOM_VALUES: Final = 2
MAX_ROOM_NAME: Final = 60
MAX_SAVES_A_MINUTE: Final = 20

# What is told (`NEWS_LIMITS` of the server).
MAX_NAMES: Final = 10
MAX_NAME: Final = 60
# The server would take a few more; what it makes of its own is among them.
MAX_TOLD_A_DAY: Final = 12

# What a server of before protocol 6 knows; it refuses every other kind.
FIRST_KINDS: Final = frozenset(
    {
        "LIGHT_LEFT_ON",
        "RAIN_OPEN",
        "RAIN_SOON",
        "GRID_GONE",
        "GRID_BACK",
        "BATTERY_LOW",
        "WATER_LOW",
    }
)
# Another room with water or smoke is told of sooner than anything else.
DANGER_AGAIN: Final = 5 * 60
# Told in the quiet hours too, and however much was told today.
DANGERS: Final = frozenset({"LEAK", "SMOKE", "GAS"})

# What is asked about at once (the server takes no more).
MAX_ASKED: Final = 300
MAX_ASKED_NAME: Final = 100
MAX_ASKED_DEVICE: Final = 60
MAX_ASKED_BYTES: Final = 100 * 1024

# The last day (day.py; `DAY_LIMITS` of the server). Minutes:
DAY_MINUTES: Final = 24 * 60
DAY_STEP: Final = 5
# ...and when all of it is too big for one message.
DAY_COARSER: Final = (10, 15, 30)
# What changes more often than this is taken every five minutes too.
DAY_MAX_CHANGES: Final = DAY_MINUTES // DAY_STEP
DAY_BYTES: Final = 320 * 1024

# Seconds.
# How long the recorder may be read: the server waits a little longer.
DAY_WITHIN: Final = 15
# How long the person waits for the answer: the server gives up before it. And
# how long the form waits for a connection that is just being made.
ASKED_WITHIN: Final = 105
READY_WITHIN: Final = 3
# How often the rules are looked at, and the shortest time between two messages
# of a kind.
LOOK_EVERY: Final = 15
TELL_AGAIN: Final = 30 * 60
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
