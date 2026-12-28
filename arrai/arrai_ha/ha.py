"""The Home Assistant side: a small client for its own MCP endpoint.

`/api/mcp/assist` only ever offers what the user exposed to Assist, so that
choice, made in Home Assistant, bounds everything this program can see or do.
"""

import json

import aiohttp
import yaml

ASSIST = "/api/mcp/assist"
FLOW = "/api/config/config_entries/flow"
TIMEOUT = aiohttp.ClientTimeout(total=15)


class HaError(Exception):
    """`code` is for the server, the text is for the log and the assistant."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class HomeAssistant:
    def __init__(self, session: aiohttp.ClientSession, base_url: str, token: str):
        self._http = session
        self._base = base_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }
        self._tools: dict[str, str] = {}

    async def _request(self, method: str, path: str, body=None):
        try:
            async with self._http.request(
                method, self._base + path, json=body, headers=self._headers,
                timeout=TIMEOUT, allow_redirects=False,
            ) as r:
                text = await r.text()
                status = r.status
        except (aiohttp.ClientError, TimeoutError) as e:
            raise HaError("ha_unreachable", f"Home Assistant does not answer: {type(e).__name__}") from e
        if status == 401:
            raise HaError("ha_token_rejected", "Home Assistant rejected the access token")
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text

    async def version(self) -> str:
        status, body = await self._request("GET", "/api/config")
        if status != 200 or not isinstance(body, dict):
            raise HaError("ha_unreachable", f"Home Assistant answered {status}")
        return str(body.get("version", "?"))

    async def _rpc(self, method: str, params: dict | None = None):
        msg = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            msg["params"] = params
        status, body = await self._request("POST", ASSIST, msg)
        if status == 404:
            raise HaError("mcp_off", "The Model Context Protocol integration is not set up in Home Assistant")
        if status != 200 or not isinstance(body, dict):
            raise HaError("ha_error", f"Home Assistant answered {status}")
        if "error" in body:
            raise HaError("ha_error", str(body["error"].get("message", "unknown error")))
        return body["result"]

    async def prepare(self) -> None:
        """Make sure the tools are there, adding the MCP integration if we may."""
        try:
            await self._load_tools()
            return
        except HaError as e:
            if e.code != "mcp_off":
                raise
        # Needs an administrator token. On Home Assistant OS we have one; a
        # Docker user may have given us a limited user, which is the better
        # choice, and then adds the integration by hand.
        try:
            status, flow = await self._request("POST", FLOW, {"handler": "mcp_server"})
            if status == 200 and isinstance(flow, dict) and flow.get("type") == "form":
                await self._request("POST", f"{FLOW}/{flow['flow_id']}", {})
        except HaError as e:
            # The token has just worked, so a 401 here means "not an administrator".
            if e.code != "ha_token_rejected":
                raise
        await self._load_tools()

    async def _load_tools(self) -> None:
        result = await self._rpc("tools/list")
        # 2026.8 says `HassTurnOn`, later releases `intent__HassTurnOn`.
        self._tools = {t["name"].rsplit("__", 1)[-1]: t["name"] for t in result["tools"]}

    async def call(self, tool: str, args: dict):
        # Tools come and go with what is exposed, so look again before giving up.
        if tool not in self._tools:
            await self._load_tools()
        if tool not in self._tools:
            raise HaError("not_available", "No device that can do this is shared with Assist in Home Assistant")
        result = await self._rpc("tools/call", {"name": self._tools[tool], "arguments": args})
        text = "".join(c.get("text", "") for c in result.get("content", []))
        if result.get("isError"):
            raise HaError("ha_refused", _error_text(text))
        return json.loads(text)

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

        Assist leaves these out and `/api/states` has them, but it also lists
        what is not shared. So only a name that one thermostat has is answered:
        then it cannot describe a hidden one in place of a shared one.
        """
        try:
            status, states = await self._request("GET", "/api/states")
        except HaError:
            return {}
        found: dict[str, dict | None] = {}
        for s in states if status == 200 and isinstance(states, list) else []:
            if str(s.get("entity_id", "")).startswith("climate."):
                attributes = s.get("attributes") or {}
                name = str(attributes.get("friendly_name", "")).strip()
                found[name] = None if name in found else attributes
        return {name: a for name, a in found.items() if a}


def _error_text(text: str) -> str:
    try:
        return str(json.loads(text)["error"])
    except (ValueError, KeyError, TypeError):
        return text[:300]
