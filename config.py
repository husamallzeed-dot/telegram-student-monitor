from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "y"}


def _parse_chat_ids(value: str | None) -> set[int]:
    if not value:
        return set()
    ids: set[int] = set()
    for part in value.split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        try:
            ids.add(int(cleaned))
        except ValueError as exc:
            raise ValueError(f"معرف المجموعة غير صالح: {cleaned!r}") from exc
    return ids


def _parse_target(value: str | None) -> str | int:
    raw = (value or "me").strip()
    if not raw or raw.lower() == "me":
        return "me"
    if raw.lstrip("-").isdigit():
        return int(raw)
    return raw


@dataclass(frozen=True)
class Settings:
    api_id: int
    api_hash: str
    session_name: str = "student_monitor"
    session_string: str = ""
    alert_target: str | int = "me"
    alert_bot_token: str = ""
    alert_bot_chat_id: str = ""
    allow_saved_messages_fallback: bool = False
    monitor_mode: str = "all"  # "all" or "whitelist"
    allowed_chat_ids: set[int] = field(default_factory=set)
    excluded_chat_ids: set[int] = field(default_factory=set)
    monitor_channels: bool = False
    min_message_length: int = 10
    dedup_hours: int = 24
    ignore_bots: bool = True
    ignore_self: bool = True
    ignore_competitor_ads: bool = True
    filter_strictness: str = "strict"  # "strict", "balanced", "broad"
    keywords_file: Path = Path("keywords.json")
    db_path: Path = Path("monitor.db")
    log_level: str = "INFO"
    ai_provider: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    ai_base_url: str = "https://api.openai.com/v1"
    ai_timeout: float = 12.0

    @property
    def has_external_ai(self) -> bool:
        return bool(self.ai_api_key and self.ai_model)

    @property
    def has_alert_bot_token(self) -> bool:
        return bool(self.alert_bot_token)

    @property
    def use_alert_bot(self) -> bool:
        return bool(self.alert_bot_token and self.alert_bot_chat_id)

    def should_monitor_chat(self, chat_id: int, is_channel: bool = False) -> bool:
        if is_channel and not self.monitor_channels:
            return False
        if chat_id in self.excluded_chat_ids:
            return False
        if self.monitor_mode == "whitelist":
            return chat_id in self.allowed_chat_ids
        return True


def load_settings(env_path: str | Path | None = None) -> Settings:
    load_dotenv(dotenv_path=env_path)

    api_id_raw = os.getenv("API_ID", "").strip()
    api_hash = os.getenv("API_HASH", "").strip()

    if not api_id_raw or not api_id_raw.isdigit():
        raise ValueError(
            "يرجى ضبط API_ID بشكل صحيح في ملف .env (يمكنك الحصول عليه من https://my.telegram.org)."
        )
    if not api_hash or api_hash == "your_api_hash_here":
        raise ValueError(
            "يرجى ضبط API_HASH بشكل صحيح في ملف .env (يمكنك الحصول عليه من https://my.telegram.org)."
        )

    monitor_mode = os.getenv("MONITOR_MODE", "all").strip().lower()
    if monitor_mode not in {"all", "whitelist"}:
        raise ValueError("قيمة MONITOR_MODE يجب أن تكون 'all' أو 'whitelist'.")

    filter_strictness = os.getenv("FILTER_STRICTNESS", "strict").strip().lower()
    if filter_strictness not in {"strict", "balanced", "broad"}:
        filter_strictness = "strict"

    return Settings(
        api_id=int(api_id_raw),
        api_hash=api_hash,
        session_name=os.getenv("SESSION_NAME", "student_monitor").strip() or "student_monitor",
        session_string=os.getenv("SESSION_STRING", "").strip(),
        alert_target=_parse_target(os.getenv("ALERT_TARGET", "me")),
        alert_bot_token=os.getenv("ALERT_BOT_TOKEN", "").strip(),
        alert_bot_chat_id=os.getenv("ALERT_BOT_CHAT_ID", "").strip(),
        allow_saved_messages_fallback=_parse_bool(os.getenv("ALLOW_SAVED_MESSAGES_FALLBACK"), False),
        monitor_mode=monitor_mode,
        allowed_chat_ids=_parse_chat_ids(os.getenv("ALLOWED_CHAT_IDS")),
        excluded_chat_ids=_parse_chat_ids(os.getenv("EXCLUDED_CHAT_IDS")),
        monitor_channels=_parse_bool(os.getenv("MONITOR_CHANNELS"), False),
        min_message_length=max(1, int(os.getenv("MIN_MESSAGE_LENGTH", "10"))),
        dedup_hours=max(1, int(os.getenv("DEDUP_HOURS", "24"))),
        ignore_bots=_parse_bool(os.getenv("IGNORE_BOTS"), True),
        ignore_self=_parse_bool(os.getenv("IGNORE_SELF"), True),
        ignore_competitor_ads=_parse_bool(os.getenv("IGNORE_COMPETITOR_ADS"), True),
        filter_strictness=filter_strictness,
        keywords_file=Path(os.getenv("KEYWORDS_FILE", "keywords.json")),
        db_path=Path(os.getenv("DB_PATH", "monitor.db")),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        ai_provider=os.getenv("AI_PROVIDER", "").strip(),
        ai_api_key=os.getenv("AI_API_KEY", "").strip(),
        ai_model=os.getenv("AI_MODEL", "").strip(),
        ai_base_url=os.getenv("AI_BASE_URL", "https://api.openai.com/v1").strip() or "https://api.openai.com/v1",
        ai_timeout=max(2.0, min(60.0, float(os.getenv("AI_TIMEOUT", "12") or 12))),
    )
