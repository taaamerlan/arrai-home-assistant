"""The Arrai app for Home Assistant OS, and the Docker image for a home without either."""

import asyncio
import hashlib
import json
import logging
import os
import sys
from pathlib import Path

import aiohttp

from arrai_ha import DEFAULT_SERVER, VERSION
from arrai_ha.link import Link, NotLinked, check_server, confirmed, new_token, redeem
from ha_http import HttpHome
from page import serve

log = logging.getLogger("arrai")


class App:
    """Which key this home has, and the connection made with it."""

    def __init__(self, http: aiohttp.ClientSession, home: HttpHome, server: str, code: str, data: Path):
        self.http = http
        self.server = server
        self._home = home
        self._code = "".join(c for c in code.upper() if c.isalnum())
        self._file = data / "link.json"
        self.link: Link | None = None
        self.refused = False
        self.links_made = 0  # since the start
        self._running: asyncio.Task | None = None
        self.offer: str | None = None  # a key whose link is on the page, not confirmed yet
        self._offering: asyncio.Task | None = None

    # ---- the key ----

    def _saved(self) -> dict:
        try:
            saved = json.loads(self._file.read_text())
        except (OSError, ValueError):
            return {}
        return saved if saved.get("server") == self.server else {}

    def _save(self, token: str) -> None:
        fd = os.open(self._file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"token": token, "code": self._code_id(), "server": self.server}, f)

    def _code_id(self) -> str:
        return hashlib.sha256(self._code.encode()).hexdigest()

    @property
    def token(self) -> str | None:
        return self._saved().get("token")

    async def start(self) -> None:
        saved = self._saved()
        # The code stays in the settings after it was used, so only a code we
        # have not used yet means "link this home again".
        if self._code and saved.get("code") != self._code_id():
            await self._redeem()
        if token := self.token:
            self._connect(token)
        elif not self._code:
            log.info("Not linked yet. Open the web UI of this app and press the button there")

    async def _redeem(self) -> None:
        while True:
            try:
                self._save(await redeem(self.http, self.server, self._code))
                log.info("This home is now linked to your Arrai account")
                return
            except NotLinked as e:
                log.error("%s", e)
                return
            except (aiohttp.ClientError, TimeoutError, OSError) as e:
                log.warning("Cannot reach Arrai (%s), trying again", type(e).__name__)
                await asyncio.sleep(10)

    def _connect(self, token: str) -> None:
        if self._running:
            self._running.cancel()
        self.refused = False
        self.link = Link(self.http, self._home, self.server, token, on_refused=self._on_refused)
        self._running = asyncio.create_task(self.link.run())

    def _on_refused(self) -> None:
        self.refused = True

    # ---- the page ----

    def make_offer(self) -> str:
        """The key behind the link on the page. The same one while it is waiting."""
        if self._offering is None or self._offering.done():
            self.offer = new_token()
            self._offering = asyncio.create_task(self._wait(self.offer))
        return self.offer

    async def _wait(self, token: str) -> None:
        if await confirmed(self.http, self.server, token):
            self._save(token)
            self.links_made += 1
            log.info("This home is now linked to your Arrai account")
            self._connect(token)
        self.offer = None


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("Arrai for Home Assistant %s", VERSION)
    data = Path(os.getenv("DATA_DIR", "/data"))
    data.mkdir(parents=True, exist_ok=True)
    supervisor = os.getenv("SUPERVISOR_TOKEN")
    if supervisor:  # Home Assistant OS
        options = json.loads((data / "options.json").read_text())
        url, token = "http://supervisor/core", supervisor
        server, code, access = options.get("server"), options.get("code"), options.get("allow_access", True)
    else:
        url, token = os.getenv("HA_URL"), os.getenv("HA_TOKEN")
        server, code, access = os.getenv("ARRAI_SERVER"), os.getenv("ARRAI_CODE"), os.getenv("ARRAI_ALLOW_ACCESS") != "0"
        if not url or not token:
            sys.exit("Set HA_URL (for example http://192.168.1.10:8123) and HA_TOKEN")
    try:
        server = check_server(server or DEFAULT_SERVER)
    except ValueError as e:
        sys.exit(str(e))
    async with aiohttp.ClientSession() as http:
        home = HttpHome(http, url, token)
        home.allow_access = access
        app = App(http, home, server, code or "", data)
        if supervisor:
            await serve(app)
        await app.start()
        await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
