from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Callable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from src.brain.service import Brain
from src.config import ALERT_COMPONENT

if TYPE_CHECKING:
    from collections.abc import Coroutine

ACTUATOR_ALIASES = {
    "pompe": "pompe",
    "led": "led",
    "vent": "ventilateur",
    "ventilateur": "ventilateur",
    "porte": "porte",
    "alarme": "alarme",
}


# ---------------------------------------------------------------------------
# Parsers d'arguments & constructeurs de requêtes RPC
# ---------------------------------------------------------------------------

def parse_set_command_args(args: list[str]) -> tuple[str, bool]:
    if len(args) != 2:
        raise ValueError("usage: /set <name> <on|off>")
    name = args[0].strip().lower()
    word = args[1].strip().lower()
    if not name:
        raise ValueError("component name is empty")
    if word not in ("on", "off"):
        raise ValueError("second argument must be on or off")
    return ACTUATOR_ALIASES.get(name, name), word == "on"


def parse_alert_command_args(args: list[str]) -> bool:
    if len(args) != 1:
        raise ValueError("usage: /alert <on|off>")
    word = args[0].strip().lower()
    if word not in ("on", "off"):
        raise ValueError("argument must be on or off")
    return word == "on"


def parse_actuator_mode_args(args: list[str], *, allow_door_aliases: bool = False) -> str:
    if len(args) != 1:
        hint = "<ouvrir|fermer|auto>" if allow_door_aliases else "<on|off|auto>"
        raise ValueError(f"usage: {hint}")
    word = args[0].strip().lower()
    if word in ("on", "off", "auto"):
        return word
    if allow_door_aliases:
        if word in ("ouvrir", "open"):
            return "on"
        if word in ("fermer", "close"):
            return "off"
    hint = "<ouvrir|fermer|auto>" if allow_door_aliases else "<on|off|auto>"
    raise ValueError(f"argument invalide '{word}', attendu : {hint}")


def parse_pir_mode_args(args: list[str]) -> str:
    if len(args) != 1:
        raise ValueError("usage: /pir <nuit|toujours>")
    word = args[0].strip().lower()
    if word in ("nuit", "night"):
        return "pir_night"
    if word in ("toujours", "always", "24h", "jour"):
        return "pir_always"
    raise ValueError("usage: /pir <nuit|toujours>")


def parse_auto_command_args(args: list[str]) -> str:
    if len(args) == 0:
        return "all"
    if len(args) != 1:
        raise ValueError("usage: /auto [pompe|led|ventilateur|porte|alarme|all]")
    word = args[0].strip().lower()
    if word in ("all", "tout", "tous"):
        return "all"
    if word in ACTUATOR_ALIASES:
        return ACTUATOR_ALIASES[word]
    raise ValueError("composant inconnu : utilisez pompe, led, ventilateur, porte, alarme ou all")


def parse_csv_command_args(args: list[str]) -> str:
    if len(args) == 0:
        return "telemetry"
    if len(args) != 1:
        raise ValueError("usage: /csv [telemetry|events|weather|orders|components]")
    word = args[0].strip().lower()
    if word in ("telemetry", "events", "weather", "orders", "components"):
        return word
    raise ValueError("dataset inconnu : telemetry, events, weather, orders ou components")


def rpc_enqueue_set(name: str, on: bool) -> dict:
    return {
        "function": "enqueue",
        "kwargs": {"function": "set_output", "kwargs": {"name": name, "on": on}},
    }


def rpc_enqueue_manual_set(name: str, on: bool) -> dict:
    return {
        "function": "enqueue",
        "kwargs": {
            "function": "set_output",
            "kwargs": {"name": name, "on": on, "force": True},
        },
    }


def rpc_enqueue_alert(on: bool) -> dict:
    return {
        "function": "enqueue",
        "kwargs": {"function": "alert", "kwargs": {"name": ALERT_COMPONENT, "on": on}},
    }


def rpc_enqueue_mode(name: str, mode: str = "auto") -> dict:
    return {
        "function": "enqueue",
        "kwargs": {"function": "set_mode", "kwargs": {"name": name, "mode": mode}},
    }


def rpc_enqueue_system(action: str) -> dict:
    return {
        "function": "enqueue",
        "kwargs": {"function": "system", "kwargs": {"action": action}},
    }


def rpc_clear_queue() -> dict:
    return {"function": "clear_queue", "kwargs": {}}


def parse_callback_data(data: str) -> tuple[str, ...]:
    parts = data.split(":")
    kind = parts[0] if parts else ""
    if kind == "out" and len(parts) == 3 and parts[1] in ACTUATOR_ALIASES.values() and parts[2] in ("on", "off"):
        return ("out", parts[1], parts[2])
    if kind == "mode" and len(parts) == 3 and (parts[1] == "all" or parts[1] in ACTUATOR_ALIASES.values()) and parts[2] == "auto":
        return ("mode", parts[1], "auto")
    if kind == "sys" and len(parts) == 2 and parts[1] in ("arm", "disarm", "ack", "pir_night", "pir_always", "stop_all"):
        return ("sys", parts[1])
    if kind == "view" and len(parts) == 2 and parts[1] in ("sensors", "refresh", "report"):
        return ("view", parts[1])
    raise ValueError(f"callback invalide: {data}")


# ---------------------------------------------------------------------------
# Formatage des réponses & menu interactif
# ---------------------------------------------------------------------------

def format_brain_reply(body: dict) -> str:
    if body.get("status") == "error":
        detail = str((body.get("kwargs") or {}).get("detail", body))
        if "unknown component" in detail:
            return (
                f"Erreur: {detail} — attendez le 1er tick de la carte ESP32 "
                "pour enregistrer ses composants."
            )
        return f"Erreur: {detail}"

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

    if fn == "clear_queue":
        return f"File d'ordres vidée ({kw.get('cleared', 0)} ordre(s) supprimé(s))."

    return f"ok: {fn} {kw}"


def _mode_tag(telemetry: dict, name: str) -> str:
    if name == "alarme":
        return "ARMÉE" if telemetry.get("alarm_armed", True) else "DÉSARMÉE"
    return "MANUEL" if telemetry.get(f"manual_{name}") else "AUTO"


def format_sensors_reply(status_body: dict) -> str:
    kw = status_body.get("kwargs") or {}
    comp = kw.get("components") or {}
    tel = kw.get("telemetry") or {}
    tel_at = kw.get("telemetry_at") or "aucune réception"

    lines = ["📊 Capteurs & État Ferme KS0567"]
    if not tel and not comp:
        lines.append("Aucune télémétrie reçue de l'ESP32 pour l'instant.")
        return "\n".join(lines)

    temp = tel.get("temperature_c")
    hum = tel.get("humidity_pct")
    if temp is not None and hum is not None:
        lines.append(f"🌡️ Air : {temp:.1f} °C | HR : {hum:.0f} %")
    else:
        lines.append("🌡️ Air : DHT11 indisponible")

    if "soil_humidity_pct" in tel:
        lines.append(f"🌱 Sol : {tel['soil_humidity_pct']:.0f} %")
    if "water_level_pct" in tel:
        warn = " ⚠️ RÉSERVOIR BAS (<20%)" if tel.get("water_low") else ""
        lines.append(f"💧 Eau : {tel['water_level_pct']:.0f} %{warn}")
    if "light_raw" in tel:
        mode_lum = "Nuit 🌙" if tel.get("night_mode") else "Jour ☀️"
        lines.append(f"💡 Lumière : {tel['light_raw']} ({mode_lum})")
    if "raining" in tel:
        pluie = "Oui 🌧️" if tel.get("raining") else "Non"
        lines.append(f"🌧️ Pluie : {pluie} (raw={tel.get('rain_raw', '?')})")
    if "distance_cm" in tel:
        d = tel["distance_cm"]
        dist_txt = f"{d} cm" if d >= 0 else "hors portée"
        lines.append(f"📏 Mangeoire : {dist_txt}")
    if "pir_motion" in tel:
        pir_scope = "Nuit seule" if tel.get("pir_only_at_night", True) else "24h/24"
        pir_state = "Mouvement !" if tel.get("pir_motion") else "Calme"
        lines.append(f"👁️ PIR ({pir_scope}) : {pir_state}")

    flags = []
    if tel.get("pump_cooldown"):
        flags.append("Cooldown pompe 60s")
    if tel.get("temp_anomaly"):
        flags.append("Anomalie T°")
    if "irrigation_count" in tel:
        flags.append(f"Arrosages: {tel['irrigation_count']}")
    if flags:
        lines.append("ℹ️ " + " | ".join(flags))

    lines.append("")
    lines.append("⚙️ Actionneurs :")
    for name in ("pompe", "led", "ventilateur", "porte", "alarme"):
        if name in comp:
            if name == "porte":
                state_txt = "OUVERTE" if comp[name] else "FERMÉE"
            else:
                state_txt = "ON" if comp[name] else "OFF"
            lines.append(f"• {name} : {state_txt} [{_mode_tag(tel, name)}]")

    lines.append(f"\n📥 File : {kw.get('queue_size', 0)} | Dernier tick : {tel_at}")
    return "\n".join(lines)


def format_queue_reply(status_body: dict) -> str:
    kw = status_body.get("kwargs") or {}
    orders = kw.get("pending_orders") or []
    if not orders:
        return "📥 File d'ordres vide (0 ordre en attente)."
    lines = [f"📥 File d'ordres ({len(orders)} en attente) :"]
    for item in orders:
        lines.append(f"• #{item['id']} `{item['function']}` {item['kwargs']}")
    return "\n".join(lines)


def format_report_reply(status_body: dict, predict_body: dict) -> str:
    parts = [format_sensors_reply(status_body), "", "🌙 Prévision météo : " + format_brain_reply(predict_body)]
    q_txt = format_queue_reply(status_body)
    parts.extend(["", q_txt])
    return "\n".join(parts)


def format_menu_text(status_body: dict, feedback: str | None = None) -> str:
    kw = status_body.get("kwargs") or {}
    comp = kw.get("components") or {}
    tel = kw.get("telemetry") or {}

    air = (
        f"{tel['temperature_c']:.1f}°C / {tel['humidity_pct']:.0f}%"
        if "temperature_c" in tel and "humidity_pct" in tel
        else "N/A"
    )
    sol = f"{tel['soil_humidity_pct']:.0f}%" if "soil_humidity_pct" in tel else "—"
    eau = f"{tel['water_level_pct']:.0f}%" if "water_level_pct" in tel else "—"
    lum = "🌙 Nuit" if tel.get("night_mode") else "☀️ Jour"
    if "light_raw" not in tel:
        lum = "—"

    lines = [
        "🌾 **Panneau de contrôle Smart Farm KS0567**",
        f"Air: {air} | Sol: {sol} | Eau: {eau} | {lum}",
    ]
    if tel.get("water_low"):
        lines.append("⚠️ **RÉSERVOIR BAS (< 20 %)** — pompe verrouillée par sécurité")
    if tel.get("pump_cooldown"):
        lines.append("⏳ **Cooldown pompe 60 s actif**")
    if tel.get("temp_anomaly"):
        lines.append("🌡️ **Anomalie thermique détectée**")

    if comp:
        chips = []
        for n in ("pompe", "led", "ventilateur", "porte", "alarme"):
            if n in comp:
                val = ("OUV" if comp[n] else "FER") if n == "porte" else ("ON" if comp[n] else "OFF")
                chips.append(f"{n}={val}({_mode_tag(tel, n)[0]})")
        lines.append("États: " + " | ".join(chips))
    else:
        lines.append("États: en attente du 1er tick ESP32…")

    lines.append(f"File d'ordres: {kw.get('queue_size', 0)}")
    if feedback:
        lines.append(f"\n✅ {feedback}")
    return "\n".join(lines)


def build_control_menu_keyboard(status_body: dict) -> InlineKeyboardMarkup:
    kw = status_body.get("kwargs") or {}
    comp = kw.get("components") or {}
    tel = kw.get("telemetry") or {}

    def _btn_on(label: str, name: str) -> str:
        return f"{label} •" if comp.get(name) is True else label

    def _btn_off(label: str, name: str) -> str:
        return f"{label} •" if comp.get(name) is False else label

    def _btn_auto(name: str) -> str:
        is_manual = bool(tel.get(f"manual_{name}", False))
        return "🔄 Auto" if is_manual else "🔄 Auto ✓"

    armed = bool(tel.get("alarm_armed", True))
    pir_night = bool(tel.get("pir_only_at_night", True))

    keyboard = [
        [
            InlineKeyboardButton(_btn_on("💧 Pompe ON", "pompe"), callback_data="out:pompe:on"),
            InlineKeyboardButton(_btn_off("💧 Pompe OFF", "pompe"), callback_data="out:pompe:off"),
            InlineKeyboardButton(_btn_auto("pompe"), callback_data="mode:pompe:auto"),
        ],
        [
            InlineKeyboardButton(_btn_on("💡 LED ON", "led"), callback_data="out:led:on"),
            InlineKeyboardButton(_btn_off("💡 LED OFF", "led"), callback_data="out:led:off"),
            InlineKeyboardButton(_btn_auto("led"), callback_data="mode:led:auto"),
        ],
        [
            InlineKeyboardButton(_btn_on("🌀 Vent ON", "ventilateur"), callback_data="out:ventilateur:on"),
            InlineKeyboardButton(_btn_off("🌀 Vent OFF", "ventilateur"), callback_data="out:ventilateur:off"),
            InlineKeyboardButton(_btn_auto("ventilateur"), callback_data="mode:ventilateur:auto"),
        ],
        [
            InlineKeyboardButton(_btn_on("🚪 Ouvrir", "porte"), callback_data="out:porte:on"),
            InlineKeyboardButton(_btn_off("🚪 Fermer", "porte"), callback_data="out:porte:off"),
            InlineKeyboardButton(_btn_auto("porte"), callback_data="mode:porte:auto"),
        ],
        [
            InlineKeyboardButton(_btn_on("🚨 Alarme ON", "alarme"), callback_data="out:alarme:on"),
            InlineKeyboardButton(_btn_off("🔕 Couper", "alarme"), callback_data="out:alarme:off"),
            InlineKeyboardButton(
                "🛡️ Désarmer" if armed else "🛡️ Armer",
                callback_data="sys:disarm" if armed else "sys:arm",
            ),
        ],
        [
            InlineKeyboardButton("🤖 Tout AUTO", callback_data="mode:all:auto"),
            InlineKeyboardButton("🛑 Tout STOP", callback_data="sys:stop_all"),
            InlineKeyboardButton("🧹 ACK", callback_data="sys:ack"),
        ],
        [
            InlineKeyboardButton(
                "🌙 PIR: Nuit" if pir_night else "☀️ PIR: 24h",
                callback_data="sys:pir_always" if pir_night else "sys:pir_night",
            ),
            InlineKeyboardButton("📊 Capteurs", callback_data="view:sensors"),
            InlineKeyboardButton("🔄 Rafraîchir", callback_data="view:refresh"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


# ---------------------------------------------------------------------------
# Détecteur de transitions critiques pour notifications push Telegram
# ---------------------------------------------------------------------------

class AlertMonitor:
    def __init__(self, pir_cooldown_s: float = 60.0) -> None:
        self.pir_cooldown_s = pir_cooldown_s
        self._prev_water_low = False
        self._prev_alarm = False
        self._prev_temp_anomaly = False
        self._last_alarm_alert_s: float | None = None

    def check(self, components: dict[str, bool], telemetry: dict, now_s: float | None = None) -> list[str]:
        if not components and not telemetry:
            return []
        ts = time.monotonic() if now_s is None else now_s
        messages: list[str] = []

        water_low = bool(telemetry.get("water_low", False))
        if water_low and not self._prev_water_low:
            pct = telemetry.get("water_level_pct")
            pct_str = f" ({pct:.0f} %)" if isinstance(pct, (int, float)) else ""
            messages.append(
                f"🚨 ALERTE RÉSERVOIR BAS{pct_str} : niveau d'eau < 20 %. "
                "Pompe coupée par sécurité."
            )
        elif not water_low and self._prev_water_low:
            messages.append("✅ Niveau d'eau rétabli (réservoir suffisant).")
        self._prev_water_low = water_low

        alarm_on = bool(components.get("alarme", False))
        if alarm_on and not self._prev_alarm:
            if self._last_alarm_alert_s is None or (ts - self._last_alarm_alert_s) >= self.pir_cooldown_s:
                self._last_alarm_alert_s = ts
                lum = "nuit" if telemetry.get("night_mode") else "jour"
                messages.append(
                    f"🚨 ALERTE INTRUSION / ALARME ACTIVE ({lum}) ! "
                    "Utilisez /ack ou /alarme off pour couper."
                )
        elif not alarm_on and self._prev_alarm:
            messages.append("🔕 Alarme coupée / acquittée.")
        self._prev_alarm = alarm_on

        temp_anom = bool(telemetry.get("temp_anomaly", False))
        if temp_anom and not self._prev_temp_anomaly:
            temp = telemetry.get("temperature_c")
            t_str = f" ({temp:.1f} °C)" if isinstance(temp, (int, float)) else ""
            messages.append(f"🌡️ ALERTE TEMPÉRATURE ANORMALE{t_str} !")
        self._prev_temp_anomaly = temp_anom

        return messages


# ---------------------------------------------------------------------------
# Utilitaires d'accès et enregistrement des handlers python-telegram-bot
# ---------------------------------------------------------------------------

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
            if update.callback_query is not None:
                await update.callback_query.answer(deny_access(), show_alert=True)
            elif update.effective_message is not None:
                await update.effective_message.reply_text(deny_access())
            return
        await inner(update, context)

    return wrapped


def _csv_path_for_dataset(brain: Brain, dataset: str):
    mapping = {
        "telemetry": brain.store.telemetry_csv_path,
        "events": brain.store.events_csv_path,
        "orders": brain.store.orders_csv_path,
        "components": brain.store.components_csv_path,
        "weather": brain.weather.store.csv_path,
    }
    return mapping[dataset]


def register_handlers(app, brain: Brain, allowed_ids: frozenset[int]) -> None:
    from telegram.ext import CallbackQueryHandler, CommandHandler

    async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        text = (
            "🌾 **Commandes Smart Farm KS0567**\n\n"
            "**Interface & Supervision**\n"
            "/menu — Panneau interactif à boutons cliquables\n"
            "/capteurs — Valeurs temps réel + mode AUTO/MANUEL\n"
            "/status — Résumé rapide file, états et météo\n"
            "/predict — Prévision météo nocturne\n"
            "/report — Bilan complet (capteurs + prévision + file)\n"
            "/queue [clear] — Voir ou vider la file d'ordres\n"
            "/csv [telemetry|events|weather|orders|components] — Exporter un CSV\n\n"
            "**Contrôle manuel ou retour automatique**\n"
            "/pompe <on|off|auto>\n"
            "/led <on|off|auto>\n"
            "/vent <on|off|auto>\n"
            "/porte <ouvrir|fermer|auto>\n"
            "/alarme <on|off|auto> (ou /alert <on|off>)\n"
            "/set <nom> <on|off>\n"
            "/auto [composant] — Rendre la main au mode automatique\n"
            "/stop — Arrêt d'urgence manuel de tous les actionneurs\n\n"
            "**Sécurité & PIR**\n"
            "/arm — Armer la détection PIR\n"
            "/disarm — Désarmer la détection PIR\n"
            "/pir <nuit|toujours> — Surveillance nocturne ou 24h/24\n"
            "/ack — Acquitter alarmes et réinitialiser cooldowns"
        )
        await update.effective_message.reply_text(text)

    async def menu_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        status_body = await _run_brain(brain, "status")
        await update.effective_message.reply_text(
            format_menu_text(status_body),
            reply_markup=build_control_menu_keyboard(status_body),
        )

    async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        body = await _run_brain(brain, "ping")
        await update.effective_message.reply_text(format_brain_reply(body))

    async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        body = await _run_brain(brain, "status")
        await update.effective_message.reply_text(format_brain_reply(body))

    async def sensors_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        body = await _run_brain(brain, "status")
        await update.effective_message.reply_text(format_sensors_reply(body))

    async def predict_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        body = await _run_brain(brain, "predict_night")
        await update.effective_message.reply_text(format_brain_reply(body))

    async def report_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        status_body = await _run_brain(brain, "status")
        predict_body = await _run_brain(brain, "predict_night")
        await update.effective_message.reply_text(format_report_reply(status_body, predict_body))

    async def queue_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        args = [a.strip().lower() for a in (context.args or [])]
        if args == ["clear"]:
            body = await _run_brain(brain, **rpc_clear_queue())
            await update.effective_message.reply_text(format_brain_reply(body))
            return
        if args:
            await update.effective_message.reply_text("usage: /queue [clear]")
            return
        status_body = await _run_brain(brain, "status")
        await update.effective_message.reply_text(format_queue_reply(status_body))

    async def set_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            name, on = parse_set_command_args(list(context.args or []))
        except ValueError as exc:
            await update.effective_message.reply_text(str(exc))
            return
        body = await _run_brain(brain, **rpc_enqueue_manual_set(name, on))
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

    def make_actuator_cmd(component_name: str, *, allow_door_aliases: bool = False):
        async def cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            try:
                mode = parse_actuator_mode_args(
                    list(context.args or []), allow_door_aliases=allow_door_aliases
                )
            except ValueError as exc:
                await update.effective_message.reply_text(f"/{component_name} : {exc}")
                return
            if mode == "auto":
                payload = rpc_enqueue_mode(component_name, "auto")
            elif component_name == "alarme":
                payload = rpc_enqueue_manual_set("alarme", mode == "on")
            else:
                payload = rpc_enqueue_manual_set(component_name, mode == "on")
            body = await _run_brain(brain, payload["function"], payload["kwargs"])
            await update.effective_message.reply_text(format_brain_reply(body))

        return cmd

    async def auto_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            target = parse_auto_command_args(list(context.args or []))
        except ValueError as exc:
            await update.effective_message.reply_text(str(exc))
            return
        payload = rpc_enqueue_mode(target, "auto")
        body = await _run_brain(brain, payload["function"], payload["kwargs"])
        await update.effective_message.reply_text(format_brain_reply(body))

    async def pir_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            action = parse_pir_mode_args(list(context.args or []))
        except ValueError as exc:
            await update.effective_message.reply_text(str(exc))
            return
        payload = rpc_enqueue_system(action)
        body = await _run_brain(brain, payload["function"], payload["kwargs"])
        await update.effective_message.reply_text(format_brain_reply(body))

    def make_system_cmd(action: str, label: str):
        async def cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
            payload = rpc_enqueue_system(action)
            body = await _run_brain(brain, payload["function"], payload["kwargs"])
            if body.get("status") == "ok":
                await update.effective_message.reply_text(
                    f"{label} — {format_brain_reply(body)}"
                )
            else:
                await update.effective_message.reply_text(format_brain_reply(body))

        return cmd

    async def csv_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            dataset = parse_csv_command_args(list(context.args or []))
        except ValueError as exc:
            await update.effective_message.reply_text(str(exc))
            return
        path = _csv_path_for_dataset(brain, dataset)
        if not path.exists() or path.stat().st_size == 0:
            await update.effective_message.reply_text(f"Fichier {path.name} absent ou vide.")
            return
        with open(path, "rb") as f:
            await update.effective_message.reply_document(
                document=f,
                filename=path.name,
                caption=f"Export CSV ({dataset})",
            )

    async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None or query.data is None:
            return
        try:
            parsed = parse_callback_data(query.data)
        except ValueError:
            await query.answer("Action inconnue", show_alert=True)
            return

        feedback = "Mis à jour"
        if parsed[0] == "out":
            _, name, state = parsed
            body = await _run_brain(brain, **rpc_enqueue_manual_set(name, state == "on"))
            feedback = f"{name} -> {state.upper()} ({format_brain_reply(body)})"
        elif parsed[0] == "mode":
            _, name, _ = parsed
            body = await _run_brain(brain, **rpc_enqueue_mode(name, "auto"))
            feedback = f"{name} -> AUTO ({format_brain_reply(body)})"
        elif parsed[0] == "sys":
            _, action = parsed
            body = await _run_brain(brain, **rpc_enqueue_system(action))
            feedback = f"Système {action} ({format_brain_reply(body)})"
        elif parsed[0] == "view" and parsed[1] == "sensors":
            status_body = await _run_brain(brain, "status")
            await query.answer("Capteurs envoyés")
            if query.message is not None:
                await query.message.reply_text(format_sensors_reply(status_body))
            return
        elif parsed[0] == "view" and parsed[1] == "report":
            status_body = await _run_brain(brain, "status")
            predict_body = await _run_brain(brain, "predict_night")
            await query.answer("Rapport envoyé")
            if query.message is not None:
                await query.message.reply_text(format_report_reply(status_body, predict_body))
            return

        await query.answer(feedback[:190])
        status_body = await _run_brain(brain, "status")
        try:
            await query.edit_message_text(
                format_menu_text(status_body, feedback=feedback),
                reply_markup=build_control_menu_keyboard(status_body),
            )
        except BadRequest as exc:
            if "Message is not modified" not in str(exc):
                raise

    app.add_handler(CommandHandler("start", make_wrapped(allowed_ids, menu_cmd)))
    app.add_handler(CommandHandler("menu", make_wrapped(allowed_ids, menu_cmd)))
    app.add_handler(CommandHandler("help", make_wrapped(allowed_ids, help_cmd)))
    app.add_handler(CommandHandler("ping", make_wrapped(allowed_ids, ping_cmd)))
    app.add_handler(CommandHandler("status", make_wrapped(allowed_ids, status_cmd)))
    app.add_handler(CommandHandler("capteurs", make_wrapped(allowed_ids, sensors_cmd)))
    app.add_handler(CommandHandler("sensors", make_wrapped(allowed_ids, sensors_cmd)))
    app.add_handler(CommandHandler("predict", make_wrapped(allowed_ids, predict_cmd)))
    app.add_handler(CommandHandler("report", make_wrapped(allowed_ids, report_cmd)))
    app.add_handler(CommandHandler("queue", make_wrapped(allowed_ids, queue_cmd)))
    app.add_handler(CommandHandler("set", make_wrapped(allowed_ids, set_cmd)))
    app.add_handler(CommandHandler("alert", make_wrapped(allowed_ids, alert_cmd)))
    app.add_handler(CommandHandler("pompe", make_wrapped(allowed_ids, make_actuator_cmd("pompe"))))
    app.add_handler(CommandHandler("led", make_wrapped(allowed_ids, make_actuator_cmd("led"))))
    app.add_handler(CommandHandler("vent", make_wrapped(allowed_ids, make_actuator_cmd("ventilateur"))))
    app.add_handler(
        CommandHandler("ventilateur", make_wrapped(allowed_ids, make_actuator_cmd("ventilateur")))
    )
    app.add_handler(
        CommandHandler(
            "porte",
            make_wrapped(allowed_ids, make_actuator_cmd("porte", allow_door_aliases=True)),
        )
    )
    app.add_handler(CommandHandler("alarme", make_wrapped(allowed_ids, make_actuator_cmd("alarme"))))
    app.add_handler(CommandHandler("auto", make_wrapped(allowed_ids, auto_cmd)))
    app.add_handler(CommandHandler("pir", make_wrapped(allowed_ids, pir_cmd)))
    app.add_handler(CommandHandler("arm", make_wrapped(allowed_ids, make_system_cmd("arm", "Alarme armée"))))
    app.add_handler(
        CommandHandler("disarm", make_wrapped(allowed_ids, make_system_cmd("disarm", "Alarme désarmée")))
    )
    app.add_handler(CommandHandler("ack", make_wrapped(allowed_ids, make_system_cmd("ack", "Acquittement"))))
    app.add_handler(
        CommandHandler("stop", make_wrapped(allowed_ids, make_system_cmd("stop_all", "Arrêt d'urgence")))
    )
    app.add_handler(CommandHandler("csv", make_wrapped(allowed_ids, csv_cmd)))
    app.add_handler(CallbackQueryHandler(make_wrapped(allowed_ids, menu_callback)))
