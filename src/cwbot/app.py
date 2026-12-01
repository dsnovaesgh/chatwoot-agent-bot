"""Run: uvicorn --factory cwbot.app:create_app

Webhook service registered as the Chatwoot Agent Bot's outgoing URL.

- only `message_created` + incoming + public messages wake the bot
- duplicate deliveries of the same message are ignored
- a burst of messages is debounced: the bot answers once, after the patient pauses
- with CHATWOOT_WEBHOOK_SECRET set (the Agent Bot's secret), unsigned, forged or stale (> 5 min)
  requests are rejected: Chatwoot signs `{timestamp}.{body}` with HMAC-SHA256
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import time

from fastapi import FastAPI, HTTPException, Request

from .bot import handle
from .brain import get_brain
from .chatwoot import Chatwoot

log = logging.getLogger("cwbot")


class Settings:
    def __init__(self) -> None:
        self.base_url = os.getenv("CHATWOOT_URL", "http://localhost:3000")
        self.token = os.getenv("CHATWOOT_BOT_TOKEN", "")
        self.read_token = os.getenv("CHATWOOT_API_TOKEN") or None  # service user: reads + labels
        self.account_id = int(os.getenv("CHATWOOT_ACCOUNT_ID", "1"))
        self.team_id = int(os.getenv("CHATWOOT_HANDOFF_TEAM_ID", "0")) or None
        self.debounce = float(os.getenv("CW_DEBOUNCE_SECONDS", "4"))
        self.secret = os.getenv("CHATWOOT_WEBHOOK_SECRET") or None


def valid_signature(secret: str, body: bytes, timestamp: str | None, signature: str | None,
                    now: float | None = None, max_age: int = 300) -> bool:
    if not timestamp or not signature or not timestamp.isdigit():
        return False
    if abs((now or time.time()) - int(timestamp)) > max_age:
        return False  # replayed or badly delayed
    expected = "sha256=" + hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def create_app(settings: Settings | None = None, cw: Chatwoot | None = None, brain=None) -> FastAPI:
    s = settings or Settings()
    app = FastAPI(title="Chatwoot agent bot")
    app.state.cw = cw or Chatwoot(s.base_url, s.token, s.account_id, read_token=s.read_token)
    app.state.brain = brain or get_brain()
    app.state.seen: set[int] = set()
    app.state.timers: dict[int, asyncio.Task] = {}
    app.state.outcomes: list = []

    async def run_later(cid: int) -> None:
        await asyncio.sleep(s.debounce)
        try:
            out = await handle(app.state.cw, cid, app.state.brain, s.team_id)
            app.state.outcomes.append((cid, out))
            log.info("conversation %s: %s %s", cid, out.why, out.action)
        except Exception:
            log.exception("conversation %s failed", cid)
        finally:
            app.state.timers.pop(cid, None)

    @app.get("/health")
    async def health() -> dict:
        return {"ok": True, "pending_timers": len(app.state.timers)}

    @app.post("/chatwoot/webhook")
    async def webhook(request: Request) -> dict:
        body = await request.body()
        if s.secret and not valid_signature(s.secret, body, request.headers.get("x-chatwoot-timestamp"),
                                            request.headers.get("x-chatwoot-signature")):
            raise HTTPException(401, "invalid signature")
        ev = json.loads(body)
        if ev.get("event") != "message_created" or ev.get("message_type") != "incoming" or ev.get("private"):
            return {"ignored": "not an incoming public message"}
        mid, cid = ev.get("id"), (ev.get("conversation") or {}).get("id")
        if mid in app.state.seen:
            return {"ignored": "duplicate delivery"}
        app.state.seen.add(mid)
        if (t := app.state.timers.get(cid)) and not t.done():
            t.cancel()  # patient still typing: restart the wait
        app.state.timers[cid] = asyncio.create_task(run_later(cid))
        return {"scheduled": cid}

    return app

