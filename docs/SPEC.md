# SPEC: WhatsApp AI Agent

## Goal
Recruiters, clients and engineers write to my WhatsApp and an AI version of me presents my work:
backend software engineer first, AI engineer second.

1. Answers from my resume and project notes only, in the visitor's language and dialect.
2. Speaks as me, and says in the first message that it is an AI.
3. Tells me when somebody has an offer or wants to talk to me. It never accepts anything itself.
4. Runs on a personal number: answers every private chat as me (or only keyword chats, if set), steps out when I write, and is careful not to get banned.

## Components
WAHA (WhatsApp connection) → FastAPI webhook + chat gate → Redis queue → ARQ worker with the agent
→ PostgreSQL + pgvector. WhatsApp is the only interface.

## Agent tools
- `search_kb(query)`: the most relevant passages from `data/knowledge.md`
- `notify_owner(summary)`: a WhatsApp note to `OWNER_PHONE`

## Rules
- The webhook answers fast; slow work runs in the worker.
- Each message is processed at most once.
- No network in tests. `make test` and `make lint` pass before every commit.
