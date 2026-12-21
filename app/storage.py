import json
import os
import sqlite3
from pathlib import Path
from typing import Any


class Storage:
    def __init__(self, database_path: str):
        self.database_path = database_path
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as db:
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

    def seed_agents(self, agents: list[Any]) -> None:
        with self._connect() as db:
            for agent in agents:
                db.execute(
                    "INSERT OR IGNORE INTO agents(agent_id,name,description,system_prompt,enabled) "
                    "VALUES(?,?,?,?,1)",
                    (agent.agent_id, agent.name, agent.description, agent.system_prompt),
                )

    def list_agents(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM agents WHERE enabled=1 ORDER BY agent_id"
            ).fetchall()
        return [dict(row) for row in rows]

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
