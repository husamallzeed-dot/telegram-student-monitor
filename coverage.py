"""تدقيق تغطية المجموعات ومنع تكرار التنبيه بين حسابي المالك/النائب."""
from __future__ import annotations

import hashlib


def chat_hash(chat_id) -> str:
    return hashlib.sha1(str(chat_id).encode()).hexdigest()[:16]


def dialog_kind(dialog) -> str:
    entity = getattr(dialog, "entity", dialog)
    if getattr(dialog, "is_group", False):
        return "megagroup" if getattr(entity, "megagroup", False) else "group"
    if getattr(dialog, "is_channel", False):
        return "megagroup" if getattr(entity, "megagroup", False) else "channel"
    if getattr(entity, "megagroup", False):
        return "megagroup"
    if getattr(entity, "broadcast", False):
        return "channel"
    return "other"


def audit_dialogs(dialogs) -> dict:
    counts = {"group": 0, "megagroup": 0, "channel": 0, "other": 0}
    hashes = []
    for dialog in dialogs or []:
        kind = dialog_kind(dialog)
        counts[kind] = counts.get(kind, 0) + 1
        if kind in ("group", "megagroup", "channel"):
            cid = getattr(dialog, "id", None)
            if cid is None:
                cid = getattr(getattr(dialog, "entity", None), "id", None)
            if cid is not None:
                hashes.append(chat_hash(cid))
    hashes = sorted(set(hashes))
    return {**counts, "eligible": len(hashes), "chat_hashes": hashes}


def overlap(a: dict, b: dict) -> dict:
    sa, sb = set(a.get("chat_hashes", [])), set(b.get("chat_hashes", []))
    return {"shared": len(sa & sb), "only_a": len(sa - sb),
            "only_b": len(sb - sa), "union": len(sa | sb)}


def dedup_recipient(uid: str, is_admin: bool) -> str:
    """المالك ونائبه شخص واحد بحسابين: مفتاح منع تكرار واحد."""
    return "admin-shared" if is_admin else str(uid)
