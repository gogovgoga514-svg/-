import hmac
import os

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from google import genai

from app.agents import BUILTIN_AGENTS
from app.config import Settings
from app.dispatcher import Dispatcher as AgentDispatcher
from app.storage import Storage

_bearer = HTTPBearer(auto_error=False)


class AskRequest(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    agent_id: str | None = Field(default=None, max_length=64)


class AgentStateRequest(BaseModel):
    enabled: bool


def create_operator_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title="Telegram AI Agents Operator API",
        version="1.0.0",
        description="Защищённый API управления личной системой Telegram AI Agents.",
    )
    storage = Storage(settings.database_path)
    storage.seed_agents(BUILTIN_AGENTS)
    dispatcher = AgentDispatcher(
        genai.Client(api_key=settings.gemini_api_key),
        settings.gemini_model,
        storage,
    )
    api_key = os.getenv("OPERATOR_API_KEY", "").strip()

    async def authorize(
        credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    ) -> None:
        if not api_key:
            raise HTTPException(status_code=503, detail="Operator API is not configured")
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Bearer token required")
        if not hmac.compare_digest(credentials.credentials, api_key):
            raise HTTPException(status_code=401, detail="Invalid token")

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.get("/operator/health", dependencies=[Depends(authorize)])
    async def operator_health():
        agents = storage.list_agents(include_disabled=True)
        return {
            "status": "ok",
            "model": settings.gemini_model,
            "agents_total": len(agents),
            "agents_active": sum(1 for item in agents if item["enabled"]),
            "database": "ok",
        }

    @app.get("/operator/agents", dependencies=[Depends(authorize)])
    async def operator_agents():
        return {"agents": storage.list_agents(include_disabled=True)}

    @app.get("/operator/stats", dependencies=[Depends(authorize)])
    async def operator_stats():
        return storage.stats()

    @app.post("/operator/ask", dependencies=[Depends(authorize)])
    async def operator_ask(payload: AskRequest):
        try:
            answer, agent = await dispatcher.answer(
                settings.owner_telegram_id, payload.text.strip(), payload.agent_id
            )
            return {"ok": True, "agent": agent, "answer": answer}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail="AI request failed") from exc

    @app.post("/operator/agents/{agent_id}/enabled", dependencies=[Depends(authorize)])
    async def set_agent_enabled(agent_id: str, payload: AgentStateRequest):
        try:
            changed = storage.set_agent_enabled(agent_id, payload.enabled)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not changed:
            raise HTTPException(status_code=404, detail="Agent not found")
        return {"ok": True, "agent_id": agent_id, "enabled": payload.enabled}

    return app
