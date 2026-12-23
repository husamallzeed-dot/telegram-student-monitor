from __future__ import annotations

import hashlib
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from matcher import normalize_text


class AlertStorage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._init_schema()
        self._excluded_cache: set[int] | None = None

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
                    created_at TEXT NOT NULL,
                    handled INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            # Migrate older DBs missing newer columns
            cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(alerts)").fetchall()
            }
            if "handled" not in cols:
                self._conn.execute(
                    "ALTER TABLE alerts ADD COLUMN handled INTEGER NOT NULL DEFAULT 0"
                )
            if "account_label" not in cols:
                self._conn.execute(
                    "ALTER TABLE alerts ADD COLUMN account_label TEXT NOT NULL DEFAULT ''"
                )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_alerts_hash_time ON alerts(text_hash, created_at)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_alerts_created_at ON alerts(created_at)"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS excluded_chats (
                    chat_id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    added_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT NOT NULL,
                    phone TEXT NOT NULL DEFAULT '',
                    session_path TEXT NOT NULL UNIQUE,
                    user_id INTEGER,
                    username TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    added_at TEXT NOT NULL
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
        account_label: str = "",
    ) -> int:
        digest = self.hash_message(message_text)
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO alerts (
                    text_hash, chat_id, chat_title, sender_id, sender_name,
                    sender_username, message_id, message_link, categories,
                    keywords, confidence, message_text, created_at, handled,
                    account_label
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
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
                    account_label,
                ),
            )
            return int(cur.lastrowid)

    def mark_alert_handled(self, alert_id: int, handled: bool = True) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE alerts SET handled = ? WHERE id = ?",
                (1 if handled else 0, alert_id),
            )

    def get_recent_alerts(self, limit: int = 5) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_stats(self) -> dict[str, int]:
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        total = self._conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        today = self._conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE created_at >= ?", (today_start,)
        ).fetchone()[0]
        handled_today = self._conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE created_at >= ? AND handled = 1",
            (today_start,),
        ).fetchone()[0]
        return {
            "today": int(today),
            "handled_today": int(handled_today),
            "total": int(total),
        }

    def get_daily_summary(self, hours: int = 24) -> dict[str, Any]:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        rows = self._conn.execute(
            "SELECT chat_title, categories, handled FROM alerts WHERE created_at >= ?",
            (cutoff,),
        ).fetchall()
        cat_counter: Counter[str] = Counter()
        group_counter: Counter[str] = Counter()
        handled = 0
        for row in rows:
            if row["handled"]:
                handled += 1
            if row["chat_title"]:
                group_counter[row["chat_title"]] += 1
            for cat in (row["categories"] or "").split(","):
                c = cat.strip()
                if c:
                    cat_counter[c] += 1
        return {
            "count": len(rows),
            "handled": handled,
            "top_categories": cat_counter.most_common(5),
            "top_groups": group_counter.most_common(5),
        }

    # --- Key/value persistent state ---
    def get_state(self, key: str, default: str = "") -> str:
        row = self._conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_state(self, key: str, value: str) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO state (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def get_bool_state(self, key: str, default: bool) -> bool:
        val = self.get_state(key, "")
        if not val:
            return default
        return val in {"1", "true", "yes", "on"}

    def set_bool_state(self, key: str, value: bool) -> None:
        self.set_state(key, "1" if value else "0")

    def get_int_state(self, key: str, default: int) -> int:
        val = self.get_state(key, "")
        try:
            return int(val) if val else default
        except ValueError:
            return default

    # --- Pause & timed pause ---
    def get_pause_until(self) -> datetime | None:
        raw = self.get_state("pause_until", "")
        if not raw:
            return None
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            return None

    def set_pause_until(self, dt: datetime | None) -> None:
        if dt is None:
            self.set_state("pause_until", "")
            self.set_state("paused", "0")
        else:
            self.set_state("pause_until", dt.isoformat())
            self.set_state("paused", "1")

    def is_paused(self) -> bool:
        until = self.get_pause_until()
        if until is not None:
            if datetime.now(timezone.utc) >= until:
                self.set_pause_until(None)
                return False
            return True
        return self.get_state("paused", "0") == "1"

    def set_paused(self, paused: bool) -> None:
        self.set_state("paused", "1" if paused else "0")
        if not paused:
            self.set_state("pause_until", "")

    # --- Dynamic excluded chats (mute noisy groups from alert buttons) ---
    def get_excluded_chat_ids(self) -> set[int]:
        if self._excluded_cache is None:
            rows = self._conn.execute("SELECT chat_id FROM excluded_chats").fetchall()
            self._excluded_cache = {int(r["chat_id"]) for r in rows}
        return self._excluded_cache

    def add_excluded_chat(self, chat_id: int, title: str = "") -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO excluded_chats (chat_id, title, added_at)
                VALUES (?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET title = COALESCE(NULLIF(excluded.title, ''), excluded_chats.title)
                """,
                (int(chat_id), title, now),
            )
            self._excluded_cache = None
            return cur.rowcount > 0

    def remove_excluded_chat(self, chat_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM excluded_chats WHERE chat_id = ?", (int(chat_id),)
            )
            self._excluded_cache = None
            return cur.rowcount > 0

    def list_excluded_chats(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT chat_id, title, added_at FROM excluded_chats ORDER BY added_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_latest_chat_title(self, chat_id: int) -> str:
        row = self._conn.execute(
            "SELECT chat_title FROM alerts WHERE chat_id = ? AND chat_title IS NOT NULL AND chat_title != '' ORDER BY id DESC LIMIT 1",
            (int(chat_id),),
        ).fetchone()
        return str(row["chat_title"]) if row else ""

    # --- Multi-account storage ---
    def add_account(
        self,
        *,
        label: str,
        phone: str,
        session_path: str,
        user_id: int | None,
        username: str,
        display_name: str,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO accounts (label, phone, session_path, user_id, username, display_name, enabled, added_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (label, phone, session_path, user_id, username or "", display_name or "", now),
            )
            return int(cur.lastrowid)

    def list_accounts(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM accounts WHERE enabled = 1 ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def list_all_accounts(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM accounts ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_account(self, account_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM accounts WHERE id = ?", (int(account_id),)
        ).fetchone()
        return dict(row) if row else None

    def get_account_by_user_id(self, user_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM accounts WHERE user_id = ? LIMIT 1", (int(user_id),)
        ).fetchone()
        return dict(row) if row else None

    def set_account_enabled(self, account_id: int, enabled: bool) -> bool:
        with self._conn:
            cur = self._conn.execute(
                "UPDATE accounts SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, int(account_id)),
            )
            return cur.rowcount > 0

    def next_account_number(self) -> int:
        row = self._conn.execute("SELECT COALESCE(MAX(id), 0) FROM accounts").fetchone()
        return int(row[0]) + 2

    def remove_account(self, account_id: int) -> dict[str, Any] | None:
        acc = self.get_account(account_id)
        if not acc:
            return None
        with self._conn:
            self._conn.execute("DELETE FROM accounts WHERE id = ?", (int(account_id),))
        return acc

    def close(self) -> None:
        self._conn.close()
