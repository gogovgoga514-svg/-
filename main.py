import asyncio
import logging

from app.bot import build_bot, run_bot
from app.config import get_settings


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    bot, dispatcher = build_bot(settings)
    await run_bot(bot, dispatcher)


if __name__ == "__main__":
    asyncio.run(main())
