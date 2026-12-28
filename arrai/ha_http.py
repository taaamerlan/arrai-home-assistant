"""Home Assistant from outside: its MCP endpoint, called with a token."""

import json

import aiohttp

from arrai_ha.ha import HaError, Home, error_text

ASSIST = "/api/mcp/assist"
FLOW = "/api/config/config_entries/flow"
TIMEOUT = aiohttp.ClientTimeout(total=15)


class HttpHome(Home):
    def __init__(self, session: aiohttp.ClientSession, base_url: str, token: str):
        super().__init__()
        self._http = session
        self._base = base_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }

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
            await super().prepare()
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
        await super().prepare()

    async def _tool_names(self) -> list[str]:
        return [t["name"] for t in (await self._rpc("tools/list"))["tools"]]

    async def _call_tool(self, name: str, args: dict) -> dict:
        result = await self._rpc("tools/call", {"name": name, "arguments": args})
        text = "".join(c.get("text", "") for c in result.get("content", []))
        if result.get("isError"):
            raise HaError("ha_refused", error_text(text))
        return json.loads(text)

    async def _climates(self) -> list[dict]:
        try:
            status, states = await self._request("GET", "/api/states")
        except HaError:
            return []
        return [s.get("attributes") or {} for s in (states if status == 200 and isinstance(states, list) else [])
                if str(s.get("entity_id", "")).startswith("climate.")]
