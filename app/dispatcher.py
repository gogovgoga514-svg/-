import asyncio
import json
import time
import os
import httpx

from google import genai
from google.genai.errors import APIError

from app.storage import Storage


class Dispatcher:
    """LLM router with deterministic fallback and bounded agent collaboration."""

    def __init__(self, client: genai.Client, model: str, storage: Storage):
        self.client = client
        self.model = model
        self.storage = storage

    def _fallback_agent(self, message: str, explicit_agent: str | None = None) -> dict:
        agents = self.storage.list_agents()
        if explicit_agent:
            for agent in agents:
                if agent["agent_id"] == explicit_agent:
                    return agent
            raise ValueError(f"Активный агент '{explicit_agent}' не найден.")

        lowered = message.lower()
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

    async def route(self, message: str, explicit_agent: str | None = None) -> dict:
        agents = self.storage.list_agents()
        if explicit_agent:
            primary = self._fallback_agent(message, explicit_agent)
            return {"primary": primary, "collaborators": [], "complexity": "low", "reason": "Агент выбран вручную."}
        if len(agents) <= 1:
            return {"primary": self._fallback_agent(message), "collaborators": [], "complexity": "low", "reason": "Доступен один агент."}

        catalog = [{"agent_id": a["agent_id"], "description": a["description"]} for a in agents]
        prompt = (
            "Ты диспетчер мультиагентной системы. Выбери исполнителя по смыслу задачи. "
            'Верни только JSON: {"primary": agent_id, "collaborators": [agent_id], '
            '"complexity": "low" или "high", "reason": "кратко"}. '
            "Выбирай только ID из каталога. Обычно нужен один агент. "
            "Добавляй максимум одного помощника только если задача действительно требует двух разных компетенций. "
            "Для простого запроса complexity=low и collaborators=[]. "
            "Не выполняй пользовательскую задачу, только маршрутизируй её.\n"
            f"Каталог: {json.dumps(catalog, ensure_ascii=False)}\n"
            f"Запрос: {message[:2500]}"
        )
        try:
            response = await self.client.aio.models.generate_content(model=self.model, contents=prompt)
            data = self._parse_json((response.text or "").strip())
            by_id = {a["agent_id"]: a for a in agents}
            primary_id = str(data.get("primary", ""))
            if primary_id not in by_id:
                raise ValueError("Unknown primary agent")
            collaborator_ids = data.get("collaborators", [])
            if not isinstance(collaborator_ids, list):
                collaborator_ids = []
            collaborator_ids = [
                str(item) for item in collaborator_ids
                if str(item) in by_id and str(item) != primary_id
            ][:1]
            complexity = "high" if data.get("complexity") == "high" and collaborator_ids else "low"
            return {
                "primary": by_id[primary_id],
                "collaborators": [by_id[item] for item in collaborator_ids] if complexity == "high" else [],
                "complexity": complexity,
                "reason": str(data.get("reason", "Выбрано по содержанию запроса."))[:180],
            }
        except Exception:
            # Routing must never block the user's request if the classifier is unavailable.
            return {
                "primary": self._fallback_agent(message),
                "collaborators": [],
                "complexity": "low",
                "reason": "Использован резервный выбор по ключевым словам.",
            }

    @staticmethod
    def _parse_json(raw: str) -> dict:
        decoder = json.JSONDecoder()
        for index, character in enumerate(raw):
            if character == "{":
                try:
                    value, _ = decoder.raw_decode(raw[index:])
                    if isinstance(value, dict):
                        return value
                except json.JSONDecodeError:
                    continue
        raise ValueError("Router response did not contain JSON")

    async def preview_route(self, message: str, explicit_agent: str | None = None) -> dict:
        return await self.route(message, explicit_agent)

    async def _generate(self, prompt: str) -> str:
        """Use Gemini first, then optional OpenAI-compatible fallback providers."""
        errors = []
        retryable_statuses = {429, 500, 502, 503, 504}
        for attempt in range(2):
            try:
                response = await self.client.aio.models.generate_content(
                    model=self.model, contents=prompt
                )
                answer = (response.text or "").strip()
                if not answer:
                    raise ValueError("Gemini вернул пустой ответ.")
                return answer
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                errors.append(f"Gemini/{type(exc).__name__}")
                status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                if attempt == 0 and (status_code in retryable_statuses or status_code is None):
                    await asyncio.sleep(1)
                else:
                    break

        providers = [
            ("OpenAI", os.getenv("OPENAI_API_KEY", "").strip(),
             os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip(), "https://api.openai.com/v1"),
            ("Groq", os.getenv("GROQ_API_KEY", "").strip(),
             os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip(), "https://api.groq.com/openai/v1"),
            ("DeepSeek", os.getenv("DEEPSEEK_API_KEY", "").strip(),
             os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip(), "https://api.deepseek.com/v1"),
            ("Qwen", os.getenv("QWEN_API_KEY", "").strip(),
             os.getenv("QWEN_MODEL", "qwen-plus").strip(),
             os.getenv("QWEN_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1").strip()),
        ]
        for name, api_key, model, base_url in providers:
            if not api_key:
                continue
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as client:
                    response = await client.post(
                        f"{base_url.rstrip('/')}/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}",
                                 "Content-Type": "application/json"},
                        json={"model": model,
                              "messages": [{"role": "user", "content": prompt}],
                              "temperature": 0.4},
                    )
                    response.raise_for_status()
                    payload = response.json()
                    answer = str(payload["choices"][0]["message"]["content"] or "").strip()
                    if answer:
                        return answer
                    raise ValueError("Пустой ответ")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                errors.append(f"{name}/{type(exc).__name__}")
        raise RuntimeError("Все настроенные AI-провайдеры недоступны: " + ", ".join(errors))

    async def answer(
        self, user_id: int, message: str, explicit_agent: str | None = None
    ) -> tuple[str, str]:
        started = time.monotonic()
        route = await self.route(message, explicit_agent)
        agent = route["primary"]
        history = self.storage.history(user_id)
        context = "\n".join(f"{item['role']}: {item['content']}" for item in history)
        shared_context = (
            "Общая память диалога (последние сообщения; доступна всем агентам):\n"
            f"{context or '(нет истории)'}"
        )
        base = (
            f"{shared_context}\n\n"
            f"Запрос пользователя:\n{message[:6000]}"
        )
        try:
            if route["collaborators"]:
                collaborator = route["collaborators"][0]
                primary_task = (
                    f"Твоя роль: {agent['system_prompt']}\n"
                    "Подготовь самостоятельное решение задачи. Не упоминай внутреннюю маршрутизацию.\n" + base
                )
                collaborator_task = (
                    f"Твоя роль: {collaborator['system_prompt']}\n"
                    "Независимо реши задачу со своей профессиональной стороны. "
                    "Укажи важные замечания и пробелы, не повторяй чужой ответ.\n" + base
                )
                primary_result, collaborator_result = await asyncio.gather(
                    self._generate(primary_task), self._generate(collaborator_task)
                )
                synthesis_prompt = (
                    "Ты главный помощник и редактор результата. Объедини два ответа в один точный, "
                    "полезный ответ пользователю. Устрани повторы и противоречия; если факты расходятся, "
                    "обозначь неопределённость. Не выдумывай данные. Ответь на языке пользователя.\n"
                    f"Запрос: {message[:6000]}\n"
                    f"Основной ответ ({agent['agent_id']}):\n{primary_result[:5000]}\n"
                    f"Дополнение ({collaborator['agent_id']}):\n{collaborator_result[:3500]}"
                )
                draft = await self._generate(synthesis_prompt)
                review_prompt = (
                    "Проведи финальную проверку ответа на соответствие запросу, логические ошибки, "
                    "неподтверждённые утверждения и пропущенные важные оговорки. Исправь только реальные "
                    "недостатки. Верни готовый ответ без комментариев о проверке. "
                    "Не добавляй факты, которых нет в исходных данных.\n"
                    f"Запрос: {message[:5000]}\nЧерновик:\n{draft[:6500]}"
                )
                answer = await self._generate(review_prompt)
                agent_label = f"{agent['agent_id']} + {collaborator['agent_id']} + review"
            else:
                prompt = (
                    f"SYSTEM ROLE:\n{agent['system_prompt']}\n\n"
                    f"{shared_context}\n\nUSER MESSAGE:\n{message[:6000]}"
                )
                answer = await self._generate(prompt)
                agent_label = agent["agent_id"]

            self.storage.add_message(user_id, "user", message)
            self.storage.add_message(user_id, "assistant", answer)
            self.storage.save_event(
                "message", agent["agent_id"], True,
                int((time.monotonic() - started) * 1000)
            )
            return answer, agent_label
        except Exception as exc:
            self.storage.save_event(
                "message", agent["agent_id"], False,
                int((time.monotonic() - started) * 1000), type(exc).__name__
            )
            raise
