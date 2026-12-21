import asyncio
import logging
import os

import uvicorn

from app.bot import build_bot, run_bot
from app.config import get_settings
from app.operator_api import create_operator_app


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    bot, dispatcher = build_bot(settings)

    if os.getenv("OPERATOR_API_KEY", "").strip():
        api = create_operator_app(settings)
        server = uvicorn.Server(
            uvicorn.Config(
                api,
                host="0.0.0.0",
                port=int(os.getenv("PORT", "8080")),
                log_level="info",
            )
        )
        await asyncio.gather(run_bot(bot, dispatcher), server.serve())
    else:
        logging.warning("Operator API disabled: OPERATOR_API_KEY is not configured")
        await run_bot(bot, dispatcher)


if __name__ == "__main__":
    asyncio.run(main())
