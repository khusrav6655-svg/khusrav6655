"""Telegram-бот MironShop: привязка владельца (уведомления о заказах), заказы, ИИ-помощник.

Работает через long polling (getUpdates), поэтому белый IP и домен не нужны.
"""
import logging
import os
import threading
import time

import ai
import db
import services as sv
import tg

log = logging.getLogger("mironshop.bot")

HELP = ("Я помощник магазина MironShop.\n"
        "• Напишите, что ищете (например: «автомат 16А»), — подскажу цену и наличие.\n"
        "• Могу оформить заказ прямо здесь.\n"
        "/orders — мои заказы\n/reset — начать разговор заново\n\n"
        "Ман ёрдамчии мағозаи MironShop ҳастам. Нависед, ки чӣ меҷӯед — нарх ва мавҷудиятро мегӯям.")
NO_KB = {"remove_keyboard": True}


def _con():
    return db.connect()


def _on_start(con, chat_id, arg, user):
    arg = (arg or "").strip()
    if arg.startswith("owner_"):
        if sv.owner_pair_consume(con, arg[6:], chat_id):
            tg.safe_send(chat_id, "✅ Готово! Уведомления о новых заказах будут приходить сюда.", NO_KB)
        else:
            tg.safe_send(chat_id, "Ссылка привязки устарела. Создайте новую в панели владельца (Настройки).", NO_KB)
        return
    if arg:
        tg.safe_send(chat_id, "Регистрация теперь на сайте — по электронной почте. Этот бот помогает с товарами и заказами.", NO_KB)
        return
    tg.safe_send(chat_id, "Здравствуйте! Салом!\n\n" + HELP, NO_KB)


def _orders(con, chat_id):
    u = con.execute("SELECT id FROM users WHERE tg_chat_id=?", (str(chat_id),)).fetchone()
    if not u:
        tg.safe_send(chat_id, "Заказы видны, если вы оформляли их через бота или привязали Telegram.")
        return
    ids = [r["id"] for r in con.execute("SELECT id FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 5", (u["id"],))]
    if not ids:
        tg.safe_send(chat_id, "Заказов пока нет.")
        return
    cur = sv.settings(con).get("currency_ru", "сомони")
    lines = []
    for i in ids:
        o = sv.get_order(con, i)
        lines.append("№%s — %s — %s %s" % (o["number"], sv.STATUS_RU[o["status"]], o["total"], cur))
    tg.safe_send(chat_id, "Ваши последние заказы:\n" + "\n".join(lines))


def _fallback(con, chat_id, text):
    """Ответ без ИИ: поиск по каталогу."""
    found = sv.search_products(con, text, 5)
    st = sv.settings(con)
    if not found:
        tg.safe_send(chat_id, "Не нашёл такого товара. Позвоните нам: %s" % st.get("phone", ""))
        return
    cur = st.get("currency_ru", "сомони")
    lines = ["%s — %s %s (%s)" % (p["name"], p["price"], cur, "в наличии" if p["stock"] > 0 else "нет в наличии") for p in found]
    tg.safe_send(chat_id, "Нашёл:\n" + "\n".join(lines) + "\n\nЗаказать: %s" % st.get("phone", ""))


def handle_update(update):
    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    if chat.get("type") != "private" or not chat.get("id"):
        return
    chat_id, user = chat["id"], msg.get("from") or {}
    text = (msg.get("text") or "").strip()
    con = _con()
    try:
        if not text:
            return
        if text.startswith("/start"):
            return _on_start(con, chat_id, text[6:], user)
        if text in ("/help", "/помощь"):
            return tg.safe_send(chat_id, HELP)
        if text.startswith("/erp"):
            hosts = [h.strip() for h in os.environ.get("ERP_HOST", "").split(",") if h.strip()]
            url = os.environ.get("ERP_URL", "").strip() or ("https://" + hosts[0] if hosts else "")
            return tg.safe_send(chat_id, ("Вход в MIRON ERP (учёт магазинов и складов): " + url) if url else "Адрес ERP ещё не настроен. Владельцу: добавьте переменную ERP_URL (или ERP_HOST) в Railway.")
        if text.startswith("/orders"):
            return _orders(con, chat_id)
        if text.startswith("/reset"):
            ai.clear_history(con, chat_id)
            return tg.safe_send(chat_id, "Хорошо, начнём заново.")
        if text.startswith("/"):
            return tg.safe_send(chat_id, HELP)
        if ai.enabled():
            try:
                tg.call("sendChatAction", chat_id=chat_id, action="typing")
            except Exception:
                pass
            try:
                return tg.safe_send(chat_id, ai.chat(con, chat_id, text[:1500], user) or ai.POLITE_ERROR)
            except ai.AIError:
                return _fallback(con, chat_id, text)
        _fallback(con, chat_id, text)
    except Exception as e:  # один плохой апдейт не должен остановить бота
        log.warning("update failed: %s", type(e).__name__)
        tg.safe_send(chat_id, "Что-то пошло не так. Попробуйте ещё раз.")
    finally:
        con.close()


def run_forever(stop_event=None):
    stop = stop_event or threading.Event()
    offset, delay = 0, 1
    try:
        tg.call("setMyCommands", commands=[{"command": "orders", "description": "Мои заказы"},
                                           {"command": "reset", "description": "Начать заново"},
                                           {"command": "help", "description": "Помощь"}])
    except Exception:
        pass
    while not stop.is_set():
        try:
            poll = int(os.environ.get("POLL_TIMEOUT", "25"))
            updates = tg.call("getUpdates", timeout=poll + 10, offset=offset, poll=poll)
            delay = 1
            for u in updates or []:
                offset = max(offset, u["update_id"] + 1)
                handle_update(u)
        except Exception as e:
            log.warning("polling error: %s", e)
            stop.wait(delay)
            delay = min(delay * 2, 30)
