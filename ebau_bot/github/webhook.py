"""Optional GitHub webhook receiver for real-time updates on a host with a public URL.

Only started when GITHUB_WEBHOOK_SECRET is set. Every delivery must carry a valid
X-Hub-Signature-256 (HMAC SHA-256 of the raw body with the shared secret), compared in constant time;
anything else is rejected with 401. Deliveries are de-duplicated by their delivery ID, and the events
go through the same handlers as polling, so a delivery GitHub retries is never posted twice.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from typing import TYPE_CHECKING

from aiohttp import web

from .. import config

if TYPE_CHECKING:
    from .service import GitHubService

log = logging.getLogger("ebau.webhook")

MAX_BODY = 5 * 1024 * 1024


def valid_signature(secret: str, body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


class WebhookServer:
    def __init__(self, service: "GitHubService", secret: str):
        self.service = service
        self.secret = secret
        self.runner: web.AppRunner | None = None

    async def start(self) -> None:
        app = web.Application(client_max_size=MAX_BODY)
        app.router.add_post(config.WEBHOOK_PATH, self.handle)
        app.router.add_get("/health", lambda _: web.Response(text="ok"))
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "0.0.0.0", config.WEBHOOK_PORT).start()
        self.service.webhook_active = True
        log.info("GitHub webhook listening on port %d at %s", config.WEBHOOK_PORT, config.WEBHOOK_PATH)

    async def stop(self) -> None:
        if self.runner:
            await self.runner.cleanup()

    async def handle(self, request: web.Request) -> web.Response:
        body = await request.read()
        if not valid_signature(self.secret, body, request.headers.get("X-Hub-Signature-256")):
            log.warning("Rejected a webhook delivery with a missing or wrong signature from %s", request.remote)
            return web.Response(status=401, text="bad signature")
        event = request.headers.get("X-GitHub-Event", "")
        delivery = request.headers.get("X-GitHub-Delivery", "")
        db = self.service.db
        if delivery and db.seen(f"delivery:{delivery}"):
            return web.Response(status=200, text="duplicate")
        try:
            payload = json.loads(body)
        except ValueError:
            return web.Response(status=400, text="bad json")
        if event == "ping":
            db.log_gh("webhook", "ping", True, "GitHub webhook connected")
            return web.Response(text="pong")

        async def run() -> None:
            try:
                await self.service.handle_webhook(event, payload)
                if delivery:
                    db.mark(f"delivery:{delivery}")
            except Exception as ex:
                log.exception("Webhook %s failed", event)
                db.log_gh("webhook", event, False, str(ex))
                self.service.poke()   # polling will catch it up

        asyncio.create_task(run())
        return web.Response(status=202, text="accepted")
