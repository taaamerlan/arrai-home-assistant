"""Arrai: lets the Arrai assistant see and control the devices shared with Assist."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.start import async_at_started

from .arrai_ha import VERSION
from .arrai_ha.link import Link
from .const import CONF_ALLOW_ACCESS, CONF_HOME_URL, CONF_SERVER, CONF_TOKEN, DOMAIN
from .home import HassHome


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # Only for its "Visit" button: the people and invitations are in Arrai.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)}, name="Arrai",
        manufacturer="Arrai", sw_version=VERSION, entry_type=dr.DeviceEntryType.SERVICE,
        configuration_url=entry.data[CONF_HOME_URL],
    )
    home = HassHome(hass, entry.options.get(CONF_ALLOW_ACCESS, True))
    link = Link(async_get_clientsession(hass), home, entry.data[CONF_SERVER], entry.data[CONF_TOKEN],
                on_refused=lambda: entry.async_start_reauth(hass))

    async def start(hass: HomeAssistant) -> None:
        entry.async_create_background_task(hass, link.run(), "arrai link")

    # Not before everything is loaded, or Assist would have no tools to show yet.
    entry.async_on_unload(async_at_started(hass, start))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return True  # the background task ends with the entry
