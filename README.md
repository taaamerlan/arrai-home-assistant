# Arrai for Home Assistant

Lets the [Arrai](https://arrai.eu) assistant see and control the devices you share with it.

This small module runs next to your Home Assistant and connects out to Arrai by itself. You do not need a public
address, an open port, a tunnel or a subscription.

> Early version: the connection is being tested and is not yet offered to every Arrai user.

## Install on Home Assistant OS

1. [Add this repository to Home Assistant](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Ftaaamerlan%2Farrai-home-assistant).
2. Install **Arrai** from the app store in Home Assistant.
3. In Arrai open Settings, connect Home Assistant, and type the code you see there on the app's Configuration tab. Save and start the app.

## Install with Docker

1. In Home Assistant add the **Model Context Protocol** integration (Settings, Devices & services).
2. Create a long-lived access token in your profile, on the Security tab. A separate user without administrator rights is safer.
3. In Arrai open Settings, connect Home Assistant, and copy the command you see. It looks like this:

```bash
docker run -d --name arrai-home-assistant --restart unless-stopped \
  -v arrai-home-assistant:/data \
  -e HA_URL=http://192.168.1.10:8123 \
  -e HA_TOKEN=... \
  -e ARRAI_CODE=XXXXX-XXXXX \
  ghcr.io/taaamerlan/arrai-home-assistant:latest
```

Home Assistant 2026.8 or newer is required.

## What Arrai can do in your home

* It sees only what you exposed to Assist (Settings, Voice assistants, Expose).
* For the card of your home in a chat it reads the state of those devices, plus the limits of the shared thermostats.
* It can only ask for the operations listed in [`ops.py`](arrai/arrai_ha/ops.py). The module refuses anything else.
* Locks, gates, garage and other doors, and valves work only through one separate operation, and Arrai asks you to
  confirm every time. A cover with no device class counts as a door.
* You can forbid that operation completely: switch off **Locks and gates** on the Configuration tab, or add
  `-e ARRAI_ALLOW_ACCESS=0` with Docker.
* The connection is always encrypted, and only the module opens it.
* Your Home Assistant token stays with the module and is not sent to Arrai.

**Know the limit:** a gate wired as an ordinary switch, or a scene or script that opens a door, looks harmless to the
module. Do not expose those to Assist.

## Disconnect

Press Disconnect on the Home Assistant page in Arrai, or remove the module. Only enter codes from your own Arrai
account: whoever owns the code controls the devices.

## Security

Found a problem? Write to info@arrai.eu instead of opening a public issue.
