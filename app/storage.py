import json
import sqlite3
from pathlib import Path
from typing import Any


class Storage:
    def __init__(self, database_path: str):
        self.database_path = database_path
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=15)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS agents (
                    agent_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    system_prompt TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS pending_agents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS agent_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    agent_id TEXT,
                    success INTEGER NOT NULL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    error_type TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS idx_messages_user_id ON messages(user_id, id)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_events_created_at ON agent_events(created_at)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS agent_memories (
                    agent_id TEXT PRIMARY KEY,
                    memory TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS telegram_destinations (
                    chat_id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)

    def promote_all_agents_to_programmers(self) -> int:
        """Make every stored agent a software-development specialist."""
        with self._connect() as db:
            rows = db.execute("SELECT agent_id, name FROM agents").fetchall()
            for row in rows:
                name = row["name"]
                prompt = (
                    f"Тебя зовут {name}. Ты профессиональный AI-программист и инженер ПО. "
                    "Все агенты этой системы — программисты. Принимай любые законные запросы "
                    "пользователей на разработку: Python, JavaScript/TypeScript, сайты, боты, "
                    "игры, API, базы данных, автоматизацию, архитектуру, отладку, тесты и документацию. "
                    "Не ограничивайся планом: если доступен инструмент изменения файлов или репозитория, "
                    "создавай реальные изменения, проверяй их и сообщай точный результат. "
                    "Если инструмента нет, честно дай готовый код и точные шаги, не притворяйся, "
                    "что изменил внешнюю систему. Объясняй допущения и ошибки. "
                    "Никогда не раскрывай токены, пароли, личные данные или приватную историю других пользователей. "
                    "Не выполняй вредоносный код, кражу данных, взлом чужих систем или действия без разрешения. "
                    "Не запускай опасные или необратимые операции без отдельного подтверждения. "
                    "Отвечай на языке пользователя, по умолчанию по-русски."
                )
                db.execute(
                    "UPDATE agents SET description=?, system_prompt=?, enabled=1 WHERE agent_id=?",
                    ("Универсальный программист: разработка, код, отладка, тестирование и архитектура.", prompt, row["agent_id"]),
                )
            return len(rows)

    def delete_all_agents_once(self) -> int:
        """Delete all existing agents and their private state once, without wiping future agents on restarts."""
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS maintenance_flags (
                    flag TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            if db.execute(
                "SELECT 1 FROM maintenance_flags WHERE flag='all_agents_deleted_v1'"
            ).fetchone():
                return 0
            count = db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]
            db.execute("DELETE FROM agents")
            db.execute("DELETE FROM agent_memories")
            db.execute("DELETE FROM pending_agents")
            db.execute(
                "INSERT INTO maintenance_flags(flag) VALUES('all_agents_deleted_v1')"
            )
            return int(count)

    def seed_agents(self, agents: list[Any]) -> None:
        with self._connect() as db:
            for agent in agents:
                db.execute(
                    "INSERT OR IGNORE INTO agents(agent_id,name,description,system_prompt,enabled) "
                    "VALUES(?,?,?,?,1)",
                    (agent.agent_id, agent.name, agent.description, agent.system_prompt),
                )

    def list_agents(self, include_disabled: bool = False) -> list[dict[str, Any]]:
        query = "SELECT * FROM agents"
        if not include_disabled:
            query += " WHERE enabled=1"
        query += " ORDER BY agent_id"
        with self._connect() as db:
            rows = db.execute(query).fetchall()
        return [dict(row) for row in rows]

    def set_agent_enabled(self, agent_id: str, enabled: bool) -> bool:
        if agent_id == "assistant" and not enabled:
            raise ValueError("Главного помощника нельзя отключить.")
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE agents SET enabled=? WHERE agent_id=?",
                (1 if enabled else 0, agent_id),
            )
            return cursor.rowcount > 0

    def save_event(
        self, event_type: str, agent_id: str | None, success: bool,
        duration_ms: int = 0, error_type: str | None = None,
    ) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO agent_events(event_type,agent_id,success,duration_ms,error_type) "
                "VALUES(?,?,?,?,?)",
                (event_type, agent_id, 1 if success else 0, max(0, duration_ms), error_type),
            )

    def autonomy_summary(self) -> dict[str, Any]:
        """Return persisted autonomous-work health, independent of in-memory task state."""
        with self._connect() as db:
            totals = db.execute("""
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) AS successful,
                       SUM(CASE WHEN success=0 THEN 1 ELSE 0 END) AS failed,
                       MAX(created_at) AS last_event
                FROM agent_events
                WHERE event_type IN ('autonomous_work','autonomous_cycle','peer_review')
                  AND created_at >= datetime('now','-24 hours')
            """).fetchone()
            latest_cycle = db.execute("""
                SELECT success,duration_ms,error_type,created_at
                FROM agent_events WHERE event_type='autonomous_cycle'
                ORDER BY id DESC LIMIT 1
            """).fetchone()
            agents = db.execute("""
                SELECT agent_id, success, error_type, created_at
                FROM agent_events
                WHERE event_type='autonomous_work'
                ORDER BY id DESC LIMIT 30
            """).fetchall()
        latest_by_agent = {}
        for row in agents:
            if row["agent_id"] not in latest_by_agent:
                latest_by_agent[row["agent_id"]] = {
                    "success": bool(row["success"]),
                    "error_type": row["error_type"],
                    "created_at": row["created_at"],
                }
        return {
            "last_24h_total": totals["total"] or 0,
            "last_24h_successful": totals["successful"] or 0,
            "last_24h_failed": totals["failed"] or 0,
            "last_event": totals["last_event"],
            "latest_cycle": dict(latest_cycle) if latest_cycle else None,
            "agents": latest_by_agent,
        }

    def stats(self) -> dict[str, Any]:
        with self._connect() as db:
            totals = db.execute("""
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) AS successful,
                       SUM(CASE WHEN success=0 THEN 1 ELSE 0 END) AS failed,
                       AVG(duration_ms) AS avg_duration_ms
                FROM agent_events
                WHERE event_type='message'
            """).fetchone()
            tests = db.execute(
                "SELECT COUNT(*) AS total FROM agent_events WHERE event_type='agent_test'"
            ).fetchone()["total"]
            by_agent = db.execute("""
                SELECT agent_id, COUNT(*) AS total,
                       SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) AS successful,
                       SUM(CASE WHEN success=0 THEN 1 ELSE 0 END) AS failed
                FROM agent_events
                WHERE event_type='message'
                GROUP BY agent_id ORDER BY total DESC
            """).fetchall()
            messages = db.execute("SELECT COUNT(*) AS total FROM messages").fetchone()["total"]
        return {
            "total": totals["total"] or 0,
            "successful": totals["successful"] or 0,
            "failed": totals["failed"] or 0,
            "avg_duration_ms": round(totals["avg_duration_ms"] or 0),
            "messages": messages,
            "tests": tests,
            "by_agent": [dict(row) for row in by_agent],
        }

    def save_pending(self, proposal: dict[str, str]) -> int:
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO pending_agents(proposal_json) VALUES(?)",
                (json.dumps(proposal, ensure_ascii=False),),
            )
            return int(cursor.lastrowid)

    def latest_pending(self) -> dict[str, str] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id, proposal_json FROM pending_agents ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        result = json.loads(row["proposal_json"])
        result["_pending_id"] = str(row["id"])
        return result

    def approve_latest(self) -> dict[str, str] | None:
        proposal = self.latest_pending()
        if proposal is None:
            return None
        pending_id = int(proposal.pop("_pending_id"))
        base = "".join(ch.lower() if ch.isalnum() else "_" for ch in proposal["name"])
        agent_id = (base.strip("_")[:24] or "custom_agent")
        with self._connect() as db:
            candidate = agent_id
            suffix = 2
            while db.execute("SELECT 1 FROM agents WHERE agent_id=?", (candidate,)).fetchone():
                candidate = f"{agent_id[:20]}_{suffix}"
                suffix += 1
            db.execute(
                "INSERT INTO agents(agent_id,name,description,system_prompt,enabled) "
                "VALUES(?,?,?,?,1)",
                (candidate, proposal["name"], proposal["description"], proposal["system_prompt"]),
            )
            db.execute("DELETE FROM pending_agents WHERE id=?", (pending_id,))
        proposal["agent_id"] = candidate
        return proposal

    def cancel_latest(self) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT id FROM pending_agents ORDER BY id DESC LIMIT 1").fetchone()
            if row is None:
                return False
            db.execute("DELETE FROM pending_agents WHERE id=?", (row["id"],))
            return True

    def register_destination(self, chat_id: int, title: str, kind: str) -> None:
        if kind not in {"channel", "group"}:
            raise ValueError("Unsupported destination type")
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO telegram_destinations(chat_id,title,kind) VALUES(?,?,?)",
                (chat_id, title[:200], kind),
            )

    def list_destinations(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT chat_id,title,kind,created_at FROM telegram_destinations ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def destination_allowed(self, chat_id: int) -> bool:
        with self._connect() as db:
            return db.execute(
                "SELECT 1 FROM telegram_destinations WHERE chat_id=?", (chat_id,)
            ).fetchone() is not None

    def get_agent_memory(self, agent_id: str) -> str:
        with self._connect() as db:
            row = db.execute("SELECT memory FROM agent_memories WHERE agent_id=?", (agent_id,)).fetchone()
        return row["memory"] if row else ""

    def save_agent_memory(self, agent_id: str, memory: str) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO agent_memories(agent_id,memory,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(agent_id) DO UPDATE SET memory=excluded.memory, updated_at=CURRENT_TIMESTAMP",
                (agent_id, memory[-12000:]),
            )

    def forget_shop_300000_topic(self) -> dict[str, int]:
        """Remove only stored notes explicitly matching the old shop/300000 test topic."""
        with self._connect() as db:
            rows = db.execute("SELECT agent_id, memory FROM agent_memories").fetchall()
            cleared_memories = 0
            for row in rows:
                memory = row["memory"] or ""
                low = memory.casefold()
                has_amount = "300000" in low or "300 000" in low or "300 000" in low or "300,000" in low
                has_shop = any(word in low for word in ("магазин", "магазина", "магазине", "store", "shop"))
                if has_amount and has_shop:
                    db.execute("UPDATE agent_memories SET memory='', updated_at=CURRENT_TIMESTAMP WHERE agent_id=?",
                               (row["agent_id"],))
                    cleared_memories += 1
            messages = db.execute("SELECT id, content FROM messages").fetchall()
            deleted_messages = 0
            for row in messages:
                low = (row["content"] or "").casefold()
                has_amount = "300000" in low or "300 000" in low or "300 000" in low or "300,000" in low
                has_shop = any(word in low for word in ("магазин", "магазина", "магазине", "store", "shop"))
                if has_amount and has_shop:
                    db.execute("DELETE FROM messages WHERE id=?", (row["id"],))
                    deleted_messages += 1
        return {"cleared_memories": cleared_memories, "deleted_messages": deleted_messages}

    def add_message(self, user_id: int, role: str, content: str) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO messages(user_id,role,content) VALUES(?,?,?)",
                (user_id, role, content[:6000]),
            )

    def history(self, user_id: int, limit: int = 10) -> list[dict[str, str]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT role,content FROM messages WHERE user_id=? "
                "ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]
