"""Run: uvicorn --factory cwbot.app:create_app

Webhook service registered as the Chatwoot Agent Bot's outgoing URL.

- only `message_created` + incoming + public messages wake the bot
- duplicate deliveries of the same message are ignored
- a burst of messages is debounced: the bot answers once, after the patient pauses
"""

from __future__ import annotations

import asyncio
import logging
import os

from fastapi import FastAPI, Request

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
        ev = await request.json()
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

