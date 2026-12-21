import hmac
import os

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from google import genai

from app.agents import AgentArchitect, BUILTIN_AGENTS
from app.config import Settings
from app.dispatcher import Dispatcher as AgentDispatcher
from app.storage import Storage

_bearer = HTTPBearer(auto_error=False)


class AskRequest(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    agent_id: str | None = Field(default=None, max_length=64)


class AgentStateRequest(BaseModel):
    enabled: bool


class AgentDraftRequest(BaseModel):
    request: str = Field(min_length=8, max_length=1500)


class AgentApprovalRequest(BaseModel):
    pending_id: str = Field(min_length=1, max_length=32)
    confirm: bool = False


def create_operator_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title="Telegram AI Agents Operator API",
        version="1.1.0",
        description="Защищённый API управления личной системой Telegram AI Agents.",
    )
    storage = Storage(settings.database_path)
    storage.seed_agents(BUILTIN_AGENTS)
    client = genai.Client(api_key=settings.gemini_api_key)
    dispatcher = AgentDispatcher(client, settings.gemini_model, storage)
    architect = AgentArchitect(client, settings.gemini_model)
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

    @app.get("/operator/agents/pending", dependencies=[Depends(authorize)])
    async def pending_agent():
        proposal = storage.latest_pending()
        if proposal is None:
            return {"pending": None}
        return {"pending": proposal}

    @app.post("/operator/agents/draft", dependencies=[Depends(authorize)])
    async def draft_agent(payload: AgentDraftRequest):
        try:
            proposal = await architect.draft(payload.request.strip())
            pending_id = storage.save_pending(proposal)
            return {
                "ok": True,
                "pending_id": str(pending_id),
                "proposal": proposal,
                "requires_approval": True,
            }
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Agent proposal generation failed") from exc

    @app.post("/operator/agents/approve", dependencies=[Depends(authorize)])
    async def approve_agent(payload: AgentApprovalRequest):
        if not payload.confirm:
            raise HTTPException(
                status_code=409,
                detail="Explicit confirmation is required to activate an agent",
            )
        pending = storage.latest_pending()
        if pending is None:
            raise HTTPException(status_code=404, detail="No pending agent proposal")
        if pending.get("_pending_id") != payload.pending_id:
            raise HTTPException(status_code=409, detail="Pending proposal changed; review the latest proposal")
        proposal = storage.approve_latest()
        if proposal is None:
            raise HTTPException(status_code=404, detail="No pending agent proposal")
        return {"ok": True, "agent": proposal}

    @app.delete("/operator/agents/pending", dependencies=[Depends(authorize)])
    async def cancel_pending_agent():
        cancelled = storage.cancel_latest()
        return {"ok": True, "cancelled": cancelled}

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
