from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from matcher import normalize_text


class AlertStorage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text_hash TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    chat_title TEXT,
                    sender_id INTEGER,
                    sender_name TEXT,
                    sender_username TEXT,
                    message_id INTEGER,
                    message_link TEXT,
                    categories TEXT,
                    keywords TEXT,
                    confidence TEXT,
                    message_text TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_alerts_hash_time ON alerts(text_hash, created_at)"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def hash_message(text: str) -> str:
        normalized = normalize_text(text)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def is_duplicate(self, text: str, dedup_hours: int) -> bool:
        digest = self.hash_message(text)
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=dedup_hours)).isoformat()
        row = self._conn.execute(
            "SELECT 1 FROM alerts WHERE text_hash = ? AND created_at >= ? LIMIT 1",
            (digest, cutoff),
        ).fetchone()
        return row is not None

    def record_alert(
        self,
        *,
        chat_id: int,
        chat_title: str,
        sender_id: int | None,
        sender_name: str,
        sender_username: str | None,
        message_id: int,
        message_link: str | None,
        categories: list[str],
        keywords: list[str],
        confidence: str,
        message_text: str,
    ) -> None:
        digest = self.hash_message(message_text)
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO alerts (
                    text_hash, chat_id, chat_title, sender_id, sender_name,
                    sender_username, message_id, message_link, categories,
                    keywords, confidence, message_text, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    digest,
                    chat_id,
                    chat_title,
                    sender_id,
                    sender_name,
                    sender_username,
                    message_id,
                    message_link,
                    ", ".join(categories),
                    ", ".join(keywords),
                    confidence,
                    message_text,
                    now,
                ),
            )

    def get_stats(self) -> dict[str, int]:
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        total = self._conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        today = self._conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE created_at >= ?", (today_start,)
        ).fetchone()[0]
        return {"today": int(today), "total": int(total)}

    def is_paused(self) -> bool:
        row = self._conn.execute("SELECT value FROM state WHERE key = 'paused'").fetchone()
        return bool(row and row["value"] == "1")

    def set_paused(self, paused: bool) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO state (key, value) VALUES ('paused', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                ("1" if paused else "0",),
            )

    def close(self) -> None:
        self._conn.close()
