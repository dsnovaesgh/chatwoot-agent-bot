"""End to end against a real Chatwoot: patients write through the public API of an API-channel inbox,
Chatwoot (sidekiq) calls the bot's webhook, the bot answers through the Chatwoot API.

    python e2e/run_e2e.py e2e/setup.json      # needs Chatwoot on :3000 and the bot on :8000
"""

from __future__ import annotations

import json
import sys
import time

import httpx

BASE = "http://localhost:3000"


def wait(pred, what: str, timeout: float = 60) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return
        time.sleep(1)
    raise AssertionError(f"timed out waiting for: {what}")


def main(path: str) -> int:
    with open(path) as f:
        cfg = json.load(f)
    pub = f"{BASE}/public/api/v1/inboxes/{cfg['inbox_identifier']}"
    api = f"{BASE}/api/v1/accounts/{cfg['account_id']}"
    agent = {"api_access_token": cfg["user_token"]}
    http = httpx.Client(timeout=20)

    def new_patient(name: str):
        contact = http.post(f"{pub}/contacts", json={"name": name}).raise_for_status().json()
        sid = contact["source_id"]
        conv = http.post(f"{pub}/contacts/{sid}/conversations", json={}).raise_for_status().json()
        return sid, conv["id"]

    def say(sid: str, cid: int, text: str) -> None:
        http.post(f"{pub}/contacts/{sid}/conversations/{cid}/messages", json={"content": text}).raise_for_status()

    def conv(cid: int) -> dict:
        return http.get(f"{api}/conversations/{cid}", headers=agent).raise_for_status().json()

    def msgs(cid: int) -> list[dict]:
        return http.get(f"{api}/conversations/{cid}/messages", headers=agent).raise_for_status().json()["payload"]

    def bot_replies(cid: int) -> list[str]:
        return [m["content"] for m in msgs(cid)
                if m["message_type"] == 1 and not m["private"] and (m.get("sender") or {}).get("type") == "agent_bot"]

    failures = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    # 1) happy path: qualify, hand off to the front desk with a private note
    sid, cid = new_patient("Paciente Um")
    check("new conversation starts pending (bot owns it)", conv(cid)["status"] == "pending", conv(cid)["status"])
    say(sid, cid, "Oi, queria fazer um implante")
    wait(lambda: len(bot_replies(cid)) >= 1, "first bot reply")
    say(sid, cid, "Pode ser particular sim")
    wait(lambda: len(bot_replies(cid)) >= 2, "second bot reply")
    say(sid, cid, "De manhã é melhor")
    wait(lambda: conv(cid)["status"] == "open", "handoff to a human")
    c = conv(cid)
    check("qualified label", "qualificado" in c.get("labels", []), str(c.get("labels")))
    check("state stored in custom attributes",
          c.get("custom_attributes", {}).get("procedure") == "implante", str(c.get("custom_attributes")))
    check("private handoff note", any(m["private"] for m in msgs(cid)))
    check("assigned to the front-desk team", (c.get("meta", {}).get("team") or {}).get("id") == cfg["team_id"],
          str(c.get("meta", {}).get("team")))

    # 2) a person takes over mid-conversation: the bot must go silent
    sid, cid = new_patient("Paciente Dois")
    say(sid, cid, "Quero fazer clareamento")
    wait(lambda: len(bot_replies(cid)) >= 1, "bot reply before takeover")
    http.post(f"{api}/conversations/{cid}/toggle_status", headers=agent, json={"status": "open"}).raise_for_status()
    http.post(f"{api}/conversations/{cid}/messages", headers=agent,
              json={"content": "Oi! Aqui é a Bia, sigo com você.", "message_type": "outgoing"}).raise_for_status()
    before = len(bot_replies(cid))
    say(sid, cid, "Pode ser particular, à tarde")
    time.sleep(12)  # longer than the debounce plus a turn
    check("bot silent after a human took over", len(bot_replies(cid)) == before, f"{len(bot_replies(cid))} vs {before}")

    # 3) urgency goes straight to a person
    sid, cid = new_patient("Paciente Tres")
    say(sid, cid, "Estou com muita dor, o dente quebrou")
    wait(lambda: conv(cid)["status"] == "open", "urgent handoff")
    check("urgent label", "urgente" in conv(cid).get("labels", []))

    print(f"\n{len(failures)} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
