import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    gemini_api_key: str
    owner_telegram_id: int
    gemini_model: str
    database_path: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    owner_raw = os.getenv("OWNER_TELEGRAM_ID", "").strip()

    missing = [
        name for name, value in (
            ("TELEGRAM_BOT_TOKEN", token),
            ("GEMINI_API_KEY", api_key),
            ("OWNER_TELEGRAM_ID", owner_raw),
        ) if not value
    ]
    if missing:
        raise RuntimeError("Missing required environment variables: " + ", ".join(missing))

    try:
        owner_id = int(owner_raw)
    except ValueError as exc:
        raise RuntimeError("OWNER_TELEGRAM_ID must be a numeric Telegram user ID") from exc

    # Use a Gemini Developer API model intended for broad API availability.
    # GEMINI_MODEL can still override this in Railway when explicitly configured.
    model = os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite"

    return Settings(
        telegram_bot_token=token,
        gemini_api_key=api_key,
        owner_telegram_id=owner_id,
        gemini_model=model,
        database_path=os.getenv("DATABASE_PATH", "data/agents.sqlite3").strip() or "data/agents.sqlite3",
    )
