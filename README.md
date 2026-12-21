# Telegram AI Agents

A Telegram bot with a central AI dispatcher and a registry of specialist agents, powered by Google Gemini.

## Current MVP

- Telegram interface built with aiogram 3.
- Gemini-powered assistant with specialist roles: general assistant, support, content, moderation, and analytics.
- Lightweight SQLite conversation history.
- Agent Architect can draft a new agent from a user request.
- New agents stay **pending** until the Telegram owner explicitly approves them with `/approve_agent`.
- Secrets are read from environment variables and are never stored in the repository.

## Requirements

- Python 3.11+
- A Telegram bot token from BotFather.
- A Google AI Studio API key with Gemini API access.

## Run locally

1. Clone this repository.
2. Create and activate a virtual environment.
3. Install dependencies: `pip install -r requirements.txt`.
4. Copy `.env.example` to `.env`.
5. Set `TELEGRAM_BOT_TOKEN`, `GEMINI_API_KEY`, and `OWNER_TELEGRAM_ID` in `.env`.
6. Start the bot: `python main.py`.

The owner ID is a numeric Telegram user ID. Only that account can approve or cancel agent drafts.

## Telegram commands

- `/start` — introduction and commands.
- `/agents` — list active agents and pending drafts.
- `/newagent <description>` — ask Agent Architect to draft an agent.
- `/approve_agent` — approve the latest pending draft.
- `/cancel_agent` — discard the latest pending draft.

Send any ordinary message to talk to the dispatcher. You can also begin a message with `/use <agent_id> <message>` to select an agent explicitly.

## Safety and limitations

This is an initial working foundation, not a production-hardened multi-tenant platform. Keep the bot private while testing. Do not commit `.env`, tokens, API keys, personal data, or database files. Review an agent's purpose before approving it. The MVP does not let an agent execute arbitrary code, call external tools, or change its own permissions.

## Deployment (Railway)

The repository includes a Dockerfile for Railway or another Docker-capable host.

1. Create a Railway account and choose **New Project → Deploy from GitHub repo**.
2. Connect GitHub and select `gogovgoga514-svg/-`.
3. Railway detects the Dockerfile and builds the bot.
4. In the service's **Variables** tab, add:
   - `TELEGRAM_BOT_TOKEN` — a freshly rotated token from BotFather.
   - `GEMINI_API_KEY` — your Google AI Studio API key.
   - `OWNER_TELEGRAM_ID` — the owner's numeric Telegram ID.
   - `DATABASE_PATH` — `/data/agents.sqlite3`.
5. Add a Railway **Volume** mounted at `/data` so SQLite data survives redeploys.
6. Deploy and inspect the service logs. A successful process should remain running and show no configuration or API errors.

Do not put secrets in GitHub files, commit history, chat messages, or screenshots. Enter them only in Railway's Variables interface.

Railway's Free plan currently includes $5 of monthly usage and sleeps services after 5–10 minutes without outbound traffic; the bot's long-polling connection normally keeps it active, but the monthly credit can run out. The Hobby plan has a $5 monthly minimum. Check current limits before relying on continuous uptime.
