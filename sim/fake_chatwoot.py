"""An in-memory Chatwoot: the REST routes the bot calls, and the webhooks Chatwoot would send.

Plugged into the bot through httpx.MockTransport (API) and ASGITransport (webhooks), so whole
conversations, including a human taking over, run in milliseconds and without a server.
"""

from __future__ import annotations

import itertools
import json
import re
import time

import httpx

ROUTE = re.compile(r"/api/v1/accounts/(\d+)/conversations/(\d+)(?:/(\w+))?$")


class FakeChatwoot:
    def __init__(self, account_id: int = 1):
        self.account_id = account_id
        self.convs: dict[int, dict] = {}
        self._ids = itertools.count(1)
        self.api_calls: list[tuple[str, str]] = []

    # ---------------------------------------------------------------- simulation helpers

    def new_conversation(self) -> int:
        cid = len(self.convs) + 1
        self.convs[cid] = {"id": cid, "status": "pending", "labels": [], "custom_attributes": {}, "messages": [],
                           "team_id": None}
        return cid

    def _add(self, cid: int, content: str, mtype: int, private: bool = False, sender: str = "contact") -> dict:
        m = {"id": next(self._ids), "content": content, "message_type": mtype, "private": private,
             "created_at": time.time(), "sender_type": sender}
        self.convs[cid]["messages"].append(m)
        return m

    def patient_says(self, cid: int, text: str) -> dict:
        """Adds the message and returns the webhook payload Chatwoot would POST to the bot."""
        m = self._add(cid, text, 0)
        return {"event": "message_created", "id": m["id"], "content": text, "message_type": "incoming",
                "private": False, "conversation": {"id": cid, "status": self.convs[cid]["status"]},
                "account": {"id": self.account_id}}

    def human_takes_over(self, cid: int, text: str) -> None:
        c = self.convs[cid]
        c["status"] = "open"
        self._add(cid, text, 1, sender="user")

    def bot_messages(self, cid: int, private: bool = False) -> list[str]:
        return [m["content"] for m in self.convs[cid]["messages"]
                if m["message_type"] == 1 and m["private"] == private and m["sender_type"] == "agent_bot"]

    # ---------------------------------------------------------------- the API

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        m = ROUTE.search(request.url.path)
        if not m or int(m.group(1)) != self.account_id:
            return httpx.Response(404)
        if request.headers.get("api_access_token") != "test-token":
            return httpx.Response(401)
        cid, sub = int(m.group(2)), m.group(3)
        c = self.convs.get(cid)
        if c is None:
            return httpx.Response(404)
        body = json.loads(request.content or b"{}")
        self.api_calls.append((request.method, sub or "conversation"))
        if request.method == "GET" and sub is None:
            return httpx.Response(200, json={k: c[k] for k in ("id", "status", "labels", "custom_attributes")})
        if request.method == "GET" and sub == "messages":
            return httpx.Response(200, json={"payload": c["messages"]})
        if request.method == "POST" and sub == "messages":
            msg = self._add(cid, body["content"], 1, body.get("private", False), sender="agent_bot")
            return httpx.Response(200, json=msg)
        if sub == "labels":
            c["labels"] = list(body["labels"])
            return httpx.Response(200, json={"payload": c["labels"]})
        if sub == "custom_attributes":
            c["custom_attributes"] = dict(body["custom_attributes"])
            return httpx.Response(200, json={"custom_attributes": c["custom_attributes"]})
        if sub == "assignments":
            c["team_id"] = body.get("team_id")
            return httpx.Response(200, json={})
        if sub == "toggle_status":
            c["status"] = body["status"]
            return httpx.Response(200, json={"payload": {"current_status": c["status"]}})
        return httpx.Response(404)
