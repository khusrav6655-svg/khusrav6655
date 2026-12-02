"""Резервные копии базы: ручные, автоматические и восстановление."""
import os
import sqlite3
import tempfile
import threading
import time

import db


def backup_dir():
    d = os.environ.get("BACKUP_DIR") or os.path.join(os.path.dirname(db.db_path()), "backups")
    os.makedirs(d, exist_ok=True)
    return d


def make_backup(prefix="auto"):
    """Целостная копия работающей базы (через sqlite backup API). Возвращает путь."""
    name = "%s_%s.db" % (prefix, time.strftime("%Y%m%d_%H%M%S"))
    path = os.path.join(backup_dir(), name)
    src = db.connect()
    try:
        dst = sqlite3.connect(path)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    prune()
    return path


def prune():
    keep = max(1, int(os.environ.get("BACKUP_KEEP") or 14))
    files = sorted((f for f in os.listdir(backup_dir()) if f.startswith("auto_") and f.endswith(".db")), reverse=True)
    for f in files[keep:]:
        try:
            os.remove(os.path.join(backup_dir(), f))
        except OSError:
            pass


def list_backups():
    out = []
    for f in sorted(os.listdir(backup_dir()), reverse=True):
        if f.endswith(".db"):
            p = os.path.join(backup_dir(), f)
            out.append({"name": f, "size": os.path.getsize(p), "ts": int(os.path.getmtime(p))})
    return out


REQUIRED = ("products", "staff", "branches", "branch_stock", "sales", "settings")


def check_file(path):
    """Проверяет, что файл — рабочая копия MIRON (целая база с нужными таблицами). Возвращает текст ошибки или None."""
    try:
        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                return "Файл повреждён"
            have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return "Это не файл резервной копии"
    missing = [t for t in REQUIRED if t not in have]
    return ("В файле нет данных магазина (не хватает таблиц: %s)" % ", ".join(missing)) if missing else None


def restore(path):
    """Заменяет содержимое базы копией. Перед этим делает страховочную копию текущей базы."""
    safety = make_backup("before_restore")
    src = sqlite3.connect(path)
    dst = db.connect()
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    db.init_db()
    return os.path.basename(safety)


def start_auto(interval_h=None):
    """Фоновая автокопия раз в сутки (BACKUP_HOURS)."""
    hours = float(interval_h or os.environ.get("BACKUP_HOURS") or 24)
    if hours <= 0:
        return None

    def loop():
        time.sleep(60)
        while True:
            try:
                make_backup("auto")
            except Exception as e:  # копия не должна ронять магазин
                print("Автокопия не удалась:", e)
            time.sleep(hours * 3600)
    t = threading.Thread(target=loop, daemon=True, name="backup")
    t.start()
    return t
