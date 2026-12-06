"""Run the Telegram bot with a small health check on :8081, for the container.

The Discord bot's server.py does the same for Discord on :8080. They run as two
containers from one image (see docker-compose.yml), so a crash or a bad token
on one side can't take the other down.

The health server is only for Docker's healthcheck and isn't published: the
Telegram bot uses long polling, so nothing outside ever connects to it.
"""

import asyncio
import functools
import json
import logging
import os
import signal

from aiohttp import web
from dotenv import load_dotenv
from telegram.ext import Application

from telegram_bot import ALLOWED_UPDATES, announce, build_application

compact_json = functools.partial(json.dumps, separators=(",", ":"))
APP_KEY = web.AppKey("telegram", Application)


async def health(request: web.Request) -> web.Response:
    app = request.app[APP_KEY]
    polling = app.running and app.updater is not None and app.updater.running
    return web.json_response(
        {"status": "healthy" if polling else "unhealthy", "bot": "online" if polling else "offline"},
        status=200 if polling else 503,
        dumps=compact_json,
    )


async def run() -> None:
    token = os.environ.get("TELEGRAM_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_TOKEN is not set")

    app = build_application(token)
    web_app = web.Application()
    web_app[APP_KEY] = app
    web_app.router.add_get("/", health)
    web_app.router.add_get("/health", health)
    runner = web.AppRunner(web_app, access_log=None, keepalive_timeout=30)
    await runner.setup()

    # Python running as PID 1 in a container ignores SIGTERM unless it installs
    # a handler, so without this `docker compose down` waits 10s and kills it.
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        async with app:  # initialize() and, on the way out, shutdown()
            await app.start()
            await app.updater.start_polling(allowed_updates=ALLOWED_UPDATES)
            await announce(app)
            await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "8081"))).start()
            await stop.wait()
            await app.updater.stop()
            await app.stop()
    finally:
        await runner.cleanup()


def main() -> None:
    load_dotenv()
    # Default format on purpose: docker already timestamps each line.
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per poll otherwise
    asyncio.run(run())


if __name__ == "__main__":
    main()
