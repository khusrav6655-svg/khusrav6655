"""Служебные команды MironShop.

  python backend/manage.py init            создать базу и владельца (спросит пароль)
  python backend/manage.py admin           создать владельца или сменить ему пароль
  python backend/manage.py demo            добавить демонстрационные товары
"""
import getpass
import json
import os
import sys

from env import load_env

load_env()

import db  # noqa: E402
import services as sv  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

DEFAULT_ADMIN = "sattorovamirjon"

# (категория, название, цена, старая цена, остаток, бренд, единица, метка, описание, характеристики)
DEMO = [
    ("Автоматические выключатели", "Автомат IEK 16А", 14, None, 120, "IEK", "шт.", "Хит", "Автоматический выключатель, 1 полюс, кривая C.", {"Номинальный ток": "16 А", "Полюсов": "1", "Отключающая способность": "4,5 кА"}),
    ("Автоматические выключатели", "Автомат IEK 25А", 16, None, 90, "IEK", "шт.", "", "Автоматический выключатель, 1 полюс, кривая C.", {"Номинальный ток": "25 А", "Полюсов": "1", "Отключающая способность": "4,5 кА"}),
    ("Автоматические выключатели", "Автомат IEK 32А", 18, 22, 60, "IEK", "шт.", "", "Автоматический выключатель, 1 полюс, кривая C.", {"Номинальный ток": "32 А", "Полюсов": "1", "Отключающая способность": "4,5 кА"}),
    ("Автоматические выключатели", "Автомат IEK 3P 40А", 65, None, 25, "IEK", "шт.", "Новинка", "Трёхполюсный автоматический выключатель.", {"Номинальный ток": "40 А", "Полюсов": "3"}),
    ("УЗО и дифавтоматы", "УЗО 40А 30мА", 95, None, 30, "IEK", "шт.", "", "Устройство защитного отключения.", {"Номинальный ток": "40 А", "Ток утечки": "30 мА"}),
    ("УЗО и дифавтоматы", "Дифавтомат 16А 30мА", 110, 130, 18, "IEK", "шт.", "", "Дифференциальный автомат.", {"Номинальный ток": "16 А", "Ток утечки": "30 мА"}),
    ("Контакторы и пускатели", "Контактор 25А 220В", 120, None, 15, "IEK", "шт.", "", "Модульный контактор.", {"Номинальный ток": "25 А", "Катушка": "220 В"}),
    ("Электрические кабели", "Кабель ВВГнг 3x2.5", 12, None, 500, "", "м", "Хит", "Медный силовой кабель, 3 жилы.", {"Сечение": "3×2,5 мм²", "Жила": "медь"}),
    ("Электрические кабели", "Кабель ВВГнг 3x1.5", 9, None, 400, "", "м", "", "Медный силовой кабель, 3 жилы.", {"Сечение": "3×1,5 мм²", "Жила": "медь"}),
    ("Освещение", "Лампа LED 12 Вт E27", 6, 8, 200, "", "шт.", "", "Светодиодная лампа, тёплый свет.", {"Мощность": "12 Вт", "Цоколь": "E27"}),
    ("Освещение", "Светильник потолочный LED", 45, None, 40, "", "шт.", "Новинка", "Светодиодный потолочный светильник.", {"Мощность": "24 Вт"}),
    ("Прожекторы", "Прожектор LED 50 Вт", 85, None, 35, "", "шт.", "", "Уличный светодиодный прожектор.", {"Мощность": "50 Вт", "Защита": "IP65"}),
    ("Стабилизаторы напряжения", "Стабилизатор 5 кВт", 950, None, 6, "", "шт.", "", "Релейный стабилизатор напряжения.", {"Мощность": "5 кВт"}),
    ("Электроинструменты", "Дрель аккумуляторная", 450, 520, 12, "", "шт.", "", "С двумя аккумуляторами и зарядным устройством.", {"Напряжение": "18 В"}),
    ("Инструмент", "Молоток 500 г", 25, None, 40, "", "шт.", "", "Слесарный молоток с деревянной ручкой.", {"Вес": "500 г"}),
    ("Инструмент", "Рулетка 5 м", 12, None, 80, "", "шт.", "", "Измерительная рулетка.", {"Длина": "5 м"}),
    ("Крепёж", "Саморезы 3.5x35 (1 кг)", 22, None, 60, "", "уп.", "", "Саморезы по дереву и гипсокартону.", {"Размер": "3,5×35 мм"}),
    ("Крепёж", "Дюбель-гвоздь 6x40 (100 шт.)", 15, None, 70, "", "уп.", "", "Быстрый монтаж.", {"Размер": "6×40 мм"}),
    ("Краски", "Краска белая 5 кг", 140, None, 20, "", "шт.", "", "Водоэмульсионная краска для стен и потолков.", {"Вес": "5 кг"}),
    ("Сантехника", "Смеситель для кухни", 180, 210, 10, "", "шт.", "", "Однорычажный смеситель.", {}),
    ("Хозтовары", "Ведро пластиковое 10 л", 14, None, 50, "", "шт.", "", "Хозяйственное ведро.", {"Объём": "10 л"}),
    ("Сад и огород", "Лопата штыковая", 55, None, 22, "", "шт.", "", "Штыковая лопата с черенком.", {}),
    ("Замки и фурнитура", "Замок навесной", 35, None, 45, "", "шт.", "", "Навесной замок с тремя ключами.", {}),
    ("Отделка и стройматериалы", "Шпатлёвка финишная 20 кг", 95, None, 18, "", "шт.", "", "Финишная шпатлёвка для внутренних работ.", {"Вес": "20 кг"}),
]


def ask_password(label="Пароль владельца (не короче 8 символов)"):
    """Пароль вводится ВИДИМО: в Windows скрытый ввод ничего не показывает и сбивает с толку.
    Окно видите только вы; после входа в панель пароль можно сменить в Настройках."""
    print("(Пароль будет виден на экране, пока вы его печатаете. Запишите его.)")
    while True:
        p1 = input(label + ": ").strip()
        if len(p1) < 8:
            print("Слишком короткий пароль. Нужно минимум 8 символов. Попробуйте ещё раз.")
            continue
        return p1


def make_admin(username=None, password=None, force=False):
    username = username or os.environ.get("ADMIN_USER") or DEFAULT_ADMIN
    con = db.connect()
    try:
        row = con.execute("SELECT id FROM admins WHERE username=?", (username,)).fetchone()
        if row and not force:
            return False
        if password is None:
            password = os.environ.get("ADMIN_PASSWORD") or ask_password()
        if len(password) < 8:
            raise SystemExit("Пароль должен быть не короче 8 символов")
        h = generate_password_hash(password)
        if row:
            con.execute("UPDATE admins SET password_hash=? WHERE id=?", (h, row["id"]))
        else:
            con.execute("INSERT INTO admins(username,password_hash,created_at) VALUES(?,?,?)", (username, h, db.now()))
        return True
    finally:
        con.close()


def seed_demo():
    con = db.connect()
    try:
        if con.execute("SELECT COUNT(*) FROM products").fetchone()[0]:
            print("В базе уже есть товары — демо не добавлено.")
            return 0
        cats = {r["name_ru"]: r["id"] for r in con.execute("SELECT id,name_ru FROM categories")}
        ts = db.now()
        n = 0
        for i, (cat, name, price, old, stock, brand, unit, tag, desc, specs) in enumerate(DEMO):
            con.execute(
                "INSERT INTO products(name,price,old_price,category_id,description,specs,stock,unit,brand,tag,created_at,updated_at,search) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, price, old, cats.get(cat), "Демо-товар. " + desc, json.dumps(specs, ensure_ascii=False),
                 stock, unit, brand, tag, ts - (len(DEMO) - i) * 3600, ts, sv.search_text(name, brand, "Демо-товар. " + desc)))
            n += 1
        return n
    finally:
        con.close()


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "init"
    db.init_db()
    if cmd == "init":
        print("База данных готова.")
        con = db.connect()
        has_admin = con.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
        has_products = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        con.close()
        if not has_admin:
            print("\nСоздаём владельца магазина. Логин по умолчанию: %s" % DEFAULT_ADMIN)
            name = input("Логин владельца (Enter — оставить по умолчанию): ").strip() or DEFAULT_ADMIN
            make_admin(name)
            print("Владелец создан. Вход в админ-панель: /admin")
        if not has_products and sys.stdin.isatty():
            if input("\nДобавить демонстрационные товары, чтобы посмотреть, как выглядит магазин? (д/н): ").strip().lower() in ("д", "y", "да", "yes"):
                print("Добавлено товаров: %d. Позже их можно удалить в админ-панели." % seed_demo())
    elif cmd == "admin":
        name = input("Логин владельца [%s]: " % DEFAULT_ADMIN).strip() or DEFAULT_ADMIN
        make_admin(name, force=True)
        print("Готово.")
    elif cmd == "demo":
        print("Добавлено товаров: %d" % seed_demo())
    elif cmd == "import":
        if len(argv) < 3:
            print("Использование: python backend/manage.py import файл.csv")
            return
        con = db.connect()
        with open(argv[2], "rb") as f:
            r = sv.import_products_csv(con, f.read())
        print("Добавлено: %(added)d, обновлено: %(updated)d, пропущено: %(skipped)d, новых категорий: %(categories_created)d" % r)
        for e in r["errors"]:
            print("  ", e)
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
