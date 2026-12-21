# Telegram AI Agents

Private Telegram bot with a Gemini-powered dispatcher and specialist agents.

## Current features

- Owner-only Telegram access.
- Gemini-powered assistant and specialist agents: support, content, moderation, analytics.
- Gemini-based intent routing with deterministic keyword fallback and manual routing with `/use agent_id text`.
- Bounded multi-agent collaboration for complex tasks (one primary agent + at most one specialist).
- Shared per-owner conversation history supplied to every agent; inspect recent context with `/memory`.
- Automatic synthesis and a final review pass for collaborative answers.
- Agent enable/disable controls.
- Agent Architect creates proposals; activation requires explicit owner approval.
- SQLite conversation history, request statistics, and anonymized error-type telemetry.
- Health, routing, and agent self-test commands.
- Secrets are read only from environment variables.

## Telegram commands

- `/start` — command overview.
- `/agents` — list agents and their enabled state.
- `/health` — check database access and configured model.
- `/stats` — request totals, failures, average response duration, and agent usage.
- `/route text` — preview the LLM routing decision, collaborators, and reason.
- `/memory` — inspect the latest shared conversation context.
- `/test_agents` — send one short Gemini test prompt per active agent.
- `/gemini_test` — test Gemini connectivity.
- `/enable_agent ID` and `/disable_agent ID` — manage specialist agents; the main assistant cannot be disabled.
- `/newagent description` — draft a new agent.
- `/approve_agent` — approve the latest proposal.
- `/cancel_agent` — discard the latest proposal.
- `/use agent_id text` — explicitly choose an agent.

Ordinary text messages are routed automatically.

## Environment variables

- `TELEGRAM_BOT_TOKEN`
- `GEMINI_API_KEY`
- `OWNER_TELEGRAM_ID`
- `GEMINI_MODEL` (optional; current configured model is set in Railway)
- `DATABASE_PATH` (recommended: `/data/agents.sqlite3`)

## Railway persistence

Attach a Railway Volume mounted at `/data` and set `DATABASE_PATH=/data/agents.sqlite3`. Without a mounted volume, SQLite data on the container filesystem may be lost on redeploy/restart. The current Railway service must be checked for a mounted volume before treating persistence as guaranteed.

## Safety

- Only the configured owner can use bot commands.
- Never commit tokens, API keys, database files, or personal data.
- Agent proposals require owner approval.
- Agents do not execute arbitrary code or perform external actions.
- `/test_agents` makes real Gemini API calls and may consume API quota.
