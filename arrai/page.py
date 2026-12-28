"""The page of the app inside Home Assistant: one button that links this home."""

import logging
from pathlib import Path

import aiohttp
import segno
from aiohttp import web

from arrai_ha.link import ask

log = logging.getLogger("arrai")

# Home Assistant signs the user in and passes the page on from this address
# only. Nobody else may see it: the link on it hands over the home.
INGRESS = "172.30.32.2"
PORT = 8099
FILES = Path(__file__).parent / "www"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def qr(url: str) -> dict:
    rows = [bytes(row) for row in segno.make(url, error="m").matrix_iter(border=2)]
    return {"size": len(rows), "path": "".join(
        f"M{x} {y}h1v1h-1z" for y, row in enumerate(rows) for x, on in enumerate(row) if on)}


async def state(app, again: str | None) -> dict:
    """What the page shows. Looking at it while not linked is what makes the link.
    `again` asks for one although this home is linked, and lapses once that is used."""
    if app.token and not app.refused and again != str(app.links_made):
        try:
            home_url = (await ask(app.http, app.server, app.token))["home_url"]
        except (aiohttp.ClientError, TimeoutError, ValueError):
            home_url = None
        return {"state": "online" if app.link and app.link.online else "offline",
                "problem": app.link.problem if app.link else None, "home_url": home_url, "links": app.links_made}
    try:
        offer = await ask(app.http, app.server, app.make_offer())
    except (aiohttp.ClientError, TimeoutError, ValueError) as e:
        log.warning("Cannot reach Arrai: %s", type(e).__name__)
        return {"state": "no_server"}
    return {"state": "waiting", "url": offer["url"], "qr": qr(offer["url"])}


def build(app, allowed: str = INGRESS) -> web.Application:
    @web.middleware
    async def guard(request: web.Request, handler):
        if request.remote != allowed:
            raise web.HTTPForbidden
        response = await handler(request)
        response.headers.update(HEADERS)
        return response

    async def file(request):
        return web.FileResponse(FILES / (request.path.strip("/") or "index.html"))

    async def get_state(request):
        return web.json_response(await state(app, request.query.get("again")))

    server = web.Application(middlewares=[guard])
    server.router.add_get("/state", get_state)
    for name in ("", "page.js", "page.css", "icon.png"):  # only these, by name
        server.router.add_get("/" + name, file)
    return server


async def serve(app) -> None:
    runner = web.AppRunner(build(app), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
