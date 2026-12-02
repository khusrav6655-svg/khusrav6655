"""База данных MironShop (SQLite)."""
import os
import sqlite3
import time
from contextlib import contextmanager

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # корень проекта (папка mironshop)


def db_path():
    return os.environ.get("DB_PATH") or os.path.join(BASE, "data", "mironshop.db")


def connect():
    path = db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path, timeout=20, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=20000")
    return con


@contextmanager
def tx(con):
    """Транзакция с блокировкой записи: всё или ничего."""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def now():
    return int(time.time())


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS admins(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '', phone TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  tg_chat_id TEXT, tg_username TEXT, created_at INTEGER NOT NULL, last_login INTEGER, email TEXT);
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY, name_ru TEXT NOT NULL, name_tg TEXT NOT NULL DEFAULT '',
  color TEXT NOT NULL DEFAULT '#64748b', sort INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, price REAL NOT NULL CHECK(price >= 0), old_price REAL,
  category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
  description TEXT NOT NULL DEFAULT '', specs TEXT NOT NULL DEFAULT '{}',
  stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0), unit TEXT NOT NULL DEFAULT 'шт.',
  brand TEXT NOT NULL DEFAULT '', tag TEXT NOT NULL DEFAULT '', image TEXT NOT NULL DEFAULT '',
  hidden INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
  search TEXT, sku TEXT);
CREATE TABLE IF NOT EXISTS carts(
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  items TEXT NOT NULL DEFAULT '[]', updated_at INTEGER);
CREATE TABLE IF NOT EXISTS favorites(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  created_at INTEGER, PRIMARY KEY(user_id, product_id));
CREATE TABLE IF NOT EXISTS promo_codes(
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('percent','amount')),
  value REAL NOT NULL CHECK(value > 0), min_total REAL NOT NULL DEFAULT 0, max_uses INTEGER,
  used INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1, expires_at INTEGER, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  name TEXT NOT NULL, phone TEXT NOT NULL, delivery TEXT NOT NULL DEFAULT 'pickup', address TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '', subtotal REAL NOT NULL, discount REAL NOT NULL DEFAULT 0,
  promo_code TEXT NOT NULL DEFAULT '', total REAL NOT NULL, status TEXT NOT NULL DEFAULT 'new',
  source TEXT NOT NULL DEFAULT 'site', created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS order_items(
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id) ON DELETE SET NULL, name TEXT NOT NULL,
  price REAL NOT NULL, qty INTEGER NOT NULL CHECK(qty > 0), unit TEXT NOT NULL DEFAULT 'шт.');
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, author TEXT NOT NULL,
  rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5), text TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pending_auth(
  token TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('register','reset')), name TEXT, phone TEXT NOT NULL,
  user_id INTEGER, tg_chat_id TEXT, tg_username TEXT, code_hash TEXT, code_expires INTEGER,
  attempts INTEGER NOT NULL DEFAULT 0, verified INTEGER NOT NULL DEFAULT 0,
  expires_at INTEGER NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS bot_chats(
  chat_id TEXT PRIMARY KEY, lang TEXT NOT NULL DEFAULT 'ru', history TEXT NOT NULL DEFAULT '[]', updated_at INTEGER);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, vid TEXT NOT NULL, sid TEXT NOT NULL,
  type TEXT NOT NULL, product_id INTEGER, ref TEXT NOT NULL DEFAULT '', device TEXT NOT NULL DEFAULT '',
  lang TEXT NOT NULL DEFAULT '', user_id INTEGER);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS idx_events_vid ON events(vid);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(type, ts);
CREATE INDEX IF NOT EXISTS idx_products_cat ON products(category_id);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_items_product ON order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_reviews_product ON reviews(product_id);
CREATE TABLE IF NOT EXISTS branches(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'shop' CHECK(kind IN ('shop','warehouse')),
  active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL, parent_id INTEGER);
CREATE TABLE IF NOT EXISTS branch_stock(
  branch_id INTEGER NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  qty INTEGER NOT NULL DEFAULT 0 CHECK(qty >= 0), PRIMARY KEY(branch_id, product_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_bstock_product ON branch_stock(product_id);
CREATE TABLE IF NOT EXISTS order_allocations(
  order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE, product_id INTEGER NOT NULL,
  branch_id INTEGER NOT NULL, qty INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_alloc_order ON order_allocations(order_id);
CREATE TABLE IF NOT EXISTS staff(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL CHECK(role IN ('owner','seller','storekeeper')), active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL,
  branch_id INTEGER REFERENCES branches(id), perms TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS transfers(
  id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, ts INTEGER NOT NULL, staff_id INTEGER REFERENCES staff(id),
  from_branch INTEGER NOT NULL REFERENCES branches(id), to_branch INTEGER NOT NULL REFERENCES branches(id), note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'sent' CHECK(status IN ('sent','received','cancelled')), done_ts INTEGER, done_by INTEGER);
CREATE TABLE IF NOT EXISTS transfer_items(
  id INTEGER PRIMARY KEY, transfer_id INTEGER NOT NULL REFERENCES transfers(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id) ON DELETE SET NULL, name TEXT NOT NULL, qty INTEGER NOT NULL CHECK(qty > 0));
CREATE TABLE IF NOT EXISTS partners(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('customer','supplier')), name TEXT NOT NULL,
  phone TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sales(
  id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, ts INTEGER NOT NULL, staff_id INTEGER REFERENCES staff(id),
  partner_id INTEGER REFERENCES partners(id), branch_id INTEGER REFERENCES branches(id), total REAL NOT NULL, paid REAL NOT NULL DEFAULT 0, cost REAL NOT NULL DEFAULT 0,
  method TEXT NOT NULL DEFAULT 'cash', note TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'done',
  discount REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sale_items(
  id INTEGER PRIMARY KEY, sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id) ON DELETE SET NULL, name TEXT NOT NULL, unit TEXT NOT NULL DEFAULT 'шт.',
  qty INTEGER NOT NULL CHECK(qty > 0), price REAL NOT NULL, cost REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS receipts(
  id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, ts INTEGER NOT NULL, staff_id INTEGER REFERENCES staff(id),
  partner_id INTEGER REFERENCES partners(id), branch_id INTEGER REFERENCES branches(id), total REAL NOT NULL, paid REAL NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '',
  currency TEXT NOT NULL DEFAULT 'TJS', rate REAL NOT NULL DEFAULT 1, invoice TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS receipt_items(
  id INTEGER PRIMARY KEY, receipt_id INTEGER NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id) ON DELETE SET NULL, name TEXT NOT NULL,
  qty INTEGER NOT NULL CHECK(qty > 0), cost REAL NOT NULL, cost_foreign REAL);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, staff_id INTEGER REFERENCES staff(id),
  partner_id INTEGER REFERENCES partners(id), direction TEXT NOT NULL CHECK(direction IN ('in','out')),
  amount REAL NOT NULL CHECK(amount > 0), method TEXT NOT NULL DEFAULT 'cash', sale_id INTEGER, receipt_id INTEGER, branch_id INTEGER,
  note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS expenses(
  id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, staff_id INTEGER REFERENCES staff(id), category TEXT NOT NULL DEFAULT '',
  amount REAL NOT NULL CHECK(amount > 0), method TEXT NOT NULL DEFAULT 'cash', note TEXT NOT NULL DEFAULT '', branch_id INTEGER,
  kind TEXT NOT NULL DEFAULT 'expense', currency TEXT NOT NULL DEFAULT 'TJS', rate REAL NOT NULL DEFAULT 1, orig_amount REAL, target_staff_id INTEGER);
CREATE TABLE IF NOT EXISTS stock_moves(
  id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, product_id INTEGER NOT NULL, delta INTEGER NOT NULL, after INTEGER NOT NULL,
  reason TEXT NOT NULL, ref TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', staff_id INTEGER REFERENCES staff(id), branch_id INTEGER);
CREATE TABLE IF NOT EXISTS brands(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS currencies(code TEXT PRIMARY KEY, name TEXT NOT NULL, symbol TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS rates(id INTEGER PRIMARY KEY, code TEXT NOT NULL, rate REAL NOT NULL CHECK(rate > 0), ts INTEGER NOT NULL, staff_id INTEGER);
CREATE INDEX IF NOT EXISTS idx_rates_code ON rates(code, ts);
CREATE TABLE IF NOT EXISTS sale_returns(
  id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, ts INTEGER NOT NULL, staff_id INTEGER REFERENCES staff(id), sale_id INTEGER NOT NULL REFERENCES sales(id),
  branch_id INTEGER, partner_id INTEGER, total REAL NOT NULL, cost REAL NOT NULL DEFAULT 0, refund TEXT NOT NULL DEFAULT 'cash', method TEXT NOT NULL DEFAULT 'cash', note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS return_items(
  id INTEGER PRIMARY KEY, return_id INTEGER NOT NULL REFERENCES sale_returns(id) ON DELETE CASCADE, product_id INTEGER, name TEXT NOT NULL,
  qty INTEGER NOT NULL CHECK(qty > 0), price REAL NOT NULL, cost REAL NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_returns_sale ON sale_returns(sale_id);
CREATE INDEX IF NOT EXISTS idx_returns_ts ON sale_returns(ts);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, staff_id INTEGER, branch_id INTEGER, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts);
CREATE INDEX IF NOT EXISTS idx_sales_ts ON sales(ts);
CREATE INDEX IF NOT EXISTS idx_sales_branch ON sales(branch_id, ts);
CREATE INDEX IF NOT EXISTS idx_receipts_branch ON receipts(branch_id, ts);
CREATE INDEX IF NOT EXISTS idx_payments_branch ON payments(branch_id, ts);
CREATE INDEX IF NOT EXISTS idx_expenses_branch ON expenses(branch_id, ts);
CREATE INDEX IF NOT EXISTS idx_moves_branch ON stock_moves(branch_id, ts);
CREATE INDEX IF NOT EXISTS idx_sales_partner ON sales(partner_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_sale ON sale_items(sale_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_prod ON sale_items(product_id);
CREATE INDEX IF NOT EXISTS idx_receipts_ts ON receipts(ts);
CREATE INDEX IF NOT EXISTS idx_payments_partner ON payments(partner_id);
CREATE INDEX IF NOT EXISTS idx_payments_ts ON payments(ts);
CREATE INDEX IF NOT EXISTS idx_expenses_ts ON expenses(ts);
CREATE INDEX IF NOT EXISTS idx_moves_prod ON stock_moves(product_id, ts);
CREATE INDEX IF NOT EXISTS idx_partners_kind ON partners(kind, name);
-- Остаток товара на сайте = сумма по всем точкам. Правка products.stock «снаружи» (админ-панель, импорт CSV) ложится на главную точку.
CREATE TRIGGER IF NOT EXISTS trg_stock_insert AFTER INSERT ON products WHEN NEW.stock > 0
BEGIN
  INSERT OR IGNORE INTO branch_stock(branch_id, product_id, qty) VALUES((SELECT MIN(id) FROM branches), NEW.id, NEW.stock);
END;
CREATE TRIGGER IF NOT EXISTS trg_stock_sync AFTER UPDATE OF stock ON products
WHEN NEW.stock != COALESCE((SELECT SUM(qty) FROM branch_stock WHERE product_id = NEW.id), 0)
BEGIN
  INSERT OR IGNORE INTO branch_stock(branch_id, product_id, qty) VALUES((SELECT MIN(id) FROM branches), NEW.id, 0);
  UPDATE branch_stock SET qty = qty + (NEW.stock - (SELECT SUM(qty) FROM branch_stock WHERE product_id = NEW.id))
   WHERE product_id = NEW.id AND branch_id = (SELECT MIN(id) FROM branches);
END;
"""


# (название RU, название TJ, цвет)
DEFAULT_CATEGORIES = [
    ("Автоматические выключатели", "Автоматҳо", "#8a5230"),
    ("УЗО и дифавтоматы", "УЗО ва дифавтоматҳо", "#2468d8"),
    ("Контакторы и пускатели", "Контакторҳо ва пускателҳо", "#7c3aed"),
    ("Электрические кабели", "Кабелҳои барқӣ", "#3d9a4a"),
    ("Освещение", "Равшанӣ", "#d6a800"),
    ("Прожекторы", "Прожекторҳо", "#0e7490"),
    ("Стабилизаторы напряжения", "Стабилизаторҳои шиддат", "#be123c"),
    ("Электроинструменты", "Асбобҳои барқӣ", "#6f7780"),
    ("Другие электротовары", "Дигар молҳои барқӣ", "#a05a7a"),
    ("Сантехника", "Сантехника", "#0891b2"),
    ("Инструмент", "Асбоб", "#475569"),
    ("Крепёж", "Васлкунакҳо", "#7c5a3a"),
    ("Краски", "Рангҳо", "#e11d48"),
    ("Отделка и стройматериалы", "Пардоз ва масолеҳи сохтмон", "#a16207"),
    ("Хозтовары", "Молҳои рӯзгор", "#4d7c0f"),
    ("Сад и огород", "Боғ ва ҳавлӣ", "#15803d"),
    ("Замки и фурнитура", "Қуфлҳо ва фурнитура", "#334155"),
]

DEFAULT_SETTINGS = {
    "shop_name": "MironShop",
    "phone": "+992 92-601-20-02",
    "whatsapp": "992926012002",
    "address": "",
    "hours": "",
    "announcement": "",
    "delivery_ru": "Самовывоз из магазина или доставка по договорённости. Стоимость и сроки уточняйте у менеджера.",
    "delivery_tg": "Худ мебаред ё таҳвил бо мувофиқа. Нарх ва мӯҳлатро аз менеҷер пурсед.",
    "payment_ru": "Способ оплаты согласуется при подтверждении заказа.",
    "payment_tg": "Тарзи пардохт ҳангоми тасдиқи фармоиш мувофиқа мешавад.",
    "warranty_ru": "Гарантию и условия возврата уточняйте при заказе.",
    "warranty_tg": "Кафолат ва шартҳои бозгаштро ҳангоми фармоиш пурсед.",
    "guest_checkout": "1",       # 1 = можно заказывать без регистрации
    "owner_chat_id": "",         # Telegram владельца (привязывается командой боту)
    "currency_ru": "сомони",
    "currency_tg": "сомонӣ",
}


def init_db(seed_categories=True):
    con = connect()
    try:
        con.executescript(SCHEMA)
        # миграция старых баз: колонка e-mail (регистрация теперь по почте)
        cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
        if "email" not in cols:
            con.execute("ALTER TABLE users ADD COLUMN email TEXT")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(lower(email)) WHERE email IS NOT NULL")
        # миграция каталога под десятки тысяч товаров: поле для быстрого поиска, артикул, индексы
        pcols = {r[1] for r in con.execute("PRAGMA table_info(products)")}
        if "search" not in pcols:
            con.execute("ALTER TABLE products ADD COLUMN search TEXT")
        if "sku" not in pcols:
            con.execute("ALTER TABLE products ADD COLUMN sku TEXT")
        if "cost" not in pcols:  # закупочная цена (склад и учёт прибыли)
            con.execute("ALTER TABLE products ADD COLUMN cost REAL NOT NULL DEFAULT 0")
        for col, ddl in (("barcode", "TEXT"), ("price_min", "REAL NOT NULL DEFAULT 0"), ("price_max", "REAL NOT NULL DEFAULT 0"), ("min_stock", "INTEGER NOT NULL DEFAULT 0")):
            if col not in pcols:
                con.execute("ALTER TABLE products ADD COLUMN %s %s" % (col, ddl))
        scols = {r[1] for r in con.execute("PRAGMA table_info(staff)")}
        if "last_seen" not in scols:  # когда сотрудник последний раз что-то делал в системе
            con.execute("ALTER TABLE staff ADD COLUMN last_seen INTEGER NOT NULL DEFAULT 0")
        con.execute("CREATE INDEX IF NOT EXISTS idx_products_barcode ON products(barcode)")
        con.execute("INSERT OR IGNORE INTO brands(name) SELECT DISTINCT brand FROM products WHERE brand!=''")
        for code, name, sym in (("USD", "Доллар США", "$"), ("CNY", "Китайский юань", "¥"), ("RUB", "Российский рубль", "₽")):
            con.execute("INSERT OR IGNORE INTO currencies(code,name,symbol) VALUES(?,?,?)", (code, name, sym))
        # точки (магазины/склады): первая создаётся сама, существующие остатки переносятся на неё
        if not con.execute("SELECT 1 FROM branches LIMIT 1").fetchone():
            con.execute("INSERT INTO branches(name,kind,active,created_at) VALUES('Основной магазин','shop',1,?)", (now(),))
        main = con.execute("SELECT MIN(id) FROM branches").fetchone()[0]
        con.execute("INSERT OR IGNORE INTO branch_stock(branch_id,product_id,qty) SELECT ?, p.id, p.stock FROM products p "
                    "WHERE p.stock>0 AND NOT EXISTS(SELECT 1 FROM branch_stock b WHERE b.product_id=p.id)", (main,))
        con.execute("UPDATE staff SET branch_id=? WHERE branch_id IS NULL AND role!='owner'", (main,))
        for stmt in ("CREATE UNIQUE INDEX IF NOT EXISTS idx_products_sku ON products(sku) WHERE sku IS NOT NULL AND sku!=''",
                     "CREATE INDEX IF NOT EXISTS idx_products_vis ON products(hidden, category_id)",
                     "CREATE INDEX IF NOT EXISTS idx_products_new ON products(created_at)",
                     "CREATE INDEX IF NOT EXISTS idx_products_price ON products(price)",
                     "CREATE INDEX IF NOT EXISTS idx_products_brand ON products(brand)",
                     "CREATE INDEX IF NOT EXISTS idx_items_product ON order_items(product_id)"):
            con.execute(stmt)
        from services import backfill_search
        backfill_search(con)
        for k, v in DEFAULT_SETTINGS.items():
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        if seed_categories and con.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            for i, (ru, tg, color) in enumerate(DEFAULT_CATEGORIES):
                con.execute(
                    "INSERT INTO categories(name_ru,name_tg,color,sort) VALUES(?,?,?,?)", (ru, tg, color, i))
    finally:
        con.close()
