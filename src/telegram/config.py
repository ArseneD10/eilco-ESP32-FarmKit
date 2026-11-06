from __future__ import annotations

import os


def load_telegram_config() -> tuple[str, frozenset[int]]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN is not set. Export it or add it to a .env file (never commit the token)."
        )
    raw_ids = os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "").strip()
    if not raw_ids:
        raise RuntimeError(
            "TELEGRAM_ALLOWED_CHAT_IDS is empty. Set a comma-separated list of Telegram user or group IDs."
        )
    allowed: set[int] = set()
    for part in raw_ids.split(","):
        part = part.strip()
        if not part:
            continue
        allowed.add(int(part))
    if not allowed:
        raise RuntimeError("TELEGRAM_ALLOWED_CHAT_IDS contained no valid integers.")
    return token, frozenset(allowed)
