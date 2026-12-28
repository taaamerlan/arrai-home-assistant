"""The Home Assistant side: the tools of its own Assist API.

Assist only ever offers what the user exposed to it, so that choice, made in
Home Assistant, bounds everything this program can see or do.
"""

import json

import yaml


class HaError(Exception):
    """`code` is for the server, the text is for the log and the assistant."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Home:
    """What the operations need. The integration and the app each reach Assist their own way."""

    allow_access = True  # the owner's switch for locks, gates and doors

    def __init__(self):
        self._tools: dict[str, str] = {}

    async def version(self) -> str:
        raise NotImplementedError

    async def _tool_names(self) -> list[str]:
        raise NotImplementedError

    async def _call_tool(self, name: str, args: dict) -> dict:
        """The tool's answer. Raises `ha_refused` when Assist says no."""
        raise NotImplementedError

    async def _climates(self) -> list[dict]:
        """The attributes of every thermostat, shared or not."""
        raise NotImplementedError

    async def prepare(self) -> None:
        # 2026.8 says `HassTurnOn`, later releases `intent__HassTurnOn`.
        self._tools = {name.rsplit("__", 1)[-1]: name for name in await self._tool_names()}

    async def call(self, tool: str, args: dict) -> dict:
        # Tools come and go with what is exposed, so look again before giving up.
        if tool not in self._tools:
            await Home.prepare(self)
        if tool not in self._tools:
            raise HaError("not_available", "No device that can do this is shared with Assist in Home Assistant")
        return await self._call_tool(self._tools[tool], args)

    async def entities(self, **filters) -> list[dict]:
        """The current state of the shared entities, [] when none match."""
        try:
            data = await self.call("GetLiveContext", {k: v for k, v in filters.items() if v})
        except HaError as e:
            if e.code == "ha_refused":
                return []
            raise
        body = data["result"]
        # One line of prose, then a YAML list.
        parsed = yaml.safe_load(body[body.index("\n") + 1:]) if "\n" in body else None
        return parsed if isinstance(parsed, list) else []

    async def climate_details(self) -> dict[str, dict]:
        """name -> what a thermostat allows (limits, step) and is doing.

        Assist leaves these out, and the full list of states also has what is
        not shared. So only a name that one thermostat has is answered: then it
        cannot describe a hidden one in place of a shared one.
        """
        found: dict[str, dict | None] = {}
        for attributes in await self._climates():
            name = str(attributes.get("friendly_name", "")).strip()
            found[name] = None if name in found else attributes
        return {name: a for name, a in found.items() if a}


def error_text(text: str) -> str:
    try:
        return str(json.loads(text)["error"])
    except (ValueError, KeyError, TypeError):
        return text[:300]
