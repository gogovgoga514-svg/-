import asyncio
import time

from google import genai
from google.genai.errors import APIError

from app.storage import Storage


class Dispatcher:
    def __init__(self, client: genai.Client, model: str, storage: Storage):
        self.client = client
        self.model = model
        self.storage = storage

    def choose_agent(self, message: str, explicit_agent: str | None = None) -> dict:
        agents = self.storage.list_agents()
        if explicit_agent:
            for agent in agents:
                if agent["agent_id"] == explicit_agent:
                    return agent
            raise ValueError(f"Активный агент '{explicit_agent}' не найден.")

        lowered = message.lower()
        # More specific intents are checked before the general support fallback.
        keywords = (
            ("moderation", ("модерац", "проверь на спам", "спам", "оскорб", "нарушен", "правила чата")),
            ("analytics", ("аналит", "статист", "метрик", "посчитай", "рассчитай", "отчёт", "отчет", "цифры")),
            ("content", ("пост", "публикац", "контент", "сценар", "текст для", "напиши объявление", "реклам")),
            ("support", ("ошибка", "не работает", "поддерж", "проблем", "помоги с", "не запускается", "сломал")),
        )
        for agent_id, terms in keywords:
            if any(term in lowered for term in terms):
                for agent in agents:
                    if agent["agent_id"] == agent_id:
                        return agent

        for agent in agents:
            if agent["agent_id"] == "assistant":
                return agent
        if agents:
            return agents[0]
        raise ValueError("Нет активных агентов. Включи хотя бы одного агента.")

    def preview_route(self, message: str, explicit_agent: str | None = None) -> str:
        return self.choose_agent(message, explicit_agent)["agent_id"]

    async def answer(
        self, user_id: int, message: str, explicit_agent: str | None = None
    ) -> tuple[str, str]:
        agent = self.choose_agent(message, explicit_agent)
        history = self.storage.history(user_id)
        context = "\n".join(f"{item['role']}: {item['content']}" for item in history)
        prompt = (
            f"SYSTEM ROLE:\n{agent['system_prompt']}\n\n"
            f"RECENT CONVERSATION:\n{context or '(нет истории)'}\n\n"
            f"USER MESSAGE:\n{message[:6000]}"
        )
        retryable_statuses = {429, 500, 502, 503, 504}
        started = time.monotonic()
        try:
            for attempt in range(3):
                try:
                    response = await self.client.aio.models.generate_content(
                        model=self.model,
                        contents=prompt,
                    )
                    break
                except APIError as exc:
                    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                    if status_code not in retryable_statuses or attempt == 2:
                        raise
                    await asyncio.sleep(2 ** attempt)
            answer = (response.text or "").strip() or "Не удалось получить текстовый ответ."
            self.storage.add_message(user_id, "user", message)
            self.storage.add_message(user_id, "assistant", answer)
            self.storage.save_event("message", agent["agent_id"], True,
                                    int((time.monotonic() - started) * 1000))
            return answer, agent["agent_id"]
        except Exception as exc:
            self.storage.save_event("message", agent["agent_id"], False,
                                    int((time.monotonic() - started) * 1000),
                                    type(exc).__name__)
            raise
