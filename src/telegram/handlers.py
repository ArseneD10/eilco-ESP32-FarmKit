from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Callable

from telegram import Update
from telegram.ext import ContextTypes

from src.brain.service import Brain
from src.config import ALERT_COMPONENT

if TYPE_CHECKING:
    from collections.abc import Coroutine

def parse_set_command_args(args: list[str]) -> tuple[str, bool]:
    if len(args) != 2:
        raise ValueError("usage: /set <name> <on|off>")
    name = args[0].strip()
    word = args[1].strip().lower()
    if not name:
        raise ValueError("component name is empty")
    if word not in ("on", "off"):
        raise ValueError("second argument must be on or off")
    return name, word == "on"


def parse_alert_command_args(args: list[str]) -> bool:
    if len(args) != 1:
        raise ValueError("usage: /alert <on|off>")
    word = args[0].strip().lower()
    if word not in ("on", "off"):
        raise ValueError("argument must be on or off")
    return word == "on"


def rpc_enqueue_set(name: str, on: bool) -> dict:
    return {
        "function": "enqueue",
        "kwargs": {"function": "set_output", "kwargs": {"name": name, "on": on}},
    }


def rpc_enqueue_alert(on: bool) -> dict:
    return {
        "function": "enqueue",
        "kwargs": {"function": "alert", "kwargs": {"name": ALERT_COMPONENT, "on": on}},
    }


def format_brain_reply(body: dict) -> str:
    if body.get("status") == "error":
        return f"Erreur: {body.get('kwargs', {}).get('detail', body)}"

    fn = body.get("function")
    kw = body.get("kwargs") or {}

    if fn == "pong":
        return "pong"

    if fn == "status":
        q = kw.get("queue_size")
        comp = kw.get("components") or {}
        comp_bits = ", ".join(f"{k}={'on' if v else 'off'}" for k, v in sorted(comp.items())) or "aucun"
        w = kw.get("weather") or {}
        weather_ready = w.get("ready")
        hist = (w.get("history") or {}).get("readings", "?")
        return (
            f"file={q} états: {comp_bits}\n"
            f"météo prêt={weather_ready} lectures={hist}"
        )

    if fn == "predict_night":
        if kw.get("status") == "ok":
            return (
                f"nuit {kw.get('cycle_date')}: "
                f"T≈{kw.get('temperature_night_c')} °C, "
                f"RH≈{kw.get('humidity_night_pct')} %"
            )
        missing = kw.get("missing") or []
        preview = ", ".join(missing[:5])
        if len(missing) > 5:
            preview += ", …"
        return f"prévision pas prête ({kw.get('cycle_date')}): {preview or 'données insuffisantes'}"

    if fn == "enqueue":
        return f"ordre en file id={kw.get('id')} (appliqué au prochain tick de la carte)"

    return f"ok: {fn} {kw}"


async def _run_brain(brain: Brain, function: str, kwargs: dict | None = None) -> dict:
    return await asyncio.to_thread(brain.handle, function, kwargs or {})


def deny_access() -> str:
    return "Accès refusé."


def _allowed(chat_id: int | None, allowed_ids: frozenset[int]) -> bool:
    return chat_id is not None and chat_id in allowed_ids


def make_wrapped(
    allowed_ids: frozenset[int],
    inner: Callable[[Update, ContextTypes.DEFAULT_TYPE], Coroutine[None, None, None]],
) -> Callable[[Update, ContextTypes.DEFAULT_TYPE], Coroutine[None, None, None]]:
    async def wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.effective_chat is None or not _allowed(update.effective_chat.id, allowed_ids):
            if update.effective_message:
                await update.effective_message.reply_text(deny_access())
            return
        await inner(update, context)

    return wrapped


def register_handlers(app, brain: Brain, allowed_ids: frozenset[int]) -> None:
    from telegram.ext import CommandHandler

    async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        text = (
            "Commandes:\n"
            "/ping — test\n"
            "/status — file, états connus, météo\n"
            "/predict — prévision nuit\n"
            "/set <nom> <on|off> — file un ordre pour la carte\n"
            "/alert <on|off> — alarme (composant alarme)\n"
            "\nLes ordres ne partent qu’après un tick de la carte avec les mêmes noms dans `components`."
        )
        await update.effective_message.reply_text(text)

    async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        body = await _run_brain(brain, "ping")
        await update.effective_message.reply_text(format_brain_reply(body))

    async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        body = await _run_brain(brain, "status")
        await update.effective_message.reply_text(format_brain_reply(body))

    async def predict_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        body = await _run_brain(brain, "predict_night")
        await update.effective_message.reply_text(format_brain_reply(body))

    async def set_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            name, on = parse_set_command_args(list(context.args or []))
        except ValueError as exc:
            await update.effective_message.reply_text(str(exc))
            return
        body = await _run_brain(brain, **rpc_enqueue_set(name, on))
        await update.effective_message.reply_text(format_brain_reply(body))

    async def alert_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            on = parse_alert_command_args(list(context.args or []))
        except ValueError as exc:
            await update.effective_message.reply_text(str(exc))
            return
        payload = rpc_enqueue_alert(on)
        body = await _run_brain(brain, payload["function"], payload["kwargs"])
        await update.effective_message.reply_text(format_brain_reply(body))

    app.add_handler(CommandHandler("help", make_wrapped(allowed_ids, help_cmd)))
    app.add_handler(CommandHandler("start", make_wrapped(allowed_ids, help_cmd)))
    app.add_handler(CommandHandler("ping", make_wrapped(allowed_ids, ping_cmd)))
    app.add_handler(CommandHandler("status", make_wrapped(allowed_ids, status_cmd)))
    app.add_handler(CommandHandler("predict", make_wrapped(allowed_ids, predict_cmd)))
    app.add_handler(CommandHandler("set", make_wrapped(allowed_ids, set_cmd)))
    app.add_handler(CommandHandler("alert", make_wrapped(allowed_ids, alert_cmd)))
