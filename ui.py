from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timedelta, timezone

YEMEN_TZ = timezone(timedelta(hours=3))

# --- Luxury brand identity (Telegram text UI) ---
BRAND_NAME = "الرفيق الأكاديمي"
BRAND_NAME_EN = "Academic Companion"
BRAND_MARK = "✦"
BRAND_TAGLINE = "رصدٌ ذكي · تنبيهٌ فوري · حضورٌ يليق بك"
LUX_DIVIDER = "─ ─ ─ ✦ ─ ─ ─"
LUX_RULE = "━━━━━━━━ ✦ ━━━━━━━━"


def brand_header(subtitle: str = "") -> str:
    """Elegant, consistent header for Telegram HTML messages."""
    lines = [f"{BRAND_MARK} <b>{BRAND_NAME}</b> {BRAND_MARK}"]
    if subtitle:
        lines.append(f"<i>{subtitle}</i>")
    lines.append(LUX_DIVIDER)
    return "\n".join(lines)


def brand_footer() -> str:
    return f"{LUX_DIVIDER}\n<i>{BRAND_TAGLINE}</i>"

# Calm OLED-friendly ANSI palette (disabled automatically when non-TTY or NO_COLOR is set)
_USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, text: str) -> str:
    if not _USE_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def teal(text: str) -> str:
    return _c("38;5;44", text)


def emerald(text: str) -> str:
    return _c("38;5;78", text)


def amber(text: str) -> str:
    return _c("38;5;215", text)


def coral(text: str) -> str:
    return _c("38;5;203", text)


def muted(text: str) -> str:
    return _c("38;5;245", text)


def bold(text: str) -> str:
    return _c("1", text)


def format_yemen_time(dt: datetime | None = None, *, with_date: bool = True) -> str:
    local = (dt or datetime.now(timezone.utc)).astimezone(YEMEN_TZ)
    hour_12 = local.hour % 12 or 12
    period = "ص" if local.hour < 12 else "م"
    time_part = f"{hour_12:02d}:{local.minute:02d} {period}"
    if with_date:
        return f"{local.strftime('%Y-%m-%d')} · {time_part}"
    return time_part


def progress_bar(done: int, total: int, width: int = 8) -> str:
    if total <= 0:
        return "░" * width + " 0%"
    ratio = max(0.0, min(1.0, done / total))
    filled = round(ratio * width)
    pct = round(ratio * 100)
    return f"{'▓' * filled}{'░' * (width - filled)} {pct}%"


def score_bar(score: int, max_score: int = 10, width: int = 5) -> str:
    clamped = max(0, min(max_score, score))
    filled = round((clamped / max_score) * width) if max_score else 0
    return f"{'●' * filled}{'○' * (width - filled)} {clamped}/{max_score}"


class TermuxColorFormatter(logging.Formatter):
    """Clean, compact, eye-friendly log formatter for mobile Termux screens."""

    _BADGES = {
        logging.DEBUG: ("90", "·"),
        logging.INFO: ("38;5;44", "●"),
        logging.WARNING: ("38;5;215", "▲"),
        logging.ERROR: ("38;5;203", "✖"),
        logging.CRITICAL: ("1;38;5;203", "✖"),
    }

    def format(self, record: logging.LogRecord) -> str:
        t = datetime.fromtimestamp(record.created, tz=YEMEN_TZ).strftime("%H:%M:%S")
        color, glyph = self._BADGES.get(record.levelno, ("38;5;44", "●"))
        msg = record.getMessage()
        if record.exc_info:
            msg = f"{msg}\n{self.formatException(record.exc_info)}"
        if _USE_COLOR:
            return f"\033[38;5;244m{t}\033[0m \033[{color}m{glyph}\033[0m {msg}"
        return f"{t} | {record.levelname:<7} | {msg}"


def render_startup_banner(
    *,
    accounts_active: int,
    accounts_total: int,
    monitor_mode: str,
    strictness_label: str,
    delivery_mode: str,
    kw_stats: dict[str, int],
    today_alerts: int,
    total_alerts: int,
) -> str:
    line = "─" * 46
    mode_ar = "مجموعات محددة" if monitor_mode == "whitelist" else "كل المجموعات"
    now_str = format_yemen_time()
    rows = [
        "",
        teal(f"╭{line}╮"),
        f"{teal('│')}  {bold(amber('✦'))} {bold('Academic Companion')}  {muted('· الرفيق الأكاديمي')}  {teal('│')}",
        teal(f"├{line}┤"),
        f"  {muted('الحسابات')}  : {emerald(f'{accounts_active}/{accounts_total} متصل')}",
        f"  {muted('الدقة')}     : {teal(strictness_label)}",
        f"  {muted('القاموس')}   : {kw_stats['keywords']} كلمة · {kw_stats['strong_phrases']} عبارة قوية · {kw_stats['exclude_words']} استبعاد",
        f"  {muted('المراقبة')}  : {mode_ar}",
        f"  {muted('التنبيهات')} : {delivery_mode}",
        f"  {muted('الإحصاء')}   : اليوم {bold(str(today_alerts))} · الإجمالي {total_alerts}",
        f"  {muted('الوقت')}     : {now_str} (اليمن)",
        teal(f"╰{line}╯"),
        muted("  الأوامر داخل البوت: /menu  ·  للإيقاف: Ctrl+C"),
        "",
    ]
    return "\n".join(rows)
