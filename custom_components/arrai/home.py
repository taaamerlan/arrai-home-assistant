"""Home Assistant from inside: the Assist API itself, with no token and no MCP."""

from homeassistant.const import __version__
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import llm

from .arrai_ha.ha import HaError, Home
from .const import DOMAIN

try:
    from probatio import Invalid
except ImportError:  # Home Assistant before it moved off voluptuous
    from voluptuous import Invalid


class HassHome(Home):
    def __init__(self, hass: HomeAssistant, allow_access: bool):
        super().__init__()
        self._hass = hass
        self.allow_access = allow_access

    async def version(self) -> str:
        return __version__

    async def _api(self) -> llm.APIInstance:
        context = llm.LLMContext(platform=DOMAIN, context=Context(), language="*",
                                 assistant="conversation", device_id=None)
        try:
            return await llm.async_get_api(self._hass, llm.LLM_API_ASSIST, context)
        except HomeAssistantError as e:
            raise HaError("ha_error", f"Assist is not available: {e}") from e

    async def _tool_names(self) -> list[str]:
        return [tool.name for tool in (await self._api()).tools]

    async def _call_tool(self, name: str, args: dict) -> dict:
        try:
            result = await (await self._api()).async_call_tool(llm.ToolInput(tool_name=name, tool_args=args))
        except (HomeAssistantError, Invalid) as e:
            raise HaError("ha_refused", f"Error calling tool: {e}") from e
        data = getattr(result, "data", result)  # a plain dict in older versions
        if getattr(result, "error", False):
            raise HaError("ha_refused", str(data.get("error") or data)[:300])
        return data

    async def _climates(self) -> list[dict]:
        return [dict(s.attributes) for s in self._hass.states.async_all("climate")]
