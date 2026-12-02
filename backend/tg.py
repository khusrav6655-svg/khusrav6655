"""Тонкая обёртка над Telegram Bot API (без сторонних библиотек)."""
import json
import os
import re
import threading

import requests

_lock = threading.Lock()
_cache = {"username": None}


def token():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def enabled():
    return bool(token())


def api_base():
    return os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")


def call(method, timeout=15, **params):
    """Вызов метода Bot API. Возвращает result или бросает RuntimeError."""
    if not enabled():
        raise RuntimeError("Telegram-бот не настроен (нет TELEGRAM_BOT_TOKEN)")
    if "poll" in params:  # длительность ожидания у Telegram (не путать с таймаутом соединения)
        params["timeout"] = params.pop("poll")
    url = "%s/bot%s/%s" % (api_base(), token(), method)
    try:
        r = requests.post(url, json=params, timeout=timeout)
        data = r.json()
    except Exception as e:  # сеть, не-JSON и т.п.; токен в сообщение не попадает
        raise RuntimeError("Ошибка связи с Telegram: %s" % type(e).__name__)
    if not data.get("ok"):
        raise RuntimeError("Telegram: %s" % data.get("description", "ошибка"))
    return data.get("result")


def send_message(chat_id, text, reply_markup=None, **extra):
    params = {"chat_id": chat_id, "text": text[:4000]}
    if reply_markup is not None:
        params["reply_markup"] = reply_markup
    params.update(extra)
    return call("sendMessage", **params)


def safe_send(chat_id, text, reply_markup=None):
    """Отправка, которая никогда не бросает исключение. True/False."""
    if not chat_id or not enabled():
        return False
    try:
        send_message(chat_id, text, reply_markup)
        return True
    except Exception:
        return False


def bot_username():
    env = os.environ.get("BOT_USERNAME", "").strip().lstrip("@")
    if env:
        return env
    with _lock:
        if _cache["username"] is None and enabled():
            try:
                _cache["username"] = call("getMe", timeout=8).get("username") or ""
            except Exception:
                return ""
        return _cache["username"] or ""


def reset_cache():
    with _lock:
        _cache["username"] = None
