"""One bot turn on one conversation.

Ownership rule: the bot only acts while the conversation is `pending` (Chatwoot's status for
conversations held by an agent bot). Once a human takes it (`open`) or it is `resolved`, the bot
is silent. Checked twice: before thinking, and again right before sending, because the front desk
can take over while the model is writing.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from .brain import State, decide
from .chatwoot import INCOMING, OUTGOING, Chatwoot

log = logging.getLogger(__name__)

FUNNEL_LABELS = {"novo", "qualificado", "humano", "urgente", "perdido", "perdido_convenio"}
REASON_PT = {"qualified": "qualificado", "urgente": "URGENTE", "wants_human": "pediu atendente",
             "complaint": "reclamação", "stuck": "conversa travada com o bot"}


@dataclass
class Outcome:
    acted: bool
    why: str = ""
    action: str = ""
    sent: list[str] = field(default_factory=list)


def _mtype(m: dict) -> int | None:
    t = m.get("message_type")
    return {"incoming": INCOMING, "outgoing": OUTGOING}.get(t, t) if isinstance(t, str) else t


def pending_incoming(messages: list[dict]) -> list[dict]:
    """Patient messages after our last public reply: a burst gets one answer."""
    out: list[dict] = []
    for m in sorted(messages, key=lambda m: (m.get("created_at", 0), m.get("id", 0))):
        if m.get("private"):
            continue
        if _mtype(m) == OUTGOING:
            out = []
        elif _mtype(m) == INCOMING and (m.get("content") or "").strip():
            out.append(m)
    return out


async def handle(cw: Chatwoot, cid: int, brain, handoff_team_id: int | None = None) -> Outcome:
    conv = await cw.conversation(cid)
    if conv.get("status") != "pending":
        return Outcome(False, f"status={conv.get('status')}: a human or nobody owns it")
    batch = pending_incoming(await cw.messages(cid))
    if not batch:
        return Outcome(False, "nothing new from the patient")

    text = "\n".join(m["content"] for m in batch)
    attrs = conv.get("custom_attributes") or {}
    state = State.model_validate({k: attrs.get(k) for k in State.model_fields if attrs.get(k) is not None})
    ex = await asyncio.to_thread(brain.extract, text)  # model calls block: keep the event loop free
    state = state.merge(ex)
    state.bot_turns += 1
    d = decide(state, ex)
    reply = await asyncio.to_thread(brain.reply, d.action, text, state)

    if (await cw.conversation(cid)).get("status") != "pending":  # taken over while we were thinking
        return Outcome(False, "taken over during the turn", d.action)

    await cw.send(cid, reply)
    await cw.set_attributes(cid, {**attrs, **state.model_dump(exclude_none=True)})
    labels = sorted((set(conv.get("labels") or []) - FUNNEL_LABELS) | set(d.labels))
    await cw.set_labels(cid, labels)
    if d.action.startswith("handoff:"):
        reason = REASON_PT.get(d.action.split(":", 1)[1], d.action)
        note = (f"Bot passou para humano: {reason}.\n"
                f"Nome: {state.name or '-'} | Tratamento: {state.procedure or '-'} | "
                f"Particular: {'sim' if state.private_ok else 'não informado' if state.private_ok is None else 'não'} | "
                f"Período: {state.period or '-'}\nÚltima mensagem: {batch[-1]['content'][:300]}")
        await cw.send(cid, note, private=True)
        if handoff_team_id:
            await cw.assign_team(cid, handoff_team_id)
    if d.status:
        await cw.set_status(cid, d.status)
    return Outcome(True, "replied", d.action, [reply])
