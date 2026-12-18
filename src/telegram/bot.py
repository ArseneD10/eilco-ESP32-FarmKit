from __future__ import annotations

import asyncio
import contextlib
import logging

from telegram import BotCommand
from telegram.ext import Application

from src.brain.service import Brain
from src.telegram.handlers import AlertMonitor, register_handlers

logger = logging.getLogger(__name__)

BOT_COMMANDS = [
    BotCommand("menu", "Panneau de contrôle interactif"),
    BotCommand("capteurs", "Valeurs capteurs & modes AUTO/MANUEL"),
    BotCommand("pompe", "Pompe <on|off|auto>"),
    BotCommand("led", "LED <on|off|auto>"),
    BotCommand("vent", "Ventilateur <on|off|auto>"),
    BotCommand("porte", "Porte <ouvrir|fermer|auto>"),
    BotCommand("alarme", "Alarme <on|off|auto>"),
    BotCommand("auto", "Repasser en automatique [composant]"),
    BotCommand("stop", "Arrêt d'urgence de tous les actionneurs"),
    BotCommand("arm", "Armer la détection PIR"),
    BotCommand("disarm", "Désarmer la détection PIR"),
    BotCommand("pir", "Mode PIR <nuit|toujours>"),
    BotCommand("ack", "Acquitter alarmes et cooldowns"),
    BotCommand("predict", "Prévision météo nocturne"),
    BotCommand("report", "Rapport complet ferme + météo"),
    BotCommand("queue", "Voir ou vider la file d'ordres"),
    BotCommand("csv", "Télécharger un fichier CSV"),
    BotCommand("status", "Résumé rapide"),
    BotCommand("help", "Liste des commandes"),
]


async def alert_watcher_loop(
    app: Application,
    brain: Brain,
    allowed_chat_ids: frozenset[int],
    monitor: AlertMonitor,
    interval_s: float = 3.0,
) -> None:
    while True:
        try:
            body = await asyncio.to_thread(brain.handle, "status", {})
            kw = body.get("kwargs") or {}
            alerts = monitor.check(
                kw.get("components") or {},
                kw.get("telemetry") or {},
            )
            for msg in alerts:
                for chat_id in allowed_chat_ids:
                    try:
                        await app.bot.send_message(chat_id=chat_id, text=msg)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Failed to push alert to %s: %s", chat_id, exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Alert watcher tick failed: %s", exc)
        await asyncio.sleep(interval_s)


def build_application(
    token: str,
    brain: Brain,
    allowed_chat_ids: frozenset[int],
    *,
    alert_interval_s: float = 3.0,
) -> Application:
    monitor = AlertMonitor()

    async def post_init(application: Application) -> None:
        try:
            await application.bot.set_my_commands(BOT_COMMANDS)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not register Telegram bot commands: %s", exc)
        application.bot_data["alert_task"] = asyncio.create_task(
            alert_watcher_loop(
                application,
                brain,
                allowed_chat_ids,
                monitor,
                interval_s=alert_interval_s,
            )
        )

    async def post_shutdown(application: Application) -> None:
        task = application.bot_data.pop("alert_task", None)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = (
        Application.builder()
        .token(token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    register_handlers(app, brain, allowed_chat_ids)
    return app
