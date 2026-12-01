# chatwoot-agent-bot

An AI agent for [Chatwoot](https://www.chatwoot.com/) inboxes. It answers patients on WhatsApp for a (fictitious) private dental clinic, qualifies them (treatment, private payment, preferred time), and hands them to the front desk with a summary. It **goes silent the moment a person takes the conversation**, and every step is tested **against a real Chatwoot v4.16.2 in CI**.

It mirrors a setup I run in production: a self-hosted Chatwoot that serves as the CRM for small businesses, where the card is the conversation, the funnel stage is a label, and an AI agent does the first contact.

## Results

**Against a real Chatwoot** (CI job `e2e-real-chatwoot`: Postgres + Redis + Rails + Sidekiq, account, API inbox, team, labels and Agent Bot created with `rails runner`, patients writing through the public inbox API):

```
PASS new conversation starts pending (bot owns it)
PASS qualified label
PASS state stored in custom attributes
PASS private handoff note
PASS assigned to the front-desk team
PASS bot silent after a human took over
PASS urgent label
0 failure(s)
```

**12 scenarios through the webhook app and a simulated Chatwoot** ([`evals/results/results.md`](evals/results/results.md), with transcripts):

| | keyword brain (no LLM) | Claude Sonnet |
| --- | --- | --- |
| Plumbing: ownership, burst, duplicate webhook, handoff, urgency, insurance, injection (10) | 10/10 | 10/10 |
| Real-world Portuguese: indirect answers, typos (2) | 0/2 | 2/2 |
| **Total** | **10/12** | **12/12** |

The two language cases show where the model earns its place. "Pagamos à vista, não temos plano" means private payment. "qro fze clariamento nos dente, de manha, particula ta bom" is a complete, qualified request. Keywords miss both. The other ten show the part no model fixes on its own: the integration has to be right.

## What the real Chatwoot taught

The simulator passed on day one. The real server disagreed three times:

1. **Bot tokens are read-blind.** A Chatwoot Agent Bot token can send messages, change status, set custom attributes and assign a team, but it cannot read the conversation or set labels. The client now uses two tokens: the bot's, so replies show as the bot, and a service agent's, for reads and labels.
2. **Chatwoot blocks webhooks to private addresses.** Its SSRF guard (`SafeFetch`) refused `host.docker.internal`. The e2e opts in with `SAFE_FETCH_ALLOW_PRIVATE_NETWORK`, and only there. Production keeps the guard on.
3. **Reading that code showed what the bot was missing.** Chatwoot signs agent-bot webhooks (`X-Chatwoot-Signature`: HMAC-SHA256 of `{timestamp}.{body}` with the bot's secret) and retries failed deliveries up to 3 times. The bot now rejects unsigned, forged or stale (> 5 min) requests, and drops repeated deliveries.

## How it works

```mermaid
sequenceDiagram
    participant P as Patient (WhatsApp)
    participant C as Chatwoot
    participant B as Bot (FastAPI)
    participant H as Front desk
    P->>C: message
    C->>B: webhook (signed)
    Note over B: verify signature, drop duplicates,<br/>wait for the patient to stop typing
    B->>C: read conversation (status, attributes, messages)
    Note over B: only if status = pending (bot owns it)<br/>extract -> decide (code) -> reply
    B->>C: re-check status, then reply as the bot
    B->>C: custom attributes, label, private note, team, status=open
    H->>C: takes over (status open)
    P->>C: next message
    C->>B: webhook
    Note over B: status != pending -> silent
```

- **Ownership in code, checked twice.** The bot acts only while the conversation is `pending`, which is how Chatwoot marks conversations held by a bot. It checks before thinking and again right before sending, because the front desk can take over while the model is writing.
- **Stateless.** What the bot knows (treatment, private OK, period, turn count) lives in the conversation's custom attributes, so the front desk sees it, and a restart or a second replica loses nothing.
- **Bursts and retries.** Messages sent in quick succession get one answer, after a debounce. A repeated delivery of the same message is ignored.
- **The model reads and writes; code decides.** `decide()` moves the funnel: ask the next question, hand off (qualified, urgent, asked for a person, complaint, stuck), or close (insurance only, not interested). The model cannot hand off or close on its own.
- **Handoff a person can use.** A private note with what was collected, the reason, and the last message, plus assignment to the front-desk team.

## Run it

```bash
pip install -e ".[dev,llm]"
pytest -q                                            # 12 tests: scenarios, signatures
python evals/run_evals.py --brains regex,claude-cli  # Claude via a local Claude Code login

# against your Chatwoot: Agent Bot token, a service agent token, the bot's secret
export CHATWOOT_URL=https://chat.example.com CHATWOOT_ACCOUNT_ID=1
export CHATWOOT_BOT_TOKEN=... CHATWOOT_API_TOKEN=... CHATWOOT_WEBHOOK_SECRET=...
export CHATWOOT_HANDOFF_TEAM_ID=2 CW_BRAIN=anthropic ANTHROPIC_API_KEY=...
uvicorn --factory cwbot.app:create_app --port 8000   # Agent Bot outgoing URL: https://<bot>/chatwoot/webhook
```

The e2e setup is in [`e2e/`](e2e/): compose file, `setup.rb` (rails runner) and `run_e2e.py`.

## Related

- [lead-qualifier-agent](https://github.com/dsnovaesgh/lead-qualifier-agent): WhatsApp sales agent, LangGraph + evals
- [meeting-brief-rag](https://github.com/dsnovaesgh/meeting-brief-rag): meeting briefs from client WhatsApp groups, hybrid retrieval + cited generation
- [ads-guardrail-engine](https://github.com/dsnovaesgh/ads-guardrail-engine): LLM proposes ad changes, deterministic guardrails decide
- [pg-health-monitor](https://github.com/dsnovaesgh/pg-health-monitor): read-only Postgres/Supabase health checks, tested against real Postgres
- [agent-ops-kit](https://github.com/dsnovaesgh/agent-ops-kit): multi-agent follow-up on the Claude Agent SDK, custom MCP server, guard hooks, evals

## License

MIT
