"""The Arrai side: get linked once, then keep one outgoing WebSocket."""

import asyncio
import json
import logging
import random
import secrets
from collections.abc import Callable

import aiohttp

from . import VERSION, ops
from .ha import HaError, Home

log = logging.getLogger("custom_components.arrai" if __name__.startswith("custom_components.") else "arrai")

HEARTBEAT = 30
MAX_PARALLEL = 4
TIMEOUT = aiohttp.ClientTimeout(total=20)
# How long a link shown to the user keeps working, and how often we ask about it.
OFFER_TTL = 30 * 60
OFFER_POLL = 3
RETRY_REFUSED = 60


class NotLinked(Exception):
    pass


def check_server(url: str) -> str:
    """The home's key travels on this connection, so it must be encrypted."""
    url = url.strip().rstrip("/")
    if not url.startswith(("https://", "http://127.0.0.1:")):
        raise ValueError(f"The server address must start with https:// (got {url})")
    return url


def new_token() -> str:
    """This home's key. We make it ourselves; Arrai only ever stores its hash."""
    return secrets.token_urlsafe(32)


async def ask(http: aiohttp.ClientSession, server: str, token: str) -> dict:
    """{linked, url, home_url}: has somebody confirmed `url` in Arrai yet?"""
    async with http.post(f"{server}/agent/link", headers={"Authorization": f"Bearer {token}"},
                         timeout=TIMEOUT, allow_redirects=False) as r:
        r.raise_for_status()
        answer = await r.json()
    if not all(str(answer.get(k)).startswith(("https://", "http://127.0.0.1:")) for k in ("url", "home_url")):
        raise aiohttp.ClientError("unexpected answer")  # it becomes a link for the user to press
    return answer


async def confirmed(http: aiohttp.ClientSession, server: str, token: str) -> bool:
    """Wait until the user confirms the link, False when they did not in time."""
    loop = asyncio.get_running_loop()
    until = loop.time() + OFFER_TTL
    while loop.time() < until:
        try:
            if (await ask(http, server, token))["linked"]:
                return True
        except (aiohttp.ClientError, TimeoutError, ValueError):
            pass  # a blip while the user is reading; the next one may work
        await asyncio.sleep(OFFER_POLL)
    return False


async def redeem(http: aiohttp.ClientSession, server: str, code: str) -> str:
    """The other way: a code the user copied from Arrai -> this home's key."""
    async with http.post(f"{server}/agent/pair", json={"code": code, "version": VERSION},
                         timeout=TIMEOUT, allow_redirects=False) as r:
        if r.status != 200 and r.status < 500:
            raise NotLinked("Arrai did not accept the code. Codes work once and expire: get a new one in Arrai")
        r.raise_for_status()
        return (await r.json())["token"]


class Link:
    """Keeps a linked home connected."""

    def __init__(self, http: aiohttp.ClientSession, ha: Home, server: str, token: str,
                 on_refused: Callable[[], None] = lambda: None):
        self._http = http
        self._ha = ha
        self._server = server
        self._token = token
        self._on_refused = on_refused
        self._busy = asyncio.Semaphore(MAX_PARALLEL)
        self.online = False
        self.problem: str | None = None

    async def run(self) -> None:
        delay, refused = 1.0, 0
        while True:
            try:
                await self._session()
                delay, refused = 1.0, 0
                log.info("Connection closed, reconnecting")
            except NotLinked:
                refused += 1
                delay = RETRY_REFUSED
                # Once may be a hiccup on the way; the second time it is an answer.
                if refused == 2:
                    log.error("This home was disconnected in Arrai. Link it again")
                    self._on_refused()
            except (aiohttp.ClientError, TimeoutError, OSError) as e:
                log.warning("Cannot reach Arrai (%s), trying again in about %.0f s", type(e).__name__, delay)
            # Jitter, so a restart on our side does not bring every home back at once.
            await asyncio.sleep(delay * random.uniform(0.5, 1.5))
            delay = min(delay * 2, 60.0)

    async def _session(self) -> None:
        try:
            ws = await self._http.ws_connect(
                f"{self._server}/agent/ws", headers={"Authorization": f"Bearer {self._token}"},
                heartbeat=HEARTBEAT, max_msg_size=256 * 1024,
            )
        except aiohttp.WSServerHandshakeError as e:
            if e.status in (401, 403):
                raise NotLinked from e
            raise
        tasks: set[asyncio.Task] = set()
        try:
            await ws.send_json(await self._hello())
            self.online = True
            log.info("Connected to Arrai")
            async for msg in ws:
                if msg.type is not aiohttp.WSMsgType.TEXT:
                    continue
                task = asyncio.create_task(self._answer(ws, msg.data))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
        finally:
            self.online = False
            for t in tasks:
                t.cancel()
            await ws.close()

    async def _hello(self) -> dict:
        hello = {"type": "hello", "version": VERSION, "operations": sorted(ops.OPERATIONS)}
        self.problem = None
        try:
            hello["ha_version"] = await self._ha.version()
            await self._ha.prepare()
        except HaError as e:
            log.error("Home Assistant is not ready: %s", e)
            hello["problem"] = self.problem = e.code
        return hello

    async def _answer(self, ws: aiohttp.ClientWebSocketResponse, raw: str) -> None:
        try:
            msg = json.loads(raw)
            call_id, op, args = msg["id"], msg["op"], msg.get("args") or {}
        except (ValueError, KeyError, TypeError):
            return
        async with self._busy:
            try:
                reply = {"id": call_id, "result": await ops.run(self._ha, op, args)}
                log.info("%s: ok", op)
            except HaError as e:
                reply = {"id": call_id, "error": {"code": e.code, "message": str(e)}}
                log.info("%s: %s", op, e.code)
            except Exception:  # noqa: BLE001 - one bad call must not drop the link
                log.exception("%s failed", op)
                reply = {"id": call_id, "error": {"code": "module_error", "message": "The Arrai module failed"}}
        if not ws.closed:
            await ws.send_json(reply)
