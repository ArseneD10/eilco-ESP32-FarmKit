from __future__ import annotations

from telegram.ext import Application

from src.brain.service import Brain
from src.telegram.handlers import register_handlers


def build_application(token: str, brain: Brain, allowed_chat_ids: frozenset[int]) -> Application:
    app = Application.builder().token(token).build()
    register_handlers(app, brain, allowed_chat_ids)
    return app
