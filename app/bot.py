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

    async def deny_non_owner(message: Message) -> bool:
        if is_owner(message):
            return False
        await message.answer("Этот бот доступен только своему владельцу.")
        return True

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        if await deny_non_owner(message):
            return
        await message.answer(
            "Привет! Я система Telegram AI Agents.\n\n"
            "Обычное сообщение — ответ главного диспетчера.\n"
            "/agents — список агентов и их состояние\n"
            "/health — состояние бота и базы\n"
            "/stats — статистика запросов\n"
            "/route текст — показать решение ИИ-диспетчера\n"
            "/memory — показать краткую историю общего контекста\n"
            "/test_agents — проверить всех агентов через Gemini\n"
            "/enable_agent ID и /disable_agent ID — управление агентами\n"
            "/newagent описание — подготовить нового агента\n"
            "/approve_agent — включить последний проект агента\n"
            "/cancel_agent — отменить последний проект\n"
            "/use agent_id текст — выбрать агента вручную"
        )

    @router.message(Command("gemini_test"))
    async def gemini_test(message: Message) -> None:
        if await deny_non_owner(message):
            return
        status = await message.answer("Проверяю подключение к Gemini…")
        try:
            response = await client.aio.models.generate_content(
                model=settings.gemini_model, contents="Ответь одним словом: OK",
            )
            result = (response.text or "").strip()
            await status.edit_text(
                f"Gemini отвечает. Модель: {settings.gemini_model}\nОтвет: {result[:200]}"
                if result else f"Gemini API ответил без текста. Модель: {settings.gemini_model}"
            )
        except Exception as exc:
            logger.exception("Gemini connectivity test failed")
            detail = f"{type(exc).__name__}: {exc}"
            for secret in (settings.gemini_api_key, settings.telegram_bot_token):
                if secret:
                    detail = detail.replace(secret, "[скрыто]")
            detail = re.sub(r"(?i)(key=)[^&\\s]+", r"\\1[скрыто]", detail)
            await status.edit_text(
                f"Gemini не прошёл проверку.\nМодель: {settings.gemini_model}\nОшибка: {detail[:1000]}"
            )

    @router.message(Command("health"))
    async def health(message: Message) -> None:
        if await deny_non_owner(message):
            return
        try:
            agents = storage.list_agents(include_disabled=True)
            active = sum(1 for item in agents if item["enabled"])
            storage.stats()  # verifies that the statistics schema is readable
            await message.answer(
                "Состояние системы: OK\n"
                f"Модель: {settings.gemini_model}\n"
                f"Агенты: {active} активных из {len(agents)}\n"
                f"База SQLite: доступна ({settings.database_path})"
            )
        except Exception:
            logger.exception("Health check failed")
            await message.answer("Проверка состояния не пройдена. Подробности записаны в журнал сервера.")

    @router.message(Command("stats"))
    async def stats(message: Message) -> None:
        if await deny_non_owner(message):
            return
        data = storage.stats()
        lines = [
            "Статистика запросов:",
            f"Всего запросов: {data['total']}",
            f"Успешно: {data['successful']}",
            f"Ошибок: {data['failed']}",
            f"Среднее время Gemini: {data['avg_duration_ms']} мс",
            f"Сохранено сообщений: {data['messages']}",
            f"Тестов агентов: {data['tests']}",
            "",
            "По агентам:",
        ]
        lines.extend(
            f"• {item['agent_id']}: {item['total']} запросов, ошибок: {item['failed']}"
            for item in data["by_agent"]
        )
        await message.answer("\n".join(lines))

    @router.message(Command("route"))
    async def route(message: Message) -> None:
        if await deny_non_owner(message):
            return
        query = (message.text or "").partition(" ")[2].strip()
        if not query:
            await message.answer("Формат: /route текст запроса")
            return
        try:
            decision = await dispatcher.preview_route(query)
            primary = decision["primary"]["agent_id"]
            collaborators = decision["collaborators"]
            extra = ", ".join(item["agent_id"] for item in collaborators) or "нет"
            await message.answer(
                f"Основной агент: {primary}\\n"
                f"Агенты-помощники: {extra}\\n"
                f"Сложность: {decision['complexity']}\\n"
                f"Причина: {decision['reason']}"
            )
        except ValueError as exc:
            await message.answer(str(exc))

    @router.message(Command("memory"))
    async def memory(message: Message) -> None:
        if await deny_non_owner(message):
            return
        if not message.from_user:
            return
        history = storage.history(message.from_user.id, limit=10)
        if not history:
            await message.answer("Общая память диалога пока пуста. Напиши обычное сообщение, чтобы начать историю.")
            return
        lines = ["Последние записи общей памяти (видны всем агентам):"]
        for item in history:
            role = "Ты" if item["role"] == "user" else "AI"
            excerpt = item["content"].replace("\\n", " ")[:220]
            lines.append(f"• {role}: {excerpt}")
        await message.answer("\\n".join(lines))

    @router.message(Command("agents"))
    async def agents(message: Message) -> None:
        if await deny_non_owner(message):
            return
        all_agents = storage.list_agents(include_disabled=True)
        lines = ["Агенты системы:"]
        lines.extend(
            f"{'🟢' if a['enabled'] else '⚪'} {a['agent_id']} — {a['name']}: {a['description']}"
            for a in all_agents
        )
        pending = storage.latest_pending()
        if pending:
            lines.extend(["", "Ожидает подтверждения:", f"• {pending['name']} — {pending['description']}"])
        await message.answer("\n".join(lines))

    @router.message(Command("enable_agent"))
    async def enable_agent(message: Message) -> None:
        if await deny_non_owner(message):
            return
        agent_id = (message.text or "").partition(" ")[2].strip()
        if not agent_id:
            await message.answer("Формат: /enable_agent agent_id")
            return
        if storage.set_agent_enabled(agent_id, True):
            await message.answer(f"Агент {agent_id} включён.")
        else:
            await message.answer(f"Агент {agent_id} не найден.")

    @router.message(Command("disable_agent"))
    async def disable_agent(message: Message) -> None:
        if await deny_non_owner(message):
            return
        agent_id = (message.text or "").partition(" ")[2].strip()
        if not agent_id:
            await message.answer("Формат: /disable_agent agent_id")
            return
        try:
            if storage.set_agent_enabled(agent_id, False):
                await message.answer(f"Агент {agent_id} отключён.")
            else:
                await message.answer(f"Агент {agent_id} не найден.")
        except ValueError as exc:
            await message.answer(str(exc))

    @router.message(Command("test_agents"))
    async def test_agents(message: Message) -> None:
        if await deny_non_owner(message):
            return
        active = storage.list_agents()
        if not active:
            await message.answer("Нет активных агентов для проверки.")
            return
        status = await message.answer(f"Проверяю {len(active)} агентов через Gemini. Это создаст тестовые запросы.")
        results = []
        for agent in active:
            try:
                response = await client.aio.models.generate_content(
                    model=settings.gemini_model,
                    contents=(
                        f"Твоя роль: {agent['system_prompt']}\n"
                        "Это короткая проверка. Ответь одной фразой: роль понята и готова к работе."
                    ),
                )
                if (response.text or "").strip():
                    storage.save_event("agent_test", agent["agent_id"], True)
                    results.append(f"🟢 {agent['agent_id']} — ответ получен")
                else:
                    storage.save_event("agent_test", agent["agent_id"], False, error_type="EmptyResponse")
                    results.append(f"🟡 {agent['agent_id']} — пустой ответ")
            except Exception as exc:
                logger.exception("Agent self-test failed: %s", agent["agent_id"])
                storage.save_event("agent_test", agent["agent_id"], False, error_type=type(exc).__name__)
                results.append(f"🔴 {agent['agent_id']} — ошибка {type(exc).__name__}")
        await status.edit_text("Проверка агентов завершена:\n" + "\n".join(results))

    @router.message(Command("newagent"))
    async def new_agent(message: Message) -> None:
        if await deny_non_owner(message):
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
                f"Название: {proposal['name']}\nОписание: {proposal['description']}\n"
                f"Роль: {proposal['system_prompt'][:1200]}\n\n"
                "Проверь проект. Чтобы включить его, отправь /approve_agent. "
                "Чтобы отменить — /cancel_agent."
            )
        except Exception:
            logger.exception("Could not draft agent")
            await message.answer("Не удалось подготовить агента. Проверь доступ к Gemini API и попробуй ещё раз.")

    @router.message(Command("approve_agent"))
    async def approve_agent(message: Message) -> None:
        if await deny_non_owner(message):
            return
        proposal = storage.approve_latest()
        if not proposal:
            await message.answer("Нет проекта агента, ожидающего подтверждения.")
            return
        await message.answer(f"Агент «{proposal['name']}» включён. ID: {proposal['agent_id']}")

    @router.message(Command("cancel_agent"))
    async def cancel_agent(message: Message) -> None:
        if await deny_non_owner(message):
            return
        if storage.cancel_latest():
            await message.answer("Последний проект агента отменён.")
        else:
            await message.answer("Нет проекта, который можно отменить.")

    @router.message()
    async def handle_message(message: Message) -> None:
        if await deny_non_owner(message):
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
            answer, agent_id = await dispatcher.answer(message.from_user.id, text, explicit_agent)
            chunks = split_telegram_text(f"{answer}\n\n— Агент: {agent_id}")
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
