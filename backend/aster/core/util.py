from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:24]
    return f"{prefix}_{raw}" if prefix else raw


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


_FTS_SAFE = re.compile(r"[^\w\s]", re.UNICODE)


def fts_query(text: str) -> str:
    """Turn arbitrary user text into a safe FTS5 MATCH expression.

    FTS5 treats many characters as operators, so a raw user string like
    `what's the C++ plan?` is a syntax error. We strip punctuation and OR the
    remaining tokens with prefix matching.
    """
    tokens = [token for token in _FTS_SAFE.sub(" ", text).split() if len(token) > 1]
    if not tokens:
        return ""
    return " OR ".join(f'"{token}"*' for token in tokens[:32])
