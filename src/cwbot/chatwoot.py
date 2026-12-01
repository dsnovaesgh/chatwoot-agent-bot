"""Minimal Chatwoot Application API client (the endpoints an agent bot needs), with retries."""

from __future__ import annotations

import asyncio

import httpx

INCOMING, OUTGOING = 0, 1  # message_type as the REST API returns it (webhooks send the string names)


class Chatwoot:
    """`token` is the Agent Bot token: messages, status, attributes and assignment go out as the bot.
    Chatwoot does not let bot tokens read conversations or set labels, so those use `read_token`,
    an agent (service user) token. With a single token, both are the same."""

    def __init__(self, base_url: str, token: str, account_id: int, client: httpx.AsyncClient | None = None,
                 read_token: str | None = None):
        self.base = f"{base_url.rstrip('/')}/api/v1/accounts/{account_id}"
        self.http = client or httpx.AsyncClient(timeout=15)
        self.bot = {"api_access_token": token}
        self.agent = {"api_access_token": read_token or token}

    async def _req(self, method: str, path: str, json: dict | None = None, as_agent: bool = False) -> dict:
        headers = self.agent if as_agent else self.bot
        for attempt in range(4):
            try:
                r = await self.http.request(method, f"{self.base}{path}", json=json, headers=headers)
                if r.status_code < 500 and r.status_code != 429:
                    r.raise_for_status()
                    return r.json() if r.content else {}
            except httpx.TransportError:
                if attempt == 3:
                    raise
            await asyncio.sleep(0.5 * 2**attempt)
        r.raise_for_status()
        return {}

    async def conversation(self, cid: int) -> dict:
        return await self._req("GET", f"/conversations/{cid}", as_agent=True)

    async def messages(self, cid: int) -> list[dict]:
        return (await self._req("GET", f"/conversations/{cid}/messages", as_agent=True)).get("payload", [])

    async def send(self, cid: int, content: str, private: bool = False) -> dict:
        return await self._req("POST", f"/conversations/{cid}/messages",
                               {"content": content, "message_type": "outgoing", "private": private})

    async def set_labels(self, cid: int, labels: list[str]) -> dict:
        return await self._req("POST", f"/conversations/{cid}/labels", {"labels": labels}, as_agent=True)

    async def set_attributes(self, cid: int, attrs: dict) -> dict:
        return await self._req("POST", f"/conversations/{cid}/custom_attributes", {"custom_attributes": attrs})

    async def assign_team(self, cid: int, team_id: int) -> dict:
        return await self._req("POST", f"/conversations/{cid}/assignments", {"team_id": team_id})

    async def set_status(self, cid: int, status: str) -> dict:
        return await self._req("POST", f"/conversations/{cid}/toggle_status", {"status": status})
