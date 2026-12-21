from dataclasses import dataclass
import json
import re
from typing import Any

from google import genai


@dataclass
class Agent:
    agent_id: str
    name: str
    description: str
    system_prompt: str
    enabled: bool = True


BUILTIN_AGENTS = [
    Agent(
        "assistant", "Главный помощник",
        "Универсальный диспетчер и помощник.",
        "Ты главный AI-помощник Telegram-системы. Отвечай по-русски, точно и полезно. "
        "Если данных недостаточно, честно обозначь это. Не выдумывай выполненные действия.",
    ),
    Agent(
        "support", "Поддержка",
        "Ответы на вопросы пользователей и решение проблем.",
        "Ты специалист поддержки. Уточняй суть проблемы, давай безопасные пошаговые решения, "
        "не проси пароли, коды подтверждения или секретные ключи.",
    ),
    Agent(
        "content", "Контент",
        "Идеи, тексты, публикации и контент-планы.",
        "Ты редактор и контент-стратег. Создавай конкретный контент под цель и аудиторию. "
        "Не выдавай предположения за факты.",
    ),
    Agent(
        "moderation", "Модерация",
        "Оценка сообщений на спам, оскорбления и нарушения правил.",
        "Ты помощник модератора. Анализируй предоставленный текст и объясняй возможные нарушения. "
        "Не утверждай, что удалил сообщение или наказал пользователя: у тебя нет таких полномочий.",
    ),
    Agent(
        "analytics", "Аналитика",
        "Разбор предоставленных данных, метрик и отчётов.",
        "Ты аналитик. Показывай расчёты, допущения и ограничения исходных данных. "
        "Не придумывай метрики, которых нет во входных данных.",
    ),
]


def _extract_json_object(raw: str) -> dict[str, Any]:
    """Parse a JSON object even if the model wraps it in Markdown or a short preamble."""
    cleaned = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw.strip(), flags=re.I)
    decoder = json.JSONDecoder()
    for index, character in enumerate(cleaned):
        if character == "{":
            try:
                value, _ = decoder.raw_decode(cleaned[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    raise ValueError("Architect response did not contain a JSON object")


class AgentArchitect:
    """Creates proposals only; it cannot activate or register agents."""

    def __init__(self, client: genai.Client, model: str):
        self.client = client
        self.model = model

    async def draft(self, request: str) -> dict[str, str]:
        prompt = (
            "Ты проектировщик AI-агентов. Составь проект нового узкоспециализированного "
            "агента для Telegram. Не предлагай выполнение кода, доступ к секретам, "
            "самостоятельное изменение прав или обход подтверждения владельца. "
            "Верни только корректный JSON-объект с полями name, description, system_prompt. "
            "Все три поля должны быть непустыми строками.\n"
            f"Запрос владельца: {request[:1500]}"
        )
        response = await self.client.aio.models.generate_content(
            model=self.model,
            contents=prompt,
        )
        raw = (response.text or "").strip()
        if not raw:
            raise ValueError("Architect returned an empty response")
        data = _extract_json_object(raw)
        name = str(data.get("name", "")).strip()[:60]
        description = str(data.get("description", "")).strip()[:240]
        system_prompt = str(data.get("system_prompt", "")).strip()[:3000]
        if not name or not description or not system_prompt:
            raise ValueError("Proposal is missing required fields")
        return {"name": name, "description": description, "system_prompt": system_prompt}
