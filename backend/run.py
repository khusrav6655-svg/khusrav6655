"""Запуск магазина: сайт + Telegram-бот в одном процессе."""
import os
import socket
import threading

from env import load_env

load_env()

import db  # noqa: E402
import tg  # noqa: E402
from app import get_app  # noqa: E402


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main():
    db.init_db()
    app = get_app()
    import backup
    backup.start_auto()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    con = db.connect()
    has_admin = con.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
    con.close()
    print("=" * 60)
    print(" MironShop запущен")
    print("  На этом компьютере:   http://localhost:%d" % port)
    if host in ("0.0.0.0", ""):
        print("  С телефона (Wi-Fi):   http://%s:%d" % (lan_ip(), port))
    print("  Админ-панель:         /admin")
    if not has_admin:
        print("  ВНИМАНИЕ: владелец не создан. Выполните: python backend/manage.py init")
    print("  Telegram-бот:         %s" % ("включён" if tg.enabled() else "выключен (нет TELEGRAM_BOT_TOKEN в .env)"))
    print("  ИИ-помощник:          %s" % ("включён" if os.environ.get("ANTHROPIC_API_KEY") and tg.enabled() else "выключен"))
    print("=" * 60)
    if tg.enabled() and os.environ.get("BOT_IN_PROCESS", "1") != "0":
        try:
            import bot
            threading.Thread(target=bot.run_forever, name="telegram-bot", daemon=True).start()
        except Exception as e:  # бот не должен ронять сайт
            print("Бот не запущен: %s" % e)
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=8)
    except ImportError:
        app.run(host=host, port=port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
