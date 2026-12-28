"""Linking: a short form, then the user presses one button in their own Arrai."""

import asyncio
from typing import Any

import aiohttp

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import UnknownFlow, section
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .arrai_ha import DEFAULT_SERVER
from .arrai_ha.link import ask, check_server, confirmed, new_token
from .const import CONF_ALLOW_ACCESS, CONF_HOME_URL, CONF_SERVER, CONF_TOKEN, DOMAIN

try:
    import probatio as vol
except ImportError:  # Home Assistant before it moved off voluptuous
    import voluptuous as vol

ADVANCED = "advanced"
PAGE_TIME = 5


class ArraiConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._server = DEFAULT_SERVER
        self._allow_access = True
        self._token = ""
        self._offer: dict = {}
        self._waiting: asyncio.Task | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ArraiOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._allow_access = user_input[CONF_ALLOW_ACCESS]
            try:
                self._server = check_server(user_input[ADVANCED].get(CONF_SERVER) or DEFAULT_SERVER)
            except ValueError:
                errors["base"] = "bad_server"
            else:
                await self.async_set_unique_id(self._server)
                self._abort_if_unique_id_configured()
                if await self._make_offer():
                    return await self.async_step_link()
                errors["base"] = "cannot_connect"
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_ALLOW_ACCESS, default=self._allow_access): bool,
            vol.Required(ADVANCED): section(
                vol.Schema({vol.Optional(CONF_SERVER, default=self._server): str}), {"collapsed": True}),
        }))

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """The home was disconnected in Arrai."""
        return await self.async_step_again()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The user wants another Arrai account."""
        return await self.async_step_again()

    async def async_step_again(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._server = self._entry().data[CONF_SERVER]
            if await self._make_offer():
                return await self.async_step_link()
            errors["base"] = "cannot_connect"
        return self.async_show_form(step_id="again", errors=errors)

    def _entry(self) -> ConfigEntry:
        return self._get_reauth_entry() if self.source == SOURCE_REAUTH else self._get_reconfigure_entry()

    async def _make_offer(self) -> bool:
        self._token = new_token()
        try:
            self._offer = await ask(async_get_clientsession(self.hass), self._server, self._token)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return False
        return True

    async def async_step_link(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Arrai opens in a new tab; this step ends by itself once it is confirmed there."""
        if self._waiting is None:
            self._waiting = self.hass.async_create_background_task(
                confirmed(async_get_clientsession(self.hass), self._server, self._token), "arrai linking")
            self._waiting.add_done_callback(self._go_on)
        if not self._waiting.done():
            return self.async_external_step(step_id="link", url=self._offer["url"])
        return self.async_external_step_done(next_step_id="linked")

    @callback
    def _go_on(self, waiting: asyncio.Task) -> None:
        async def move() -> None:
            flow = self.hass.config_entries.flow
            try:
                await flow.async_configure(flow_id=self.flow_id, user_input={})
                # The page takes the last step, unless the phone put it to sleep
                # while its user was in Arrai.
                await asyncio.sleep(PAGE_TIME)
                await flow.async_configure(flow_id=self.flow_id, user_input={})
            except UnknownFlow:
                pass  # done, or the user has closed the window

        if not waiting.cancelled():
            self.hass.async_create_background_task(move(), "arrai linked")

    async def async_step_linked(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._waiting is None or not self._waiting.done() or not self._waiting.result():
            return self.async_abort(reason="not_confirmed")
        data = {CONF_SERVER: self._server, CONF_TOKEN: self._token, CONF_HOME_URL: self._offer["home_url"]}
        if self.source in (SOURCE_REAUTH, SOURCE_RECONFIGURE):
            return self.async_update_reload_and_abort(self._entry(), data=data)
        return self.async_create_entry(title="Arrai", data=data, options={CONF_ALLOW_ACCESS: self._allow_access})

    @callback
    def async_remove(self) -> None:
        if self._waiting and not self._waiting.done():
            self._waiting.cancel()


class ArraiOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Required(CONF_ALLOW_ACCESS, default=self.config_entry.options.get(CONF_ALLOW_ACCESS, True)): bool,
        }))
