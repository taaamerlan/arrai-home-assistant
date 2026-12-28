# Arrai for Home Assistant

Lets the [Arrai](https://arrai.eu) assistant see and control the devices you share with it.

It is installed in your Home Assistant and connects out to Arrai by itself. You do not need a public address, an open
port, a tunnel or a subscription.

## Install on Home Assistant OS

1. [Open Arrai in your Home Assistant](https://my.home-assistant.io/redirect/supervisor_app/?app=77fb7a6f_arrai&repository_url=https%3A%2F%2Fgithub.com%2Ftaaamerlan%2Farrai-home-assistant), press **Install**, then **Start**.
2. On the same page press **Open Web UI**, then **Connect to Arrai**.
3. Arrai opens. Press **Connect this home**.

## Install on Home Assistant in Docker

Home Assistant 2026.11 or newer has the Marketplace built in:

1. [Open Arrai in the Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=taaamerlan&repository=arrai-home-assistant&category=integration)
   and press **Install**. It may ask you to sign in to GitHub: that is where it downloads from.
2. A setup window opens. Press **Submit**. If it does not open, [open it here](https://my.home-assistant.io/redirect/config_flow_start/?domain=arrai).
3. Arrai opens. Press **Connect this home**.

## Connect with a code

For an older Home Assistant (2026.8 or newer), or to run Arrai in a container of its own:

1. In Home Assistant add the **Model Context Protocol** integration (Settings, Devices & services).
2. Create a long-lived access token in your profile, on the Security tab. A separate user without administrator rights is safer.
3. In Arrai open Settings, Home Assistant, **Connect with a code**, and copy the command you see. It looks like this:

```bash
docker run -d --name arrai-home-assistant --restart unless-stopped \
  -v arrai-home-assistant:/data \
  -e HA_URL=http://192.168.1.10:8123 \
  -e HA_TOKEN=... \
  -e ARRAI_CODE=XXXXX-XXXXX \
  ghcr.io/taaamerlan/arrai-home-assistant:latest
```

## What Arrai can do in your home

* It sees only what you exposed to Assist (Settings, Voice assistants, Expose).
* For the card of your home in a chat it reads the state of those devices, plus the limits of the shared thermostats.
* It can only ask for the operations listed in [`ops.py`](custom_components/arrai/arrai_ha/ops.py). The module refuses anything else.
* Locks, gates, garage and other doors, and valves work only through one separate operation, and Arrai asks you to
  confirm every time. A cover with no device class counts as a door.
* You can forbid that operation completely: switch off **Locks and gates** in the settings of Arrai in Home Assistant, or add
  `-e ARRAI_ALLOW_ACCESS=0` to the container.
* The connection is always encrypted, and only the module opens it.
* No key to your Home Assistant is ever sent to Arrai.

**Know the limit:** a gate wired as an ordinary switch, or a scene or script that opens a door, looks harmless to the
module. Do not expose those to Assist.

## Disconnect

Press Disconnect on the Home Assistant page in Arrai, or remove Arrai from Home Assistant.

The link that Home Assistant shows, and a code, hand over the control of your devices. Open the link only in your own
Arrai account, and enter only codes from it.

## Security

Found a problem? Write to info@arrai.eu instead of opening a public issue.
