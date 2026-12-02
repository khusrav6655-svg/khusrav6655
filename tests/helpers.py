import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, os.path.join(ROOT, "tests"))


def fresh_env(tg_url=None, token="123:TEST", extra=None):
    """Чистая временная база и настройки для теста. Возвращает папку, которую надо удалить после теста."""
    d = tempfile.mkdtemp(prefix="msTest")
    os.environ["DB_PATH"] = os.path.join(d, "data", "t.db")
    os.environ["UPLOAD_DIR"] = os.path.join(d, "uploads")
    os.environ["RATE_LIMIT"] = "0"
    os.environ["NOTIFY_SYNC"] = "1"
    os.environ["SECRET_KEY"] = "test-secret"
    if token:
        os.environ["TELEGRAM_BOT_TOKEN"] = token
    else:
        os.environ.pop("TELEGRAM_BOT_TOKEN", None)
    if tg_url:
        os.environ["TELEGRAM_API_BASE"] = tg_url
    for k, v in (extra or {}).items():
        os.environ[k] = v
    import tg
    tg.reset_cache()
    return d


def cleanup(d):
    shutil.rmtree(d, ignore_errors=True)
