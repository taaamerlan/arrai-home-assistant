import asyncio
import json
import logging
import os
import sys
from pathlib import Path

import aiohttp

from . import VERSION
from .ha import HomeAssistant
from .link import Link

DEFAULT_SERVER = "https://ha-mcp.arrai.eu"


def settings() -> tuple[str, str, str, str, Path]:
    """(Home Assistant URL, its token, server, code, data directory)."""
    data = Path(os.getenv("DATA_DIR", "/data"))
    if token := os.getenv("SUPERVISOR_TOKEN"):  # Home Assistant OS
        options = json.loads((data / "options.json").read_text())
        os.environ["ARRAI_ALLOW_ACCESS"] = "1" if options.get("allow_access", True) else "0"
        return "http://supervisor/core", token, options.get("server") or DEFAULT_SERVER, options.get("code") or "", data
    url, token = os.getenv("HA_URL"), os.getenv("HA_TOKEN")  # Docker
    if not url or not token:
        sys.exit("Set HA_URL (for example http://192.168.1.10:8123) and HA_TOKEN")
    return url, token, os.getenv("ARRAI_SERVER") or DEFAULT_SERVER, os.getenv("ARRAI_CODE", ""), data


async def main() -> None:
    ha_url, ha_token, server, code, data = settings()
    data.mkdir(parents=True, exist_ok=True)
    logging.getLogger("arrai").info("Arrai for Home Assistant %s", VERSION)
    async with aiohttp.ClientSession() as session:
        await Link(session, HomeAssistant(session, ha_url, ha_token), server, code, data).run()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
