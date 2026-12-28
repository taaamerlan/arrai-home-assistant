"""The app's page: who may see it, and that the link on it really links the home."""

import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT / "arrai"), str(ROOT / "custom_components" / "arrai")]

import app as app_module  # noqa: E402
import page  # noqa: E402
from arrai_ha import link  # noqa: E402
from arrai_ha.ha import Home  # noqa: E402


class FakeHome(Home):
    async def version(self):
        return "2026.12.3"

    async def _tool_names(self):
        return []


class Arrai:
    """Arrai's end: confirms links and accepts the sockets of linked homes."""

    def __init__(self):
        self.linked, self.online, self.answer = set(), [], {}
        self.app = web.Application()
        self.app.router.add_post("/agent/link", self.link)
        self.app.router.add_post("/agent/pair", self.pair)
        self.app.router.add_get("/agent/ws", self.ws)

    def confirm(self, url):
        self.linked.add(url.split("#")[1])

    async def link(self, request):
        claim = hashlib.sha256(request.headers["Authorization"][7:].encode()).hexdigest()
        return web.json_response({"linked": claim in self.linked, "url": f"https://arrai.test/link-home#{claim}",
                                  "home_url": "https://arrai.test/home"} | self.answer)

    async def pair(self, request):
        if (await request.json())["code"] != "GOODCODE":
            return web.json_response({}, status=403)
        self.linked.add(hashlib.sha256(b"paired").hexdigest())
        return web.json_response({"token": "paired"})

    async def ws(self, request):
        token = request.headers["Authorization"][7:]
        if hashlib.sha256(token.encode()).hexdigest() not in self.linked:
            raise web.HTTPForbidden
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.online.append(token)
        async for _ in ws:
            pass
        return ws


def play(scenario, tmp_path, monkeypatch, code=""):
    monkeypatch.setattr(link, "OFFER_POLL", 0.02)

    async def run():
        arrai = Arrai()
        async with TestServer(arrai.app) as server, ClientSession() as http:
            it = app_module.App(http, FakeHome(), str(server.make_url("")).rstrip("/"), code, tmp_path)
            async with TestClient(TestServer(page.build(it, "127.0.0.1"))) as browser:
                async def look(query=""):
                    return await (await browser.get("/state" + query)).json()

                async def until(state, query=""):
                    for _ in range(100):
                        if (s := await look(query))["state"] == state:
                            return s
                        await asyncio.sleep(0.02)
                    raise AssertionError(s)
                await scenario(it, arrai, browser, look, until)
            for t in (it._running, it._offering):
                if t:
                    t.cancel()
    asyncio.run(run())


def test_the_button_links_the_home(tmp_path, monkeypatch):
    async def scenario(it, arrai, browser, look, until):
        await it.start()
        first = await look()
        assert first["state"] == "waiting" and first["qr"]["size"] > 20
        assert (await look())["url"] == first["url"]  # the page asks again and again, the link stays
        assert it.token is None and it.offer not in json.dumps(first)
        arrai.confirm(first["url"])
        s = await until("online")
        assert s["home_url"] == "https://arrai.test/home" and "url" not in s
        assert arrai.online == [it.token] and (tmp_path / "link.json").stat().st_mode & 0o777 == 0o600
    play(scenario, tmp_path, monkeypatch)


def test_another_account_only_when_asked_and_confirmed(tmp_path, monkeypatch):
    async def scenario(it, arrai, browser, look, until):
        await it.start()
        arrai.confirm((await look())["url"])
        links = (await until("online"))["links"]
        old = it.token
        again = f"?again={links}"
        url = (await look(again))["url"]
        assert it.token == old and (await look())["state"] == "online"  # nothing has changed yet
        arrai.confirm(url)
        await until("online", again)  # used, so the wish lapses by itself
        assert it.token != old and arrai.online == [old, it.token]
    play(scenario, tmp_path, monkeypatch)


def test_a_code_still_works_and_is_used_once(tmp_path, monkeypatch):
    async def scenario(it, arrai, browser, look, until):
        await it.start()
        await until("online")
        arrai.confirm((await look("?again=0"))["url"])
        await until("online", "?again=0")
        newer = it.token
        assert newer != "paired"
        await it.start()  # a restart with the same code left in the settings
        assert it.token == newer
    play(scenario, tmp_path, monkeypatch, code="good-code")


def test_only_home_assistant_may_open_the_page(tmp_path, monkeypatch):
    async def scenario(it, arrai, browser, look, until):
        async with TestClient(TestServer(page.build(it))) as stranger:
            for path in ("/", "/state", "/page.js"):
                assert (await stranger.get(path)).status == 403
        assert it.offer is None
        r = await browser.get("/")
        assert r.status == 200 and "default-src 'none'" in r.headers["Content-Security-Policy"]
    play(scenario, tmp_path, monkeypatch)


@pytest.mark.parametrize("url", ["javascript:alert(1)", "http://evil.example/x", None])
def test_a_strange_link_never_reaches_the_page(tmp_path, monkeypatch, url):
    async def scenario(it, arrai, browser, look, until):
        arrai.answer = {"url": url}
        assert await look() == {"state": "no_server"}
    play(scenario, tmp_path, monkeypatch)


def test_versions_agree():
    from arrai_ha import VERSION
    assert json.loads((ROOT / "custom_components/arrai/manifest.json").read_text())["version"] == VERSION
    assert f'version: "{VERSION}"' in (ROOT / "arrai/config.yaml").read_text()


def test_every_language_has_every_text():
    def keys(d, at=""):
        return {k for a, b in d.items() for k in (keys(b, f"{at}{a}.") if isinstance(b, dict) else {at + a})}
    files = [json.loads(f.read_text()) for f in (ROOT / "custom_components/arrai/translations").glob("*.json")]
    assert len(files) == 4 and all(keys(f) == keys(files[0]) for f in files)
