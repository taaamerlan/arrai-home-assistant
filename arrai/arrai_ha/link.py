"""The Arrai side: pair once with a code, then keep one outgoing WebSocket."""

import asyncio
import hashlib
import json
import logging
import os
import random
from pathlib import Path

import aiohttp

from . import VERSION, ops
from .ha import HaError, HomeAssistant

log = logging.getLogger("arrai")

HEARTBEAT = 30
MAX_PARALLEL = 4


class NotLinked(Exception):
    pass


def check_server(url: str) -> str:
    """The home's token travels on this connection, so it must be encrypted."""
    if not url.startswith("https://") and os.getenv("ARRAI_INSECURE") != "1":
        raise SystemExit(f"The server address must start with https:// (got {url})")
    return url.rstrip("/")


class Link:
    def __init__(self, session: aiohttp.ClientSession, ha: HomeAssistant, server: str, code: str, data_dir: Path):
        self._http = session
        self._ha = ha
        self._server = check_server(server)
        self._code = "".join(c for c in code.upper() if c.isalnum())
        self._file = data_dir / "link.json"
        self._busy = asyncio.Semaphore(MAX_PARALLEL)

    def _saved(self) -> dict:
        try:
            return json.loads(self._file.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, token: str) -> None:
        fd = os.open(self._file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"token": token, "code": self._code_id(), "server": self._server}, f)

    def _code_id(self) -> str:
        return hashlib.sha256(self._code.encode()).hexdigest()

    async def _token(self) -> str:
        saved = self._saved()
        # The code stays in the settings after it was used, so only a code we
        # have not used yet means "link this home again".
        if saved.get("server") == self._server and (not self._code or saved.get("code") == self._code_id()):
            return saved["token"]
        if not self._code:
            raise NotLinked("No code yet. Open Arrai, connect Home Assistant and enter the code you see")
        async with self._http.post(
            f"{self._server}/agent/pair", json={"code": self._code, "version": VERSION},
            timeout=aiohttp.ClientTimeout(total=20), allow_redirects=False,
        ) as r:
            if r.status != 200 and r.status < 500:
                raise NotLinked("Arrai did not accept the code. Codes work once and expire: get a new one in Arrai")
            r.raise_for_status()
            token = (await r.json())["token"]
        self._save(token)
        log.info("This home is now linked to your Arrai account")
        return token

    async def run(self) -> None:
        delay = 1.0
        while True:
            try:
                token = await self._token()
                await self._session(token)
                delay = 1.0
                log.info("Connection closed, reconnecting")
            except NotLinked as e:
                log.error("%s", e)
                delay = 60.0
            except (aiohttp.ClientError, TimeoutError, OSError) as e:
                log.warning("Cannot reach Arrai (%s), trying again in about %.0f s", type(e).__name__, delay)
            # Jitter, so a restart on our side does not bring every home back at once.
            await asyncio.sleep(delay * random.uniform(0.5, 1.5))
            delay = min(delay * 2, 60.0)

    async def _session(self, token: str) -> None:
        try:
            ws = await self._http.ws_connect(
                f"{self._server}/agent/ws", headers={"Authorization": f"Bearer {token}"},
                heartbeat=HEARTBEAT, max_msg_size=256 * 1024,
            )
        except aiohttp.WSServerHandshakeError as e:
            if e.status in (401, 403):
                raise NotLinked("This home was disconnected in Arrai. Get a new code there to link it again") from e
            raise
        tasks: set[asyncio.Task] = set()
        try:
            await ws.send_json(await self._hello())
            log.info("Connected to Arrai")
            async for msg in ws:
                if msg.type is not aiohttp.WSMsgType.TEXT:
                    continue
                task = asyncio.create_task(self._answer(ws, msg.data))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
        finally:
            for t in tasks:
                t.cancel()
            await ws.close()

    async def _hello(self) -> dict:
        hello = {"type": "hello", "version": VERSION, "operations": sorted(ops.OPERATIONS)}
        try:
            hello["ha_version"] = await self._ha.version()
            await self._ha.prepare()
        except HaError as e:
            log.error("Home Assistant is not ready: %s", e)
            hello["problem"] = e.code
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
