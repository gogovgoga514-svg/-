import asyncio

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
        keywords = {
            "support": ("ошибка", "не работает", "поддерж", "проблем", "помоги с"),
            "content": ("пост", "публикац", "контент", "сценар", "текст для"),
            "moderation": ("модерац", "спам", "оскорб", "нарушен"),
            "analytics": ("аналит", "статист", "метрик", "посчитай", "отчёт"),
        }
        for agent_id, terms in keywords.items():
            if any(term in lowered for term in terms):
                for agent in agents:
                    if agent["agent_id"] == agent_id:
                        return agent
        for agent in agents:
            if agent["agent_id"] == "assistant":
                return agent
        return agents[0]

    async def answer(self, user_id: int, message: str, explicit_agent: str | None = None) -> tuple[str, str]:
        agent = self.choose_agent(message, explicit_agent)
        history = self.storage.history(user_id)
        context = "\n".join(
            f"{item['role']}: {item['content']}" for item in history
        )
        prompt = (
            f"SYSTEM ROLE:\n{agent['system_prompt']}\n\n"
            f"RECENT CONVERSATION:\n{context or '(нет истории)'}\n\n"
            f"USER MESSAGE:\n{message[:6000]}"
        )
        # Gemini can temporarily return 429/5xx during demand spikes.
        # Retry transient API failures with bounded exponential backoff.
        retryable_statuses = {429, 500, 502, 503, 504}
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
        return answer, agent["agent_id"]
