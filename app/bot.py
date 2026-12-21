import logging
import re

from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from google import genai

from app.agents import AgentArchitect, BUILTIN_AGENTS
from app.config import Settings
from app.dispatcher import Dispatcher as AgentDispatcher
from app.storage import Storage

logger = logging.getLogger(__name__)

# Telegram limits a text message to 4096 characters. Keep a margin for suffixes.
TELEGRAM_CHUNK_SIZE = 3800


def split_telegram_text(text: str, limit: int = TELEGRAM_CHUNK_SIZE) -> list[str]:
    remaining = text.strip()
    chunks: list[str] = []
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit + 1)
        if cut < limit // 2:
            cut = remaining.rfind(" ", 0, limit + 1)
        if cut < limit // 2:
            cut = limit
        chunk = remaining[:cut].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks or ["Не удалось получить текстовый ответ."]


def build_bot(settings: Settings) -> tuple[Bot, Dispatcher]:
    bot = Bot(token=settings.telegram_bot_token)
    dp = Dispatcher()
    router = Router()
    client = genai.Client(api_key=settings.gemini_api_key)
    storage = Storage(settings.database_path)
    storage.seed_agents(BUILTIN_AGENTS)
    dispatcher = AgentDispatcher(client, settings.gemini_model, storage)
    architect = AgentArchitect(client, settings.gemini_model)

    def is_owner(message: Message) -> bool:
        return bool(message.from_user and message.from_user.id == settings.owner_telegram_id)

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        if not is_owner(message):
            await message.answer("Этот бот доступен только своему владельцу.")
            return
        await message.answer(
            "Привет! Я система Telegram AI Agents.\n\n"
            "Обычное сообщение — ответ главного диспетчера.\n"
            "/agents — список агентов\n"
            "/newagent описание — подготовить нового агента\n"
            "/approve_agent — включить последний проект агента\n"
            "/cancel_agent — отменить последний проект\n"
            "/use agent_id текст — выбрать агента вручную"
        )

    @router.message(Command("gemini_test"))
    async def gemini_test(message: Message) -> None:
        if not is_owner(message):
            await message.answer("Эта команда доступна только владельцу бота.")
            return
        status = await message.answer("Проверяю подключение к Gemini…")
        try:
            response = await client.aio.models.generate_content(
                model=settings.gemini_model,
                contents="Ответь одним словом: OK",
            )
            result = (response.text or "").strip()
            if result:
                await status.edit_text(
                    f"Gemini отвечает. Модель: {settings.gemini_model}\nОтвет: {result[:200]}"
                )
            else:
                await status.edit_text(
                    f"Gemini API ответил без текста. Модель: {settings.gemini_model}"
                )
        except Exception as exc:
            logger.exception("Gemini connectivity test failed")
            detail = f"{type(exc).__name__}: {exc}"
            # Never echo configured credentials back to Telegram.
            for secret in (settings.gemini_api_key, settings.telegram_bot_token):
                if secret:
                    detail = detail.replace(secret, "[скрыто]")
            detail = re.sub(r"(?i)(key=)[^&\\s]+", r"\\1[скрыто]", detail)
            await status.edit_text(
                f"Gemini не прошёл проверку.\nМодель: {settings.gemini_model}\n"
                f"Ошибка: {detail[:1200]}"
            )

    @router.message(Command("agents"))
    async def agents(message: Message) -> None:
        if not is_owner(message):
            await message.answer("Этот бот доступен только своему владельцу.")
            return
        active = storage.list_agents()
        lines = ["Активные агенты:"]
        lines.extend(f"• {a['agent_id']} — {a['name']}: {a['description']}" for a in active)
        pending = storage.latest_pending()
        if pending:
            lines.append("\nОжидает подтверждения владельца:")
            lines.append(f"• {pending['name']} — {pending['description']}")
        await message.answer("\n".join(lines))

    @router.message(Command("newagent"))
    async def new_agent(message: Message) -> None:
        if not is_owner(message):
            await message.answer("Создавать проекты агентов может только владелец бота.")
            return
        request = (message.text or "").partition(" ")[2].strip()
        if len(request) < 8:
            await message.answer("Напиши задачу агента после команды. Пример: /newagent агент для ответов на вопросы о доставке")
            return
        await message.answer("Готовлю проект агента. Он не будет включён без твоего подтверждения.")
        try:
            proposal = await architect.draft(request)
            storage.save_pending(proposal)
            await message.answer(
                "Проект готов:\n"
                f"Название: {proposal['name']}\n"
                f"Описание: {proposal['description']}\n"
                f"Роль: {proposal['system_prompt'][:1200]}\n\n"
                "Проверь проект. Чтобы включить его, отправь /approve_agent. "
                "Чтобы отменить — /cancel_agent."
            )
        except Exception:
            logger.exception("Could not draft agent")
            await message.answer("Не удалось подготовить агента. Проверь доступ к Gemini API и попробуй ещё раз.")

    @router.message(Command("approve_agent"))
    async def approve_agent(message: Message) -> None:
        if not is_owner(message):
            await message.answer("Подтверждать новых агентов может только владелец бота.")
            return
        proposal = storage.approve_latest()
        if not proposal:
            await message.answer("Нет проекта агента, ожидающего подтверждения.")
            return
        await message.answer(f"Агент «{proposal['name']}» включён. ID: {proposal['agent_id']}")

    @router.message(Command("cancel_agent"))
    async def cancel_agent(message: Message) -> None:
        if not is_owner(message):
            await message.answer("Отменять проекты агентов может только владелец бота.")
            return
        if storage.cancel_latest():
            await message.answer("Последний проект агента отменён.")
        else:
            await message.answer("Нет проекта, который можно отменить.")

    @router.message()
    async def handle_message(message: Message) -> None:
        if not is_owner(message):
            await message.answer("Этот бот доступен только своему владельцу.")
            return
        if not message.from_user or not message.text:
            await message.answer("Пока я обрабатываю только текстовые сообщения.")
            return
        text = message.text.strip()
        explicit_agent = None
        if text.startswith("/use "):
            parts = text.split(maxsplit=2)
            if len(parts) < 3:
                await message.answer("Формат: /use agent_id текст")
                return
            explicit_agent, text = parts[1], parts[2]
        status = await message.answer("Думаю…")
        try:
            answer, agent_id = await dispatcher.answer(
                message.from_user.id, text, explicit_agent
            )
            full_answer = f"{answer}\n\n— Агент: {agent_id}"
            chunks = split_telegram_text(full_answer)
            await status.edit_text(chunks[0])
            for chunk in chunks[1:]:
                await message.answer(chunk)
        except ValueError as exc:
            await status.edit_text(str(exc))
        except Exception:
            logger.exception("Message processing failed")
            await status.edit_text("Произошла ошибка при обращении к AI. Попробуй позже.")

    dp.include_router(router)
    return bot, dp


async def run_bot(bot: Bot, dispatcher: Dispatcher) -> None:
    try:
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()
