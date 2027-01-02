# Lambforge Home for Home Assistant

[На български](README.bg.md)

See your home live from anywhere, on a phone or a computer. This integration
connects your Home Assistant to [home.lambforge.com](https://home.lambforge.com),
where anybody can make an account. No VPN and no open port: your home calls out,
nobody calls in.

- **You choose what is seen.** Nothing at the start. What you do not choose never
  leaves Home Assistant, its name neither. The one exception is **Arrange with AI**:
  it sends names once, only when you press its button, and says first which
- **Only looking.** No message of the server can do anything in your home
- **We do not store your home.** What you chose passes through the server to your
  page, and to the people you invite to it, and is not kept
- **It can tell you by itself**, when you ask it to: everybody left and a light is
  on, it rains through an open window, the power went. Decided in your home

This is an unofficial integration. It is not made, reviewed or supported by the
Home Assistant project.

![An invented home: rooms with temperatures, sun, batteries, grid and water](images/house.png)

Touch a room or a thing to see what is in it. Or ask where the electricity comes
from now, and where it goes:

![The same home in the evening: the battery and the grid power it](images/electricity.png)

The same house is also a model: a yard, and every floor from above. Two buttons
change the view, and a press on a floor or a room takes you there:

<p>
  <img src="images/yard.png" width="49%" alt="The same home as a model: the yard, with the panels on the roof">
  <img src="images/floor.png" width="49%" alt="A floor from above in the evening: two rooms with lights on">
</p>

The line under the house is the last 24 hours. Go back along it, or press play, and
the whole house shows how it was then. The hours come from the history of your own
Home Assistant and are not kept by us.

On a phone:

<p>
  <img src="images/phone-now.png" width="32%" alt="Now">
  <img src="images/phone-electricity.png" width="32%" alt="Electricity">
  <img src="images/phone-room.png" width="32%" alt="One room">
</p>

The homes in the pictures are invented. On the first page of
[home.lambforge.com](https://home.lambforge.com) there is one to play with, in both
views and all four seasons, before you make an account or install anything:

![The home of the first page on a winter evening](images/demo.png)

## What you need

- Home Assistant 2026.10.4 or newer
- An account at home.lambforge.com. Registration is open to everybody

To make the account:

1. Open [home.lambforge.com](https://home.lambforge.com) and select
   **Connect your home**
2. Select **Continue with Google**. Or select **Create an account** and type your
   e-mail: you get a link, and choose a password there
3. You are back on the page, which asks for the name of your home and gives you a
   code for Home Assistant. Take the code when the integration is installed: see
   [Connect](#connect)

## Install

### From Marketplace

Marketplace is part of Home Assistant from 2026.11. It asks for a GitHub account
when you add a link.

1. In Home Assistant open **Settings** > **Marketplace** and select
   **Add from link**
2. Under **GitHub link** type `https://github.com/Stradivario/lambforge-home` and
   select **Add**
3. Open **Lambforge Home** in the list, select **Install**, and **Install** again

Or open it with one link:

[![Open it in the Marketplace of my Home Assistant](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Stradivario&repository=lambforge-home&category=integration)

### By hand

1. Download this repository and copy the folder
   `custom_components/lambforge_home` into `custom_components` of your
   configuration folder, the one with `configuration.yaml`. Make
   `custom_components` if it is missing
2. Restart Home Assistant

## Connect

1. Sign in at [home.lambforge.com](https://home.lambforge.com), choose
   **Connect a home**, give it a name and take the code. It works once, for ten
   minutes
2. In Home Assistant open **Settings** > **Devices & services**, select
   **Add integration** and look for **Lambforge Home**
3. Type the code. Leave the server address as it is
4. Select **Propose for me**, look at the list, and submit. Your page draws the
   house: look at it there and save it

Type only a code that you made yourself: whoever made it will see what you choose
to show, and can let others look at it.

## Choose what is seen

Right after the code you are asked what may be seen:

- **Propose for me** fills in a list of up to 60 entities: the sun, grid, battery
  and water of your Energy settings with their power now, what the home takes, one
  temperature and one humidity for each room, heating and cooling, lights and the
  switches that are clearly a lamp, doors and windows, the pump of a well, a water
  tank, the lamp, fans and pump of a grow box, a washing machine and a 3D printer.
  Switches are only shown: nothing can be switched from the page. The list is made
  inside Home Assistant. Take out or add what you like: nothing leaves before you
  submit
- **Arrange with AI** is there when your server has it. An AI model proposes what each
  thing is and where it belongs, also when its name does not say: a "Pump Relay
  Switch" can be the pump of your well. First a page says what would be sent; nothing
  is before you press its button. See [Arrange with AI](#arrange-with-ai)
- **I will choose** opens an empty list

It never proposes motion and presence, because they say when nobody is home, nor
anything of a phone. You can still pick those by hand, up to 300 entities in all.

To change it, open **Lambforge Home** in **Settings** > **Devices & services** and
select **Configure**. **Add what is proposed** appears there when something new
fits; what you took out before stays out.

What is unavailable at that moment is not proposed, for example an inverter that
sleeps at night. When it is something of your Energy settings, the form says how
many do not answer yet: after a restart of Home Assistant wait a minute and open it
again.

Locks, alarms, garage doors and gates, cameras and people can not be picked.

## Arrange with AI

This is the one time that the names of things you did not choose leave Home
Assistant: once, when you press **Send and arrange**.

- **Sent:** of up to 300 things that could be on your page the name, the name of the
  device, its kind and unit, its room, and what your Energy settings say it is; and
  the names of your rooms and floors
- **Not sent:** what anything says or measures, or whether it is on; ids of Home
  Assistant; locks, alarms, garage doors and gates, cameras, motion and presence,
  people, phones and where they are. Something of that sort which Home Assistant does
  not mark is left out when its name says so; look at your names if that matters to
  you

The names go through the server to an AI model. The server keeps neither the question
nor the answer, only that this home asked today, until midnight. The AI service
behind home.lambforge.com keeps both for up to a day and then deletes them. Whoever
runs another server can say what theirs does.

Then you see the list, filled in, with the names it proposes. It can be wrong: nothing
of it is used before you submit it. What Home Assistant says for sure, such as your
Energy settings, stands above it. What you submitted, which kind a thing is, its
readable name and its room, is kept in Home Assistant beside your choice and sent with
the things you chose; the page marks it with **Check it**. A name or a room that you
give in Home Assistant later wins.

Without an answer within two minutes you get the list that **Propose for me** makes,
and it says so. A home can ask only a few times a day.

## Arrange the house

The page draws your home as a house, arranged for you, and marks what it knows
only by its name. Choose **Look and save** there to check what is the sun, the
battery, the grid, the load and the water, which switch is a pump or a lamp, and on
which floor the rooms are.
Nothing is kept until you save it.

What you save is kept in Home Assistant, in this integration, and not on the
server. It is only about how the page looks: it can name only what you have
chosen, does nothing in your home and shows nothing more of it.

## Tell me when...

Open **Configure**, then **Tell me when...**. Each of these is off until you turn
it on, and comes as a notification to your phone:

| It tells you that                                         | When                                                                   |
| --------------------------------------------------------- | ---------------------------------------------------------------------- |
| there is water where there should be none, smoke or gas   | at once, in the quiet hours too                                        |
| everybody left and a light is on                          | five minutes after the last one left, once per leaving                 |
| it rains, or may within the hour, and something is open   | once per rain, when a window or a door has been open for three minutes |
| a window, a door or a fridge was left open                | once, after the time you set                                           |
| it is too cold or too warm somewhere                      | once, after ten minutes beyond the degrees you set; for a freezer, too |
| the power went, and that it is back                       | after half a minute without it, and after a minute with it             |
| the battery is getting low, or the water                  | once, when it has been under your limit for five minutes               |
| a device needs a new battery, or does not answer          | once, after an hour under 15%, or two hours of silence                 |
| something has been running for too long: a pump, a heater | once, after the time you set                                           |
| something did not start                                   | when [an automation of yours](#from-your-own-automation) says so       |

It goes by what Home Assistant says a thing is, its device class, so it works with
any brand.

The list has only what can be told in your home, with a mark on what is on. Each
opens a small form of its own, which fills in where to look: who lives here, the
weather, the volts of the grid, the battery and the tank. **Submit** keeps it and
takes you back to the list. You set **quiet hours**; what still holds after
them is told then. The same kind is told at most once in half an hour, and no more
than twelve messages a day. Water, smoke and gas are told whatever the hour and
however much was told.

Then open your page, **Settings** of the home, **Your home tells you**, and turn
the notifications on for each phone or computer. There you can also ask to hear
when the home itself has been quiet for half an hour: only the server can notice
that. In your profile on the page you can turn any kind off for yourself, on all your
devices at once.

All of it is decided inside Home Assistant. Who is home, the weather and whether
there is power are read there for the rule, and do not have to be on your page.
What leaves is one short message: its kind, the names of the things it is about,
which you chose to show, and a number. A sensor for water, smoke or gas that you did
not choose is told of without its name. **But "everybody left" says by itself that
nobody is home.** The server reads a message while it passes it on, and your phone
shows it on its locked screen. The company that delivers notifications to your
phone gets it sealed: it sees that something came and when, not what.

Of the water it knows a tank that is shown in per cent. For the power, pick
something that goes on speaking without it: a smart plug goes silent, too.

It is no alarm system: a message can be late, or not come at all. Do not rely on it
where it is about your safety.

### From your own automation

An automation can check by itself that something happened, and ask to have you told
when it did not. Turn on **Something did not start** first.

```yaml
- action: switch.turn_on
  target: { entity_id: switch.your_pump }
- delay: '00:01:00'
- if: "{{ not is_state('binary_sensor.your_pump_runs', 'on') }}"
  then:
    - action: lambforge_home.tell
      data: { kind: did_not_start, entity_id: switch.your_pump }
      response_variable: told
```

`entity_id` is one thing that you chose to show; there is no field for a text of your
own. `told.told` is true when the message was handed on for at least one of your
devices. Otherwise `told.reason` says why not: `not_turned_on`, `not_chosen`, `quiet`,
`too_soon`, `too_many`, `no_device`, `no_answer` or `old_server`. Nothing is tried
again by itself. Without `response_variable` the action fails with the reason.

## What leaves your home

| Sent                           | What                                                                                                                                                                                                                        | When                                     |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| Names, for **Arrange with AI** | see [above](#arrange-with-ai)                                                                                                                                                                                               | once, when you press its button          |
| Each entity you chose          | its id, name, state, unit, device class, room, time of the last change, and whether the Energy settings name it as the sun, the grid, the battery or the water; what you submitted of the answer of the AI, if you asked it | when your page opens, and then changes   |
| Their rooms and floors         | id, name, level, and which chosen sensor is the temperature of the room                                                                                                                                                     | when your page opens                     |
| Their last day                 | what the same entities were in the last 24 hours, from the history your Home Assistant keeps: states, numbers every five minutes, what a thermostat measured                                                                | when somebody looks back on your page    |
| How you arranged the page      | what you saved there, only for what is chosen now                                                                                                                                                                           | when your page opens, and after you save |
| What it tells by itself        | the kind, such as "a light was left on"; the names and the room of what it is about, only of what you chose; how full the battery or the tank is                                                                            | when it happens, if you turned it on     |
| A sign that it is connected    | no word about the home                                                                                                                                                                                                      | every 30 seconds                         |

Never sent: anything about an entity you did not choose, its name included, nor rooms
and floors with nothing chosen in them, except what **Arrange with AI** sends when you
press its button; your location; your Home Assistant
address, users, passwords or tokens. As with every connection, the server sees the
internet address it comes from.

The server keeps your account, the name you gave the home, when it was last
connected, and a hash of the token of this home. If you turn notifications on, it
also keeps the address at which each of your devices receives them, with its
language, whether you want to hear when the home is quiet, which kinds you turned off,
and how many messages it passed on today. It keeps no message. What you chose is not encrypted from the
server itself: it reads it to pass it on, and forgets it.

You can let another person look at your home, with a link that you send. Of them the
server keeps the account, its name at that moment and since when; of a link nobody
used yet a hash, and when it ends. They can change nothing, and you remove them at
any time.

## No commands

The server can ask this integration for five things, and the whole list is in
[`connection.py`](custom_components/lambforge_home/connection.py): what you chose
as it is now, its changes while somebody looks, how it was in the last 24 hours, to
keep how the page looks, and to stop because you disconnected it. Anything else is refused. None of them calls an
action of Home Assistant. What the home tells by itself goes the other way, and
nothing comes back but what became of the message. The one action this integration
adds, `lambforge_home.tell`, is for your automations: it sends such a message and
changes nothing in the home.

## Another server, or another account

Only this integration is open source. The code of the server is not public, so you
can not run it on a machine of your own. There are two ways to use it:

- **home.lambforge.com**, where anybody can make an account. The form has its address
  filled in
- **A copy of your own**, with its own address, its own database and its own people.
  It is installed from the Marketplace of [Lambforge](https://lambforge.com), in a
  project of yours: open the project, **Marketplace**, **Home**, **Install**. You see
  what it costs a month before you install it. Then type the address of your copy in
  the form of this integration, in place of the one that is there

The address has to begin with `https://`; `http://` is accepted only for a server
inside your home network.

To move a connected home, open the three dots menu of its entry in
**Settings** > **Devices & services** > **Lambforge Home** and select
**Reconfigure**. Type a new code and the address. What you chose, what is told and
how the page looks stay, **so from then on the new address sees them**. Turn the
notifications on again on the new page. If the new server does
not accept the code, the connection stays as it was. The page it was on before
still lists the home, without a connection: disconnect it there.

If you disconnected the home on the page, Home Assistant asks you to connect it
again. That keeps your choice too.

## Update and remove

Marketplace offers new versions. After an update restart Home Assistant, and then
reload its page in the browser with Ctrl + Shift + R (Cmd + Shift + R on a Mac).
Without that the browser can go on showing the old texts and the old picture.

To remove it:

1. On your page, in the settings of the home, choose **Disconnect this home**
2. In **Settings** > **Devices & services** > **Lambforge Home** open the three
   dots menu of its entry and select **Delete**. This deletes the token, your
   choice, what is told and how the page looked
3. In Marketplace open it and select **Uninstall** in its menu, or delete the
   folder you copied, and restart Home Assistant

It makes no entities, devices or automations.

## When something is wrong

| You see                             | It means                                                                     |
| ----------------------------------- | ---------------------------------------------------------------------------- |
| "The server did not answer"         | check the address, and that Home Assistant has internet                      |
| "This address is not encrypted"     | `http://` to an address outside your home network                            |
| Connected, but the page is empty    | nothing is chosen yet: **Configure**, **Propose for me**                     |
| The page asks for an update         | arranging needs version 0.2.0 or newer, telling 0.4.0, the newer kinds 0.5.0 |
| A form has no texts after an update | reload the page with Ctrl + Shift + R                                        |
| No notification comes               | on your page, in settings: **Send me one to try**                            |

For more, add this to `configuration.yaml` and restart. It logs no codes, tokens,
names or values:

```yaml
logger:
  logs:
    custom_components.lambforge_home: debug
```

Then [tell us](https://github.com/Stradivario/lambforge-home/issues). Please do
not paste codes, or names and values of your home.

## Tests

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r tests/requirements.txt
.venv/bin/python -m pytest -p homeassistant.const
```

## Made with Lambforge

The other end of this integration is an app that runs on
[Lambforge](https://lambforge.com), a platform for apps and their servers. Its
site, its API with the live connection to your home, its database, the sign-in
page and the agent behind **Arrange with AI** are all one project there. Nobody
looks after a server.

Would you like to make something of your own, for a home or for anything else?
[Start with Lambforge](https://lambforge.com), or read
[how it works](https://lambforge.com/docs).

Lambforge Home is made by [Reactive Solutions](https://reactivum.com). We also make
automation to order, with ESP32 and Home Assistant.

## License

[Apache 2.0](LICENSE). Home Assistant is a project of the Open Home Foundation;
its name is used here only to say what this works with.
