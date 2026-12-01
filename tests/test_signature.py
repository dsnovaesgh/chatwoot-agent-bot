import hashlib
import hmac
import time

import httpx

from cwbot.app import Settings, create_app, valid_signature
from cwbot.brain import RegexBrain


def sign(secret, body, ts):
    return "sha256=" + hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def test_valid_signature():
    body, ts = b'{"event":"message_created"}', str(int(time.time()))
    assert valid_signature("s3cret", body, ts, sign("s3cret", body, ts))
    assert not valid_signature("s3cret", body, ts, sign("other", body, ts))
    assert not valid_signature("s3cret", body + b" ", ts, sign("s3cret", body, ts))  # tampered body
    old = str(int(time.time()) - 3600)
    assert not valid_signature("s3cret", body, old, sign("s3cret", body, old))  # replay
    assert not valid_signature("s3cret", body, None, None)


async def test_unsigned_webhook_is_rejected_when_secret_is_set():
    s = Settings()
    s.secret = "s3cret"
    app = create_app(s, cw=object(), brain=RegexBrain())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bot") as c:
        r = await c.post("/chatwoot/webhook", json={"event": "message_created"})
        assert r.status_code == 401
        body, ts = b'{"event": "conversation_created"}', str(int(time.time()))
        r = await c.post("/chatwoot/webhook", content=body, headers={
            "x-chatwoot-timestamp": ts, "x-chatwoot-signature": sign("s3cret", body, ts),
            "content-type": "application/json"})
        assert r.status_code == 200 and r.json()["ignored"]
