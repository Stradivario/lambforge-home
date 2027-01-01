# Lambforge Home for Home Assistant

[На български](README.bg.md)

See your home live from anywhere, on a phone or a computer. This integration
connects your Home Assistant to [home.lambforge.com](https://home.lambforge.com),
where anybody can make an account. No VPN and no open port: your home calls out,
nobody calls in.

- **You choose what is seen.** Nothing at the start. What you do not choose never
  leaves Home Assistant, its name neither
- **Only looking.** No message of the server can do anything in your home
- **We do not store your home.** What you chose passes through the server to your
  page and is not kept

This is an unofficial integration. It is not made, reviewed or supported by the
Home Assistant project.

![An invented home: rooms with temperatures, sun, batteries, grid and water](images/house.png)

Touch a room or a thing to see what is in it. Or ask where the electricity comes
from now, and where it goes:

![The same home in the evening: the battery and the grid power it](images/electricity.png)

On a phone:

<p>
  <img src="images/phone-now.png" width="32%" alt="Now">
  <img src="images/phone-electricity.png" width="32%" alt="Electricity">
  <img src="images/phone-room.png" width="32%" alt="One room">
</p>

The homes in the pictures are invented. On the first page of
[home.lambforge.com](https://home.lambforge.com) there is one to play with, in all
four seasons, before you make an account or install anything:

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
  and water of your Energy settings with their power now, what the home takes,
  one temperature and one humidity for each room, heating and cooling, lights,
  doors and windows. The list is made inside Home Assistant. Take out or add what
  you like: nothing leaves before you submit
- **I will choose** opens an empty list

It never proposes motion and presence, because they say when nobody is home, nor
anything of a phone. You can still pick those by hand, up to 300 entities in all.

To change it, open **Lambforge Home** in **Settings** > **Devices & services** and
select **Configure**. **Add what is proposed** appears there when something new
fits; what you took out before stays out.

What is unavailable at that moment is not proposed, for example an inverter that
sleeps at night.

Locks, alarms, garage doors and gates, cameras and people can not be picked.

## Arrange the house

The page draws your home as a house, arranged for you, and marks what it knows
only by its name. Choose **Look and save** there to check what is the sun, the
battery, the grid, the load and the water, and on which floor the rooms are.
Nothing is kept until you save it.

What you save is kept in Home Assistant, in this integration, and not on the
server. It is only about how the page looks: it can name only what you have
chosen, does nothing in your home and shows nothing more of it.

## What leaves your home

| Sent                        | What                                                                                                                                                           | When                                     |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| Each entity you chose       | its id, name, state, unit, device class, room, time of the last change, and whether the Energy settings name it as the sun, the grid, the battery or the water | when your page opens, and then changes   |
| Their rooms and floors      | id, name, level, and which chosen sensor is the temperature of the room                                                                                        | when your page opens                     |
| How you arranged the page   | what you saved there, only for what is chosen now                                                                                                              | when your page opens, and after you save |
| A sign that it is connected | no word about the home                                                                                                                                         | every 30 seconds                         |

Never sent: anything about an entity you did not choose, its name included; rooms
and floors with nothing chosen in them; your location; your Home Assistant
address, users, passwords or tokens. As with every connection, the server sees the
internet address it comes from.

The server keeps your account, the name you gave the home, when it was last
connected, and a hash of the token of this home. What you chose is not encrypted
from the server itself: it reads it to pass it on, and forgets it.

You can let another person look at your home, with a link that you send. Of them the
server keeps the account, its name at that moment and since when; of a link nobody
used yet a hash, and when it ends. They can change nothing, and you remove them at
any time.

## No commands

The server can ask this integration for four things, and the whole list is in
[`connection.py`](custom_components/lambforge_home/connection.py): what you chose
as it is now, its changes while somebody looks, to keep how the page looks, and to
stop because you disconnected it. Anything else is refused. None of them calls an
action of Home Assistant.

## Another server, or another account

The server is not published, so home.lambforge.com is the one to use. The form takes
an address in case that changes. It has to begin with
`https://`; `http://` is accepted only for a server inside your home network.

To move a connected home, open the three dots menu of its entry in
**Settings** > **Devices & services** > **Lambforge Home** and select
**Reconfigure**. Type a new code and the address. What you chose and how the page
looks stay, **so from then on the new address sees them**. If the new server does
not accept the code, the connection stays as it was. The page it was on before
still lists the home, without a connection: disconnect it there.

If you disconnected the home on the page, Home Assistant asks you to connect it
again. That keeps your choice too.

## Update and remove

Marketplace offers new versions. After an update restart Home Assistant.

To remove it:

1. On your page, in the settings of the home, choose **Disconnect this home**
2. In **Settings** > **Devices & services** > **Lambforge Home** open the three
   dots menu of its entry and select **Delete**. This deletes the token, your
   choice and how the page looked
3. In Marketplace open it and select **Uninstall** in its menu, or delete the
   folder you copied, and restart Home Assistant

It makes no entities, devices or automations.

## When something is wrong

| You see                          | It means                                                 |
| -------------------------------- | -------------------------------------------------------- |
| "The server did not answer"      | check the address, and that Home Assistant has internet  |
| "This address is not encrypted"  | `http://` to an address outside your home network        |
| Connected, but the page is empty | nothing is chosen yet: **Configure**, **Propose for me** |
| The page asks for an update      | arranging the house needs version 0.2.0 or newer         |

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

## License

[Apache 2.0](LICENSE). Home Assistant is a project of the Open Home Foundation;
its name is used here only to say what this works with.
