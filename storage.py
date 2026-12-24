from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from matcher import core_tokens, normalize_text


class AlertStorage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._init_schema()
        self._excluded_cache: dict[int, set[int]] = {}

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

            # --- Client subscriptions (owner_telegram_id=0 means the operator) ---
            acc_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(accounts)")}
            if "owner_telegram_id" not in acc_cols:
                self._conn.execute(
                    "ALTER TABLE accounts ADD COLUMN owner_telegram_id INTEGER NOT NULL DEFAULT 0"
                )
            alert_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(alerts)")}
            if "owner_telegram_id" not in alert_cols:
                self._conn.execute(
                    "ALTER TABLE alerts ADD COLUMN owner_telegram_id INTEGER NOT NULL DEFAULT 0"
                )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS clients (
                    telegram_user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    subscription_expires_at TEXT,
                    suspended INTEGER NOT NULL DEFAULT 0,
                    notified_3d_for TEXT NOT NULL DEFAULT '',
                    notified_1d_for TEXT NOT NULL DEFAULT '',
                    notified_expired_for TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            ex_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(excluded_chats)")}
            if "owner_telegram_id" not in ex_cols:
                self._conn.execute("ALTER TABLE excluded_chats RENAME TO excluded_chats_legacy")
                self._conn.execute(
                    """
                    CREATE TABLE excluded_chats (
                        owner_telegram_id INTEGER NOT NULL DEFAULT 0,
                        chat_id INTEGER NOT NULL,
                        title TEXT NOT NULL DEFAULT '',
                        added_at TEXT NOT NULL,
                        PRIMARY KEY (owner_telegram_id, chat_id)
                    )
                    """
                )
                self._conn.execute(
                    "INSERT OR IGNORE INTO excluded_chats(owner_telegram_id,chat_id,title,added_at) "
                    "SELECT 0,chat_id,title,added_at FROM excluded_chats_legacy"
                )
                self._conn.execute("DROP TABLE excluded_chats_legacy")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_accounts_owner ON accounts(owner_telegram_id)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_alerts_owner_hash ON alerts(owner_telegram_id,text_hash,created_at)"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS message_checkpoints (
                    account_key TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    last_message_id INTEGER NOT NULL,
                    last_message_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (account_key, chat_id)
                )
                """
            )
            # Durable outbox: alerts that could not be sent on a weak
            # network survive restarts and are retried in time order, oldest first.
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    target_chat_id TEXT NOT NULL,
                    html_text TEXT NOT NULL,
                    reply_markup TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    priority INTEGER NOT NULL DEFAULT 1,
                    next_attempt_at TEXT NOT NULL,
                    last_error TEXT NOT NULL DEFAULT ''
                )
                """
            )
            cols = {r[1] for r in self._conn.execute("PRAGMA table_info(pending_alerts)")}
            if "priority" not in cols:
                self._conn.execute(
                    "ALTER TABLE pending_alerts ADD COLUMN priority INTEGER NOT NULL DEFAULT 1"
                )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_pending_alerts_due "
                "ON pending_alerts(next_attempt_at, created_at ASC)"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS alert_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_telegram_id INTEGER NOT NULL DEFAULT 0,
                    alert_id INTEGER NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('positive','negative')),
                    message_text TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(owner_telegram_id, alert_id)
                )
                """
            )
        try:
            os.chmod(self.db_path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    @staticmethod
    def hash_message(text: str) -> str:
        normalized = normalize_text(text)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def is_duplicate(self, text: str, dedup_hours: int, owner_telegram_id: int = 0,
                     sender_id: int | None = None, chat_id: int | None = None) -> bool:
        """Same text again. With sender+chat given (live lane), only the
        same person repeating in the same chat counts: a current request
        from another student is a new client, never suppressed."""
        digest = self.hash_message(text)
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=dedup_hours)).isoformat()
        sql = ("SELECT 1 FROM alerts WHERE owner_telegram_id = ? AND text_hash = ? "
               "AND created_at >= ?")
        params: list = [int(owner_telegram_id), digest, cutoff]
        if sender_id is not None and chat_id is not None:
            sql += " AND sender_id = ? AND chat_id = ?"
            params += [int(sender_id), int(chat_id)]
        row = self._conn.execute(sql + " LIMIT 1", params).fetchone()
        return row is not None

    def has_alert_for_message(self, chat_id: int, message_id: int, owner_telegram_id: int = 0) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM alerts WHERE owner_telegram_id = ? AND chat_id = ? AND message_id = ? LIMIT 1",
            (int(owner_telegram_id), int(chat_id), int(message_id)),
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
        owner_telegram_id: int = 0,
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
                    account_label, owner_telegram_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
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
                    int(owner_telegram_id),
                ),
            )
            return int(cur.lastrowid)

    def get_message_checkpoint(self, account_key: str, chat_id: int) -> int:
        row = self._conn.execute(
            "SELECT last_message_id FROM message_checkpoints WHERE account_key=? AND chat_id=?",
            (str(account_key), int(chat_id)),
        ).fetchone()
        return int(row[0]) if row else 0

    def set_message_checkpoint(
        self, account_key: str, chat_id: int, message_id: int, message_at: str = ""
    ) -> None:
        """Durably advance one account/chat checkpoint; never move it back."""
        if not chat_id or not message_id:
            return
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO message_checkpoints(
                    account_key,chat_id,last_message_id,last_message_at,updated_at
                ) VALUES (?,?,?,?,?)
                ON CONFLICT(account_key,chat_id) DO UPDATE SET
                    last_message_id=MAX(message_checkpoints.last_message_id, excluded.last_message_id),
                    last_message_at=CASE
                        WHEN excluded.last_message_id >= message_checkpoints.last_message_id
                        THEN excluded.last_message_at ELSE message_checkpoints.last_message_at END,
                    updated_at=excluded.updated_at
                """,
                (str(account_key), int(chat_id), int(message_id), str(message_at or ""), now),
            )

    def has_message_checkpoints(self, account_key: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM message_checkpoints WHERE account_key=? LIMIT 1",
            (str(account_key),),
        ).fetchone()
        return row is not None

    # --- Durable pending-alert outbox (weak-network delivery) ---
    def enqueue_pending_alert(
        self, *, dedupe_key: str, target_chat_id: str | int,
        html_text: str, reply_markup: dict[str, Any] | None = None,
        created_at: datetime | None = None, priority: int = 1,
    ) -> bool:
        """Queue once per dedupe_key. True if newly queued."""
        now = (created_at or datetime.now(timezone.utc)).isoformat()
        with self._conn:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO pending_alerts"
                "(dedupe_key,target_chat_id,html_text,reply_markup,created_at,next_attempt_at,priority) "
                "VALUES (?,?,?,?,?,?,?)",
                (str(dedupe_key), str(target_chat_id), html_text,
                 json.dumps(reply_markup, ensure_ascii=False) if reply_markup else "",
                 now, now, int(priority)),
            )
            return cur.rowcount > 0

    def due_pending_alerts(self, limit: int = 20, now: datetime | None = None) -> list[dict[str, Any]]:
        """Due alerts: live (priority 0) first, then missed in time order."""
        stamp = (now or datetime.now(timezone.utc)).isoformat()
        rows = self._conn.execute(
            "SELECT * FROM pending_alerts WHERE next_attempt_at<=? "
            "ORDER BY priority ASC, created_at ASC, id ASC LIMIT ?",
            (stamp, max(1, int(limit))),
        ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            try:
                item["reply_markup"] = json.loads(item["reply_markup"]) if item["reply_markup"] else None
            except (TypeError, ValueError):
                item["reply_markup"] = None
            out.append(item)
        return out

    def pending_alert_count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) FROM pending_alerts").fetchone()
        return int(row[0]) if row else 0

    def make_pending_alerts_due(self) -> int:
        """Make every queued alert due now (startup/reconnect retry)."""
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            cur = self._conn.execute(
                "UPDATE pending_alerts SET next_attempt_at=? WHERE next_attempt_at>?",
                (now, now),
            )
            return int(cur.rowcount or 0)

    def delete_pending_alert(self, pending_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute("DELETE FROM pending_alerts WHERE id=?", (int(pending_id),))
            return cur.rowcount > 0

    def defer_pending_alert(self, pending_id: int, delay_seconds: float, error: str = "") -> int:
        """Record a failed attempt; short graduated retry. Returns attempts."""
        row = self._conn.execute(
            "SELECT attempts FROM pending_alerts WHERE id=?", (int(pending_id),)
        ).fetchone()
        if row is None:
            return 0
        attempts = int(row[0]) + 1
        nxt = (datetime.now(timezone.utc) + timedelta(seconds=max(1.0, delay_seconds))).isoformat()
        with self._conn:
            self._conn.execute(
                "UPDATE pending_alerts SET attempts=?, next_attempt_at=?, last_error=? WHERE id=?",
                (attempts, nxt, str(error)[:200], int(pending_id)),
            )
        return attempts

    def delete_alert(self, alert_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute("DELETE FROM alerts WHERE id=?", (int(alert_id),))
            return cur.rowcount > 0

    def get_alert(self, alert_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM alerts WHERE id = ?", (int(alert_id),)).fetchone()
        return dict(row) if row else None

    def mark_alert_handled(
        self, alert_id: int, handled: bool = True, owner_telegram_id: int | None = None
    ) -> bool:
        with self._conn:
            if owner_telegram_id is None:
                cur = self._conn.execute(
                    "UPDATE alerts SET handled = ? WHERE id = ?",
                    (1 if handled else 0, int(alert_id)),
                )
            else:
                cur = self._conn.execute(
                    "UPDATE alerts SET handled = ? WHERE id = ? AND owner_telegram_id = ?",
                    (1 if handled else 0, int(alert_id), int(owner_telegram_id)),
                )
            return cur.rowcount > 0


    def add_feedback(self, owner_telegram_id: int, alert_id: int, kind: str, message_text: str) -> int:
        if kind not in {"positive", "negative"}:
            raise ValueError(kind)
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO alert_feedback(owner_telegram_id,alert_id,kind,message_text,created_at)
                VALUES (?,?,?,?,?)
                ON CONFLICT(owner_telegram_id,alert_id) DO UPDATE SET
                    kind=excluded.kind, message_text=excluded.message_text, created_at=excluded.created_at
                """,
                (int(owner_telegram_id), int(alert_id), kind, message_text, now),
            )
            row = self._conn.execute(
                "SELECT id FROM alert_feedback WHERE owner_telegram_id=? AND alert_id=?",
                (int(owner_telegram_id), int(alert_id)),
            ).fetchone()
            return int(row["id"])

    def delete_feedback(self, owner_telegram_id: int, feedback_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM alert_feedback WHERE owner_telegram_id=? AND id=?",
                (int(owner_telegram_id), int(feedback_id)),
            )
            return cur.rowcount > 0

    def delete_feedback_for_alert(self, owner_telegram_id: int, alert_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM alert_feedback WHERE owner_telegram_id=? AND alert_id=?",
                (int(owner_telegram_id), int(alert_id)),
            )
            return cur.rowcount > 0

    def list_feedback(self, owner_telegram_id: int = 0, kind: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        if kind:
            rows = self._conn.execute(
                "SELECT * FROM alert_feedback WHERE owner_telegram_id=? AND kind=? ORDER BY id DESC LIMIT ?",
                (int(owner_telegram_id), kind, int(limit)),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM alert_feedback WHERE owner_telegram_id=? ORDER BY id DESC LIMIT ?",
                (int(owner_telegram_id), int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _similarity(text: str, example: str) -> float:
        a, b = set(core_tokens(text)), set(core_tokens(example))
        if not a or not b:
            return 1.0 if normalize_text(text) == normalize_text(example) and normalize_text(text) else 0.0
        overlap = len(a & b)
        if overlap < 2:
            return 1.0 if normalize_text(text) == normalize_text(example) else 0.0
        # Containment catches greetings/extra words; Jaccard prevents a
        # short generic phrase from blocking a different important request.
        return max(overlap / min(len(a), len(b)) * 0.7 + overlap / len(a | b) * 0.3, 0.0)

    def feedback_texts(self, owner_telegram_id: int, limit: int = 100) -> tuple[list[str], list[str]]:
        pos: list[str] = []
        neg: list[str] = []
        for row in self.list_feedback(owner_telegram_id, limit=limit):
            (pos if row["kind"] == "positive" else neg).append(str(row["message_text"]))
        return pos, neg

    def feedback_scores(self, owner_telegram_id: int, text: str) -> tuple[float, float]:
        """(negative, positive) best similarity for this owner only."""
        neg = pos = 0.0
        for row in self.list_feedback(owner_telegram_id, limit=500):
            score = self._similarity(text, row["message_text"])
            if row["kind"] == "negative":
                neg = max(neg, score)
            else:
                pos = max(pos, score)
        return neg, pos

    def get_recent_alerts(self, limit: int = 5, owner_telegram_id: int = 0) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM alerts WHERE owner_telegram_id = ? ORDER BY id DESC LIMIT ?",
            (int(owner_telegram_id), limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_stats(self, owner_telegram_id: int = 0) -> dict[str, int]:
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        total = self._conn.execute("SELECT COUNT(*) FROM alerts WHERE owner_telegram_id = ?", (int(owner_telegram_id),)).fetchone()[0]
        today = self._conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE owner_telegram_id = ? AND created_at >= ?", (int(owner_telegram_id), today_start)
        ).fetchone()[0]
        handled_today = self._conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE owner_telegram_id = ? AND created_at >= ? AND handled = 1",
            (int(owner_telegram_id), today_start),
        ).fetchone()[0]
        return {
            "today": int(today),
            "handled_today": int(handled_today),
            "total": int(total),
        }

    def get_daily_summary(self, hours: int = 24, owner_telegram_id: int = 0) -> dict[str, Any]:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        rows = self._conn.execute(
            "SELECT chat_title, categories, handled FROM alerts WHERE owner_telegram_id = ? AND created_at >= ?",
            (int(owner_telegram_id), cutoff),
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
    def get_excluded_chat_ids(self, owner_telegram_id: int = 0) -> set[int]:
        owner = int(owner_telegram_id)
        if owner not in self._excluded_cache:
            rows = self._conn.execute(
                "SELECT chat_id FROM excluded_chats WHERE owner_telegram_id = ?", (owner,)
            ).fetchall()
            self._excluded_cache[owner] = {int(r["chat_id"]) for r in rows}
        return self._excluded_cache[owner]

    def add_excluded_chat(self, chat_id: int, title: str = "", owner_telegram_id: int = 0) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO excluded_chats (owner_telegram_id, chat_id, title, added_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(owner_telegram_id, chat_id) DO UPDATE SET title = COALESCE(NULLIF(excluded.title, ''), excluded_chats.title)
                """,
                (int(owner_telegram_id), int(chat_id), title, now),
            )
            self._excluded_cache.pop(int(owner_telegram_id), None)
            return cur.rowcount > 0

    def remove_excluded_chat(self, chat_id: int, owner_telegram_id: int = 0) -> bool:
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM excluded_chats WHERE owner_telegram_id = ? AND chat_id = ?", (int(owner_telegram_id), int(chat_id)),
            )
            self._excluded_cache.pop(int(owner_telegram_id), None)
            return cur.rowcount > 0

    def list_excluded_chats(self, owner_telegram_id: int = 0) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT chat_id, title, added_at FROM excluded_chats WHERE owner_telegram_id = ? ORDER BY added_at DESC",
            (int(owner_telegram_id),),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_latest_chat_title(self, chat_id: int, owner_telegram_id: int = 0) -> str:
        row = self._conn.execute(
            "SELECT chat_title FROM alerts WHERE owner_telegram_id = ? AND chat_id = ? AND chat_title IS NOT NULL AND chat_title != '' ORDER BY id DESC LIMIT 1",
            (int(owner_telegram_id), int(chat_id)),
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
        owner_telegram_id: int = 0,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO accounts (label, phone, session_path, user_id, username, display_name, enabled, added_at, owner_telegram_id)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (label, phone, session_path, user_id, username or "", display_name or "", now, int(owner_telegram_id)),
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

    # --- Client subscriptions ---
    def ensure_client(self, telegram_user_id: int, username: str = "", display_name: str = "") -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO clients(telegram_user_id,username,display_name,created_at,updated_at)
                VALUES(?,?,?,?,?)
                ON CONFLICT(telegram_user_id) DO UPDATE SET
                  username=CASE WHEN excluded.username!='' THEN excluded.username ELSE clients.username END,
                  display_name=CASE WHEN excluded.display_name!='' THEN excluded.display_name ELSE clients.display_name END,
                  updated_at=excluded.updated_at
                """,
                (int(telegram_user_id), username or "", display_name or "", now, now),
            )
        return self.get_client(telegram_user_id)  # type: ignore[return-value]

    def get_client(self, telegram_user_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM clients WHERE telegram_user_id = ?", (int(telegram_user_id),)
        ).fetchone()
        return dict(row) if row else None

    def list_clients(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM clients ORDER BY created_at ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _parse_dt(raw: str | None) -> datetime | None:
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    def subscription_expires_at(self, telegram_user_id: int) -> datetime | None:
        client = self.get_client(telegram_user_id)
        return self._parse_dt(client.get("subscription_expires_at")) if client else None

    def is_subscription_active(self, telegram_user_id: int, now: datetime | None = None) -> bool:
        if int(telegram_user_id) == 0:
            return True
        client = self.get_client(telegram_user_id)
        if not client or client.get("suspended"):
            return False
        expires = self._parse_dt(client.get("subscription_expires_at"))
        return bool(expires and expires > (now or datetime.now(timezone.utc)))

    def activate_client(self, telegram_user_id: int, days: int = 30, now: datetime | None = None) -> datetime:
        days = max(1, int(days))
        now = now or datetime.now(timezone.utc)
        self.ensure_client(telegram_user_id)
        current = self.subscription_expires_at(telegram_user_id)
        base = current if current and current > now and not (self.get_client(telegram_user_id) or {}).get("suspended") else now
        expires = base + timedelta(days=days)
        with self._conn:
            self._conn.execute(
                "UPDATE clients SET subscription_expires_at=?, suspended=0, "
                "notified_3d_for='', notified_1d_for='', notified_expired_for='', updated_at=? "
                "WHERE telegram_user_id=?",
                (expires.isoformat(), now.isoformat(), int(telegram_user_id)),
            )
        return expires

    def stop_client(self, telegram_user_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute(
                "UPDATE clients SET suspended=1, updated_at=? WHERE telegram_user_id=?",
                (datetime.now(timezone.utc).isoformat(), int(telegram_user_id)),
            )
            return cur.rowcount > 0

    def delete_client(self, telegram_user_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM clients WHERE telegram_user_id=?", (int(telegram_user_id),)
            )
            return cur.rowcount > 0

    def mark_client_notified(self, telegram_user_id: int, field: str, expiry_key: str) -> None:
        if field not in {"notified_3d_for", "notified_1d_for", "notified_expired_for"}:
            raise ValueError(field)
        with self._conn:
            self._conn.execute(
                f"UPDATE clients SET {field}=? WHERE telegram_user_id=?",
                (expiry_key, int(telegram_user_id)),
            )

    def list_accounts_for_owner(self, owner_telegram_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM accounts WHERE owner_telegram_id=? ORDER BY id ASC",
            (int(owner_telegram_id),),
        ).fetchall()
        return [dict(r) for r in rows]


    def close(self) -> None:
        self._conn.close()
