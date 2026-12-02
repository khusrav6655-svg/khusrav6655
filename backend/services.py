"""Бизнес-логика MironShop: цены, остатки, заказы, промокоды, коды подтверждения."""
import hashlib
import hmac
import json
import os
import re
import secrets
import time

from werkzeug.security import check_password_hash, generate_password_hash

import tg
from db import now, tx

ORDER_STATUSES = ["new", "confirmed", "processing", "completed", "cancelled"]
STATUS_RU = {"new": "Новый", "confirmed": "Подтверждён", "processing": "Собирается",
             "completed": "Выполнен", "cancelled": "Отменён"}
STATUS_TG = {"new": "Нав", "confirmed": "Тасдиқ шуд", "processing": "Омода мешавад",
             "completed": "Иҷро шуд", "cancelled": "Бекор шуд"}


class ShopError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# ---------------------------------------------------------------- утилиты
def norm_phone(s):
    """Приводит номер к цифрам. 9 цифр = таджикский номер без кода страны."""
    d = re.sub(r"\D", "", str(s or ""))
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 9:
        d = "992" + d
    if not (10 <= len(d) <= 15):
        return ""
    return d


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
EMAIL_KEY = "email:"  # у покупателей, зарегистрированных по почте, в поле phone хранится «email:адрес» (уникальный маркер)


def norm_email(s):
    """Возвращает e-mail в нижнем регистре или '' если он некорректный."""
    e = str(s or "").strip().lower()
    return e if len(e) <= 120 and EMAIL_RE.match(e) else ""


def real_phone(d):
    """Настоящий телефон или '' (для покупателей без телефона)."""
    d = str(d or "")
    return "" if d.startswith(EMAIL_KEY) else d


def phone_pretty(d):
    if not d or d.startswith(EMAIL_KEY):
        return ""
    if d.startswith("992") and len(d) == 12:
        return "+992 %s-%s-%s-%s" % (d[3:5], d[5:8], d[8:10], d[10:12])
    return "+" + d


LATIN = str.maketrans({"a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х",
                       "k": "к", "m": "м", "t": "т", "b": "в", "h": "н"})


def norm_text(s):
    return str(s or "").lower().replace("ё", "е").translate(LATIN)


def clean(s, n):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def secret():
    return os.environ.get("APP_SECRET", "dev-secret")


def hash_code(token, code):
    return hmac.new(secret().encode(), ("%s:%s" % (token, code)).encode(), hashlib.sha256).hexdigest()


def settings(con):
    return {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM settings")}


def set_settings(con, data):
    from db import DEFAULT_SETTINGS
    with tx(con):
        for k, v in data.items():
            if k in DEFAULT_SETTINGS:
                con.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))


# ---------------------------------------------------------------- товары
def product_dict(r, sold=0, rating=None, rcount=0):
    try:
        specs = json.loads(r["specs"] or "{}")
        if not isinstance(specs, dict):
            specs = {}
    except ValueError:
        specs = {}
    return {
        "id": r["id"], "name": r["name"], "price": r["price"], "old_price": r["old_price"],
        "category_id": r["category_id"], "description": r["description"], "specs": specs,
        "stock": r["stock"], "unit": r["unit"], "brand": r["brand"], "tag": r["tag"],
        "image": r["image"], "hidden": bool(r["hidden"]), "created_at": r["created_at"],
        "sold": sold, "rating": rating, "reviews": rcount,
    }


def list_products(con, include_hidden=False, limit=500):
    """Только для маленьких выборок и тестов. Для каталога используйте catalog() — он постраничный."""
    where = "" if include_hidden else "WHERE hidden=0"
    return products_from_rows(con, con.execute("SELECT * FROM products %s ORDER BY id LIMIT ?" % where, (limit,)).fetchall())


def products_from_rows(con, rows):
    """Превращает строки товаров в словари, добавляя «продано» и рейтинг только для этих товаров."""
    ids = [r["id"] for r in rows]
    sold, rev = {}, {}
    if ids:
        mark = ",".join("?" * len(ids))
        sold = {r["pid"]: r["n"] for r in con.execute(
            "SELECT oi.product_id pid, SUM(oi.qty) n FROM order_items oi JOIN orders o ON o.id=oi.order_id "
            "WHERE o.status!='cancelled' AND oi.product_id IN (%s) GROUP BY oi.product_id" % mark, ids)}
        rev = {r["pid"]: (r["a"], r["n"]) for r in con.execute(
            "SELECT product_id pid, AVG(rating) a, COUNT(*) n FROM reviews WHERE product_id IN (%s) GROUP BY product_id" % mark, ids)}
    out = []
    for r in rows:
        a, n = rev.get(r["id"], (None, 0))
        out.append(product_dict(r, sold.get(r["id"], 0), round(a, 1) if a else None, n))
    return out


# ---------------------------------------------------------------- каталог на десятки тысяч товаров
def search_text(name, brand="", description="", sku=""):
    return norm_text(" ".join([str(name or ""), str(brand or ""), str(sku or ""), str(description or "")[:600]]))[:1500]


def refresh_search(con, pid):
    r = con.execute("SELECT name,brand,description,sku FROM products WHERE id=?", (pid,)).fetchone()
    if r:
        con.execute("UPDATE products SET search=? WHERE id=?", (search_text(r["name"], r["brand"], r["description"], r["sku"]), pid))


def backfill_search(con):
    """Заполняет поле поиска у товаров, где его нет (после обновления со старой версии). Выполняется один раз."""
    while True:
        rows = con.execute("SELECT id,name,brand,description,sku FROM products WHERE search IS NULL LIMIT 5000").fetchall()
        if not rows:
            return
        con.executemany("UPDATE products SET search=? WHERE id=?",
                        [(search_text(r["name"], r["brand"], r["description"], r["sku"]), r["id"]) for r in rows])
        con.commit()


def _words(q):
    return [w for w in re.split(r"[^\w]+", norm_text(q)) if w][:6]


def _like(w):
    return "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


SORTS = {"new": "p.created_at DESC, p.id DESC", "cheap": "p.price ASC, p.id ASC", "exp": "p.price DESC, p.id ASC"}
SOLD_JOIN = ("LEFT JOIN (SELECT oi.product_id pid, SUM(oi.qty) n FROM order_items oi JOIN orders o ON o.id=oi.order_id "
             "WHERE o.status!='cancelled' GROUP BY oi.product_id) s ON s.pid=p.id")


def catalog(con, q="", cat=0, brand="", pmin=None, pmax=None, in_stock=False, sort="new", page=1, per=40,
            include_hidden=False, low=False, want_brands=False, count=None, branch=None):
    """Одна страница каталога: поиск, фильтры и сортировка выполняет база, а не телефон."""
    per = max(1, min(int(per or 40), 100))
    page = max(1, min(int(page or 1), 500))  # глубже 500-й страницы никто не листает, нужно сузить поиск
    if count is None:
        count = page == 1  # общее число считаем один раз, на первой странице
    where, args = [] if include_hidden else ["p.hidden=0"], []
    for w in _words(q):
        where.append("p.search LIKE ? ESCAPE '\\'")
        args.append(_like(w))
    if cat:
        where.append("p.category_id=?"); args.append(int(cat))
    if brand:
        where.append("p.brand=?"); args.append(brand)
    if pmin not in (None, ""):
        where.append("p.price>=?"); args.append(float(pmin))
    if pmax not in (None, ""):
        where.append("p.price<=?"); args.append(float(pmax))
    bq = "COALESCE((SELECT qty FROM branch_stock bs WHERE bs.branch_id=? AND bs.product_id=p.id),0)"  # остаток на выбранной точке
    if in_stock:
        if branch:
            where.append(bq + ">0"); args.append(int(branch))
        else:
            where.append("p.stock>0")
    if low:
        if branch:
            where.append(bq + "<=5"); args.append(int(branch))
        else:
            where.append("p.stock<=5")
    cond = (" WHERE " + " AND ".join(where)) if where else ""
    total = con.execute("SELECT COUNT(*) FROM products p" + cond, args).fetchone()[0] if count else None
    if sort == "pop":
        sql = "SELECT p.* FROM products p %s%s ORDER BY COALESCE(s.n,0) DESC, p.id DESC LIMIT ? OFFSET ?" % (SOLD_JOIN, cond)
    else:
        sql = "SELECT p.* FROM products p%s ORDER BY %s LIMIT ? OFFSET ?" % (cond, SORTS.get(sort, SORTS["new"]))
    rows = con.execute(sql, args + [per + 1, (page - 1) * per]).fetchall()
    more = len(rows) > per
    out = {"products": products_from_rows(con, rows[:per]), "total": total, "page": page, "per": per, "more": more,
           "pages": max(1, -(-total // per)) if total is not None else None}
    if want_brands:
        bw, ba = ["brand!=''"] + ([] if include_hidden else ["hidden=0"]), []
        if cat:
            bw.append("category_id=?"); ba.append(int(cat))
        out["brands"] = sorted(r["brand"] for r in con.execute(
            "SELECT brand, COUNT(*) n FROM products WHERE %s GROUP BY brand ORDER BY n DESC LIMIT 60" % " AND ".join(bw), ba))
    return out


def products_by_ids(con, ids, include_hidden=False):
    ids = [int(i) for i in list(ids)[:100] if str(i).isdigit()]
    if not ids:
        return []
    rows = con.execute("SELECT * FROM products WHERE id IN (%s)%s" % (",".join("?" * len(ids)), "" if include_hidden else " AND hidden=0"), ids).fetchall()
    return products_from_rows(con, rows)


def home_sections(con, n=12):
    pop_ids = [r["pid"] for r in con.execute(
        "SELECT oi.product_id pid, SUM(oi.qty) s FROM order_items oi JOIN orders o ON o.id=oi.order_id "
        "JOIN products p ON p.id=oi.product_id WHERE o.status!='cancelled' AND p.hidden=0 "
        "GROUP BY oi.product_id ORDER BY s DESC LIMIT ?", (n,))]
    popular = products_by_ids(con, pop_ids)
    popular.sort(key=lambda p: pop_ids.index(p["id"]))
    news = products_from_rows(con, con.execute("SELECT * FROM products WHERE hidden=0 ORDER BY created_at DESC, id DESC LIMIT ?", (n,)).fetchall())
    sale = products_from_rows(con, con.execute(
        "SELECT * FROM products WHERE hidden=0 AND old_price IS NOT NULL AND old_price>price "
        "ORDER BY (old_price-price)/old_price DESC LIMIT ?", (n,)).fetchall())
    return {"popular": popular, "news": news, "sale": sale}


def category_counts(con):
    return {r["category_id"]: r["n"] for r in con.execute(
        "SELECT category_id, COUNT(*) n FROM products WHERE hidden=0 GROUP BY category_id")}


def bulk_discount(con, category_id=0, percent=0, reset=False):
    """Скидка (или снятие скидки) на всю категорию или на все товары одним запросом."""
    cond, args = ("WHERE category_id=?", [int(category_id)]) if category_id else ("", [])
    ts = now()
    with tx(con):
        if reset:
            cur = con.execute("UPDATE products SET price=old_price, old_price=NULL, updated_at=? %s%s old_price IS NOT NULL AND old_price>price"
                              % (cond, " AND" if cond else " WHERE"), [ts] + args)
        else:
            if not 1 <= float(percent) <= 90:
                raise ShopError("bad_percent", "Скидка должна быть от 1 до 90 процентов")
            k = 1 - float(percent) / 100.0
            cur = con.execute(
                "UPDATE products SET price=ROUND((CASE WHEN old_price IS NOT NULL AND old_price>price THEN old_price ELSE price END)*?,2), "
                "old_price=(CASE WHEN old_price IS NOT NULL AND old_price>price THEN old_price ELSE price END), updated_at=? %s" % cond,
                [k, ts] + args)
    return cur.rowcount


# ---------------------------------------------------------------- импорт товаров из CSV (до сотен тысяч строк)
IMPORT_HEAD = {"sku": ["артикул", "sku", "код", "id", "код товара"], "name": ["название", "наименование", "name", "товар"],
               "price": ["цена", "price"], "category": ["категория", "category", "группа"], "description": ["описание", "description"],
               "image": ["фото", "картинка", "image", "photo", "ссылка на фото"], "stock": ["наличие", "остаток", "stock", "количество"],
               "hidden": ["скрыть", "hidden"], "specs": ["характеристики", "specs"], "old": ["старая цена", "old_price", "было"],
               "tag": ["метка", "tag"], "cost": ["закупка", "закупочная цена", "себестоимость", "cost"], "brand": ["бренд", "brand", "производитель"], "unit": ["единица", "unit", "ед. изм."]}
IMPORT_COLORS = ["#8a5230", "#12b5a6", "#2563eb", "#e5484d", "#f59e0b", "#7c3aed", "#0f9d6b", "#db2777", "#0891b2", "#65a30d"]
_NO = re.compile(r"^(нет|не|0|no|false|-|н)$", re.I)
_YES = re.compile(r"^(да|есть|yes|true|\+|д|в наличии)$", re.I)


def _num(v):
    try:
        return float(re.sub(r"\s", "", str(v or "")).replace(",", "."))
    except ValueError:
        return 0.0


def import_products_csv(con, raw, max_rows=300000):
    """Добавляет и обновляет товары из CSV. Совпадение: по артикулу, а без него — по названию+бренду."""
    import csv
    import io
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        raise ShopError("bad_file", "Не удалось прочитать файл. Сохраните таблицу как «CSV UTF-8»")
    first = text.split("\n", 1)[0]
    delim = max((",", ";", "\t"), key=first.count)
    rows = csv.reader(io.StringIO(text), delimiter=delim)
    try:
        head = [h.strip().lower() for h in next(rows)]
    except StopIteration:
        raise ShopError("bad_file", "Файл пустой")
    idx = {k: next((i for i, h in enumerate(head) if h in names), -1) for k, names in IMPORT_HEAD.items()}
    if idx["name"] < 0 or idx["price"] < 0:
        raise ShopError("bad_file", "В первой строке должны быть столбцы «название» и «цена»")
    cats = {norm_text(r["name_ru"]): r["id"] for r in con.execute("SELECT id,name_ru FROM categories")}
    existing = {}
    for r in con.execute("SELECT id,sku,name,brand FROM products"):
        if r["sku"]:
            existing["s:" + r["sku"]] = r["id"]
        existing["n:" + norm_text(r["name"]) + "|" + norm_text(r["brand"])] = r["id"]
    def g(row, k):
        return row[idx[k]].strip() if 0 <= idx[k] < len(row) else ""
    stats = {"added": 0, "updated": 0, "skipped": 0, "errors": [], "categories_created": 0}
    ins, upd, costs, ts = [], [], [], now()
    with tx(con):
        for n, row in enumerate(rows, start=2):
            if n > max_rows + 1:
                stats["errors"].append("Прочитаны первые %d строк, остальное пропущено" % max_rows)
                break
            if not any(c.strip() for c in row):
                continue
            name, price = clean(g(row, "name"), 200), _num(g(row, "price"))
            if not name or price <= 0 or price > 10_000_000:
                stats["skipped"] += 1
                if len(stats["errors"]) < 10:
                    stats["errors"].append("строка %d: нужны название и цена больше нуля" % n)
                continue
            cname = clean(g(row, "category"), 80)
            cid = None
            if cname:
                cid = cats.get(norm_text(cname))
                if not cid:
                    cid = con.execute("INSERT INTO categories(name_ru,name_tg,color,sort) VALUES(?,?,?,?)",
                                      (cname, cname, IMPORT_COLORS[len(cats) % len(IMPORT_COLORS)], len(cats))).lastrowid
                    cats[norm_text(cname)] = cid
                    stats["categories_created"] += 1
            st = g(row, "stock")
            stock = (99 if idx["stock"] < 0 else 0) if st == "" else 99 if _YES.match(st) else 0 if _NO.match(st) else max(0, min(int(_num(st)), 10_000_000))
            old = _num(g(row, "old"))
            specs = {}
            for part in re.split(r"[;\n]", g(row, "specs")):
                if ":" in part:
                    k, v = part.split(":", 1)
                    if k.strip():
                        specs[k.strip()[:60]] = v.strip()[:120]
            img = g(row, "image")
            if img and not (img.startswith("/uploads/") or img.startswith("https://") or img.startswith("http://")):
                img = ""
            sku, brand = clean(g(row, "sku"), 60), clean(g(row, "brand"), 60)
            desc = g(row, "description")[:3000]
            hid = g(row, "hidden")
            has_stock_col = idx["stock"] >= 0
            vals = (name, price, old if old > price else None, cid, desc, json.dumps(specs, ensure_ascii=False), stock,
                    clean(g(row, "unit"), 20) or "шт.", brand, clean(g(row, "tag"), 30), img,
                    1 if hid and not _NO.match(hid) else 0, sku or None, search_text(name, brand, desc, sku))
            pid = existing.get("s:" + sku) if sku else None
            if not pid:
                pid = existing.get("n:" + norm_text(name) + "|" + norm_text(brand))
            if sku and idx.get("cost", -1) >= 0 and g(row, "cost") != "" and 0 <= _num(g(row, "cost")) <= 10_000_000:
                costs.append((round(_num(g(row, "cost")), 2), sku))
            if pid:
                upd.append(((vals[:6] + ((stock if has_stock_col else None),) + vals[7:]) + (ts, pid))); stats["updated"] += 1
            else:
                ins.append(vals + (ts - (n % 1000), ts)); stats["added"] += 1
                if sku:
                    existing["s:" + sku] = -1  # повтор артикула внутри файла — не дублируем
        con.executemany("INSERT INTO products(name,price,old_price,category_id,description,specs,stock,unit,brand,tag,image,hidden,sku,search,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ins)
        # остаток из файла относится к главной точке (остальные точки не трогаем); без столбца «остаток» остатки не меняются
        main_sum = "(SELECT SUM(qty) FROM branch_stock b WHERE b.product_id=products.id AND b.branch_id!=(SELECT MIN(id) FROM branches))"
        con.executemany("UPDATE products SET name=?,price=?,old_price=?,category_id=?,description=?,specs=?,"
                        "stock=CASE WHEN ? IS NULL THEN stock ELSE ?+COALESCE(" + main_sum + ",0) END,unit=?,brand=?,tag=?,"
                        "image=CASE WHEN ?!='' THEN ? ELSE image END,hidden=?,sku=COALESCE(?,sku),search=?,updated_at=? WHERE id=?",
                        [(u[0], u[1], u[2], u[3], u[4], u[5], u[6], u[6], u[7], u[8], u[9], u[10], u[10], u[11], u[12], u[13], u[14], u[15]) for u in upd])
        if costs:
            con.executemany("UPDATE products SET cost=? WHERE sku=?", costs)
    return stats


def get_product(con, pid, include_hidden=False):
    r = con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if not r or (r["hidden"] and not include_hidden):
        return None
    return product_dict(r)


def validate_product(data, partial=False):
    """Проверяет и чистит данные товара (из админки). Возвращает словарь полей."""
    out = {}
    def need(k):
        return (not partial) or (k in data)
    if need("name"):
        name = clean(data.get("name"), 200)
        if not name:
            raise ShopError("bad_name", "Введите название товара")
        out["name"] = name
    if need("price"):
        try:
            price = float(str(data.get("price")).replace(",", "."))
        except ValueError:
            raise ShopError("bad_price", "Цена должна быть числом")
        if price < 0 or price > 10_000_000:
            raise ShopError("bad_price", "Некорректная цена")
        out["price"] = round(price, 2)
    if "old_price" in data:
        v = data.get("old_price")
        if v in (None, "", 0, "0"):
            out["old_price"] = None
        else:
            try:
                op = round(float(str(v).replace(",", ".")), 2)
            except ValueError:
                raise ShopError("bad_price", "Старая цена должна быть числом")
            out["old_price"] = op if op > 0 else None
    if "stock" in data:
        try:
            st = int(float(str(data.get("stock")).replace(",", ".")))
        except ValueError:
            raise ShopError("bad_stock", "Остаток должен быть числом")
        if st < 0 or st > 10_000_000:
            raise ShopError("bad_stock", "Некорректный остаток")
        out["stock"] = st
    elif not partial:
        out["stock"] = 0
    if "category_id" in data:
        cid = data.get("category_id")
        out["category_id"] = int(cid) if str(cid).isdigit() else None
    if "sku" in data:
        out["sku"] = clean(data.get("sku"), 60) or None
    for k, n in (("description", 3000), ("unit", 20), ("brand", 60), ("tag", 30), ("image", 300)):
        if k in data:
            out[k] = clean(data.get(k), n) if k != "description" else str(data.get(k) or "").strip()[:n]
    if "unit" in out and not out["unit"]:
        out["unit"] = "шт."
    if "image" in out and out["image"]:
        if not (out["image"].startswith("/uploads/") or out["image"].startswith("https://")
                or out["image"].startswith("http://")):
            raise ShopError("bad_image", "Некорректная ссылка на фото")
    if "specs" in data:
        sp = data.get("specs")
        if isinstance(sp, str):
            parsed = {}
            for part in re.split(r"[;\n]", sp):
                if ":" in part:
                    k, v = part.split(":", 1)
                    if k.strip():
                        parsed[k.strip()[:60]] = v.strip()[:120]
            sp = parsed
        if not isinstance(sp, dict):
            sp = {}
        out["specs"] = json.dumps({clean(k, 60): clean(v, 120) for k, v in list(sp.items())[:30]},
                                  ensure_ascii=False)
    if "hidden" in data:
        out["hidden"] = 1 if data.get("hidden") in (True, 1, "1", "true", "True") else 0
    return out


def search_products(con, query, limit=8, include_out_of_stock=True):
    """Поиск для бота: слова запроса ищутся в названии, бренде, описании и категории."""
    words = [w for w in _words(query) if len(w) > 1 or w.isdigit()]
    if not words:
        return []
    cats = {r["id"]: norm_text(r["name_ru"] + " " + r["name_tg"]) for r in con.execute("SELECT * FROM categories")}
    cat_ids = [cid for cid, nm in cats.items() if any(w in nm for w in words)]
    cond = " OR ".join(["search LIKE ? ESCAPE '\\'"] * len(words))
    args = [_like(w) for w in words]
    if cat_ids:
        cond += " OR category_id IN (%s)" % ",".join("?" * len(cat_ids))
        args += cat_ids
    rows = con.execute("SELECT * FROM products WHERE hidden=0 AND (%s) LIMIT 600" % cond, args).fetchall()
    scored = []
    for p in products_from_rows(con, rows):
        if not include_out_of_stock and p["stock"] <= 0:
            continue
        hay_name = norm_text(p["name"] + " " + p["brand"])
        hay_rest = norm_text(p["description"] + " " + cats.get(p["category_id"], ""))
        score = 0
        for w in words:
            if w in hay_name:
                score += 3
            elif w in hay_rest:
                score += 1
        if score >= max(1, len(words) // 2 + (len(words) > 2)):
            scored.append((score, p))
    scored.sort(key=lambda x: (-x[0], -x[1]["sold"], x[1]["price"]))
    return [p for _, p in scored[:limit]]


# ---------------------------------------------------------------- промокоды и заказы
def promo_discount(con, code, subtotal):
    """Возвращает (скидка, нормализованный код). Бросает ShopError если код не подходит."""
    code = clean(code, 40).upper()
    if not code:
        return 0.0, ""
    r = con.execute("SELECT * FROM promo_codes WHERE code=?", (code,)).fetchone()
    if not r or not r["active"]:
        raise ShopError("bad_promo", "Промокод не найден или отключён")
    if r["expires_at"] and r["expires_at"] < now():
        raise ShopError("bad_promo", "Срок действия промокода истёк")
    if r["max_uses"] is not None and r["used"] >= r["max_uses"]:
        raise ShopError("bad_promo", "Промокод уже использован")
    if subtotal < r["min_total"]:
        raise ShopError("bad_promo", "Промокод действует от суммы %g" % r["min_total"])
    d = subtotal * r["value"] / 100.0 if r["kind"] == "percent" else r["value"]
    return round(min(d, subtotal), 2), code


def price_items(con, items):
    """Проверяет корзину по базе. Возвращает (строки, подытог). Цены берутся только из базы."""
    if not isinstance(items, list) or not items:
        raise ShopError("empty_cart", "Корзина пуста")
    merged = {}
    for it in items[:200]:
        try:
            pid, qty = int(it.get("id")), int(it.get("qty"))
        except (TypeError, ValueError, AttributeError):
            raise ShopError("bad_items", "Некорректный список товаров")
        if qty < 1 or qty > 99999:
            raise ShopError("bad_qty", "Некорректное количество")
        merged[pid] = merged.get(pid, 0) + qty
    lines, subtotal = [], 0.0
    for pid, qty in merged.items():
        p = con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if not p or p["hidden"]:
            raise ShopError("gone", "Товар больше не продаётся", 409)
        if p["stock"] < qty:
            left = p["stock"]
            raise ShopError("no_stock", "«%s»: на складе только %d %s" % (p["name"], left, p["unit"]) if left > 0
                            else "«%s» закончился" % p["name"], 409)
        subtotal += p["price"] * qty
        lines.append({"product_id": pid, "name": p["name"], "price": p["price"], "qty": qty, "unit": p["unit"]})
    return lines, round(subtotal, 2)


def next_number(con):
    day = time.strftime("%y%m%d")
    n = con.execute("SELECT COUNT(*) FROM orders WHERE number LIKE ?", ("MS-%s-%%" % day,)).fetchone()[0] + 1
    while True:
        num = "MS-%s-%03d" % (day, n)
        if not con.execute("SELECT 1 FROM orders WHERE number=?", (num,)).fetchone():
            return num
        n += 1


def create_order(con, *, name, phone, items, delivery="pickup", address="", note="",
                 promo="", user_id=None, source="site"):
    name = clean(name, 80)
    ph = norm_phone(phone)
    if not name:
        raise ShopError("bad_name", "Введите имя")
    if not ph:
        raise ShopError("bad_phone", "Введите корректный номер телефона")
    delivery = "delivery" if delivery == "delivery" else "pickup"
    address = clean(address, 200)
    if delivery == "delivery" and not address:
        raise ShopError("bad_address", "Укажите адрес доставки")
    with tx(con):
        lines, subtotal = price_items(con, items)
        discount, code = promo_discount(con, promo, subtotal)
        total = round(subtotal - discount, 2)
        ts = now()
        number = next_number(con)
        cur = con.execute(
            "INSERT INTO orders(number,user_id,name,phone,delivery,address,note,subtotal,discount,promo_code,"
            "total,status,source,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,'new',?,?,?)",
            (number, user_id, name, ph, delivery, address, clean(note, 500), subtotal, discount, code,
             total, source, ts, ts))
        oid = cur.lastrowid
        for ln in lines:
            con.execute("INSERT INTO order_items(order_id,product_id,name,price,qty,unit) VALUES(?,?,?,?,?,?)",
                        (oid, ln["product_id"], ln["name"], ln["price"], ln["qty"], ln["unit"]))
            # сайт берёт товар из всех точек вместе: сначала списываем по точкам, затем общий остаток
            if not allocate_stock(con, oid, ln["product_id"], ln["qty"], ts, number):
                raise ShopError("no_stock", "«%s» закончился" % ln["name"], 409)
            ok = con.execute("UPDATE products SET stock=stock-?, updated_at=? WHERE id=? AND stock>=?",
                             (ln["qty"], ts, ln["product_id"], ln["qty"])).rowcount
            if not ok:
                raise ShopError("no_stock", "«%s» закончился" % ln["name"], 409)
        if code:
            ok = con.execute("UPDATE promo_codes SET used=used+1 WHERE code=? AND (max_uses IS NULL OR used<max_uses)",
                             (code,)).rowcount
            if not ok:
                raise ShopError("bad_promo", "Промокод уже использован")
        if user_id:
            con.execute("DELETE FROM carts WHERE user_id=?", (user_id,))
    return get_order(con, oid)


def allocate_stock(con, oid, pid, qty, ts, number):
    """Списывает qty с точек (где больше товара — оттуда первым) и запоминает, откуда взято, чтобы отмена вернула всё на место."""
    left = qty
    for r in con.execute("SELECT branch_id, qty FROM branch_stock WHERE product_id=? AND qty>0 ORDER BY qty DESC, branch_id", (pid,)).fetchall():
        if left <= 0:
            break
        take = min(left, r["qty"])
        con.execute("UPDATE branch_stock SET qty=qty-? WHERE branch_id=? AND product_id=?", (take, r["branch_id"], pid))
        con.execute("INSERT INTO order_allocations(order_id,product_id,branch_id,qty) VALUES(?,?,?,?)", (oid, pid, r["branch_id"], take))
        con.execute("INSERT INTO stock_moves(ts,product_id,delta,after,reason,ref,branch_id) VALUES(?,?,?,?,?,?,?)",
                    (ts, pid, -take, r["qty"] - take, "online", number, r["branch_id"]))
        left -= take
    return left <= 0


def restore_stock(con, oid, number):
    ts = now()
    for a in con.execute("SELECT product_id, branch_id, qty FROM order_allocations WHERE order_id=?", (oid,)).fetchall():
        con.execute("INSERT INTO branch_stock(branch_id,product_id,qty) VALUES(?,?,?) ON CONFLICT(branch_id,product_id) DO UPDATE SET qty=qty+excluded.qty",
                    (a["branch_id"], a["product_id"], a["qty"]))
        after = con.execute("SELECT qty FROM branch_stock WHERE branch_id=? AND product_id=?", (a["branch_id"], a["product_id"])).fetchone()["qty"]
        con.execute("INSERT INTO stock_moves(ts,product_id,delta,after,reason,ref,branch_id) VALUES(?,?,?,?,?,?,?)",
                    (ts, a["product_id"], a["qty"], after, "online_cancel", number, a["branch_id"]))
        con.execute("UPDATE products SET stock=stock+?, updated_at=? WHERE id=?", (a["qty"], ts, a["product_id"]))
    done = {r["product_id"] for r in con.execute("SELECT DISTINCT product_id FROM order_allocations WHERE order_id=?", (oid,))}
    con.execute("DELETE FROM order_allocations WHERE order_id=?", (oid,))
    return done


def get_order(con, oid):
    r = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["items"] = [dict(i) for i in con.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (oid,))]
    return d


def set_order_status(con, oid, status):
    if status not in ORDER_STATUSES:
        raise ShopError("bad_status", "Неизвестный статус")
    with tx(con):
        o = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o:
            raise ShopError("not_found", "Заказ не найден", 404)
        if o["status"] == status:
            return get_order(con, oid)
        if o["status"] == "cancelled":
            raise ShopError("cancelled", "Отменённый заказ нельзя вернуть в работу: оформите новый", 409)
        if status == "cancelled":  # возвращаем товар на склад (на те точки, откуда он был взят)
            restored = restore_stock(con, oid, o["number"])
            for it in con.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall():
                if it["product_id"] and it["product_id"] not in restored:  # старые заказы без записи о точках
                    con.execute("UPDATE products SET stock=stock+? WHERE id=?", (it["qty"], it["product_id"]))
        con.execute("UPDATE orders SET status=?, updated_at=? WHERE id=?", (status, now(), oid))
    return get_order(con, oid)


def money(n, cur="сомони"):
    n = float(n)
    s = ("%d" % n) if n == int(n) else ("%.2f" % n).rstrip("0").rstrip(".")
    return "%s %s" % (s, cur)


def order_text(o, cur="сомони"):
    lines = ["%d. %s — %d %s × %s = %s" % (i + 1, it["name"], it["qty"], it["unit"], money(it["price"], ""),
                                          money(it["price"] * it["qty"], cur)) for i, it in enumerate(o["items"])]
    parts = ["Новый заказ №%s" % o["number"], "Имя: %s" % o["name"], "Телефон: %s" % phone_pretty(o["phone"]),
             "Получение: %s" % ("доставка, " + o["address"] if o["delivery"] == "delivery" else "самовывоз")]
    if o["note"]:
        parts.append("Комментарий: %s" % o["note"])
    parts += ["", *lines, ""]
    if o["discount"]:
        parts.append("Скидка (%s): −%s" % (o["promo_code"], money(o["discount"], cur)))
    parts.append("Итого: %s" % money(o["total"], cur))
    parts.append("Источник: %s" % ("Telegram-бот" if o["source"] == "telegram" else "сайт"))
    return "\n".join(parts)


def notify_owner(con, text):
    cid = settings(con).get("owner_chat_id", "")
    return tg.safe_send(cid, text) if cid else False


def notify_customer_status(con, o):
    """Сообщает покупателю в Telegram о смене статуса (если он регистрировался через бота)."""
    if not o.get("user_id"):
        return False
    u = con.execute("SELECT tg_chat_id FROM users WHERE id=?", (o["user_id"],)).fetchone()
    if not u or not u["tg_chat_id"]:
        return False
    return tg.safe_send(u["tg_chat_id"], "Заказ №%s: %s / %s" % (o["number"], STATUS_RU[o["status"]], STATUS_TG[o["status"]]))


# ---------------------------------------------------------------- пользователи и коды
def create_pending(con, kind, email, user_id=None):
    em = norm_email(email)
    if not em:
        raise ShopError("bad_email", "Введите корректный адрес почты")
    key = EMAIL_KEY + em
    con.execute("DELETE FROM pending_auth WHERE expires_at < ?", (now(),))
    # старое ожидание этой почты и вида заменяется новым
    con.execute("DELETE FROM pending_auth WHERE phone=? AND kind=?", (key, kind))
    token = secrets.token_urlsafe(18)
    ts = now()
    con.execute("INSERT INTO pending_auth(token,kind,phone,user_id,expires_at,created_at) VALUES(?,?,?,?,?,?)",
                (token, kind, key, user_id, ts + 15 * 60, ts))
    return token


def pending_get(con, token):
    r = con.execute("SELECT * FROM pending_auth WHERE token=?", (str(token)[:80],)).fetchone()
    if not r or r["expires_at"] < now():
        return None
    return r


def pending_issue_code(con, token):
    code = "%06d" % secrets.randbelow(1_000_000)
    con.execute("UPDATE pending_auth SET code_hash=?, code_expires=?, attempts=0, verified=0 WHERE token=?",
                (hash_code(token, code), now() + 10 * 60, token))
    return code


def pending_verify(con, token, code):
    r = pending_get(con, token)
    if not r:
        raise ShopError("expired", "Время вышло. Начните заново", 410)
    if not r["code_hash"]:
        # код не отправлялся (например, такой почты нет в базе): отвечаем так же, как на неверный код
        con.execute("UPDATE pending_auth SET attempts=attempts+1 WHERE token=?", (token,))
        raise ShopError("wrong_code", "Неверный код", 400)
    if r["code_expires"] < now():
        raise ShopError("code_expired", "Код устарел. Нажмите «Отправить код ещё раз»", 410)
    if r["attempts"] >= 5:
        con.execute("DELETE FROM pending_auth WHERE token=?", (token,))
        raise ShopError("too_many", "Слишком много неверных попыток. Начните заново", 429)
    code = re.sub(r"\D", "", str(code or ""))
    if not hmac.compare_digest(hash_code(token, code), r["code_hash"]):
        con.execute("UPDATE pending_auth SET attempts=attempts+1 WHERE token=?", (token,))
        raise ShopError("wrong_code", "Неверный код", 400)
    con.execute("UPDATE pending_auth SET verified=1 WHERE token=?", (token,))
    return True


def validate_password(pw):
    pw = str(pw or "")
    if len(pw) < 6:
        raise ShopError("weak_password", "Пароль должен быть не короче 6 символов")
    if len(pw) > 100:
        raise ShopError("weak_password", "Пароль слишком длинный")
    return pw


def pending_finish(con, token, password):
    password = validate_password(password)
    with tx(con):
        r = pending_get(con, token)
        if not r or not r["verified"]:
            raise ShopError("not_verified", "Сначала подтвердите код из письма", 409)
        h = generate_password_hash(password)
        if r["kind"] == "register":
            email = r["phone"][len(EMAIL_KEY):]
            if con.execute("SELECT 1 FROM users WHERE lower(email)=?", (email,)).fetchone():
                raise ShopError("exists", "Эта почта уже зарегистрирована. Войдите или восстановите пароль", 409)
            cur = con.execute("INSERT INTO users(name,phone,email,password_hash,created_at,last_login) "
                              "VALUES('',?,?,?,?,?)", (r["phone"], email, h, now(), now()))
            uid = cur.lastrowid
        else:
            uid = r["user_id"]
            con.execute("UPDATE users SET password_hash=?, last_login=? WHERE id=?", (h, now(), uid))
        con.execute("DELETE FROM pending_auth WHERE token=?", (token,))
    return con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def login_key(ident):
    """Что ввёл человек при входе: почта (новые покупатели) или телефон (те, кто регистрировался раньше)."""
    ident = str(ident or "").strip()
    return norm_email(ident) if "@" in ident else norm_phone(ident)


def check_login(con, ident, password):
    key = login_key(ident)
    if "@" in key:
        u = con.execute("SELECT * FROM users WHERE lower(email)=?", (key,)).fetchone()
    else:
        u = con.execute("SELECT * FROM users WHERE phone=?", (key,)).fetchone() if key else None
    # проверка выполняется всегда, чтобы время ответа не выдавало наличие аккаунта
    dummy = "pbkdf2:sha256:600000$x$0000000000000000000000000000000000000000000000000000000000000000"
    ok = check_password_hash(u["password_hash"] if u else dummy, str(password or ""))
    if not u or not ok:
        raise ShopError("bad_login", "Неверная почта или пароль", 401)
    con.execute("UPDATE users SET last_login=? WHERE id=?", (now(), u["id"]))
    return u


def user_dict(u):
    return {"id": u["id"], "name": u["name"] or "", "email": u["email"] or "", "phone": real_phone(u["phone"]),
            "phone_pretty": phone_pretty(u["phone"]), "telegram": bool(u["tg_chat_id"])}


# ---------------------------------------------------------------- статистика
def stats(con, days=30):
    days = max(1, min(int(days), 365))
    since = now() - days * 86400
    base = "FROM orders WHERE status!='cancelled' AND created_at>=?"
    row = con.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) s " + base, (since,)).fetchone()
    n, rev = row["n"], row["s"]
    by_day = {}
    for r in con.execute("SELECT strftime('%Y-%m-%d', created_at, 'unixepoch', 'localtime') d, COUNT(*) n, SUM(total) s "
                         + base + " GROUP BY d", (since,)):
        by_day[r["d"]] = {"orders": r["n"], "revenue": r["s"]}
    series = []
    for i in range(days - 1, -1, -1):
        d = time.strftime("%Y-%m-%d", time.localtime(now() - i * 86400))
        v = by_day.get(d, {"orders": 0, "revenue": 0})
        series.append({"date": d, "orders": v["orders"], "revenue": v["revenue"] or 0})
    top = [dict(r) for r in con.execute(
        "SELECT oi.name name, SUM(oi.qty) qty, SUM(oi.qty*oi.price) revenue FROM order_items oi "
        "JOIN orders o ON o.id=oi.order_id WHERE o.status!='cancelled' AND o.created_at>=? "
        "GROUP BY oi.name ORDER BY revenue DESC LIMIT 8", (since,))]
    low = [dict(r) for r in con.execute(
        "SELECT id,name,stock,unit FROM products WHERE hidden=0 AND stock<=5 ORDER BY stock,name LIMIT 20")]
    return {
        "days": days, "orders": n, "revenue": round(rev, 2), "avg": round(rev / n, 2) if n else 0,
        "new_orders": con.execute("SELECT COUNT(*) FROM orders WHERE status='new'").fetchone()[0],
        "customers": con.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "products": con.execute("SELECT COUNT(*) FROM products").fetchone()[0],
        "series": series, "top": top, "low_stock": low,
    }


# ---------------------------------------------------------------- привязка владельца к боту
def owner_pair_create(con):
    token = secrets.token_urlsafe(16)
    con.execute("INSERT INTO settings(key,value) VALUES('owner_pair_token',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (token,))
    con.execute("INSERT INTO settings(key,value) VALUES('owner_pair_expires',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(now() + 15 * 60),))
    return token


def owner_pair_consume(con, token, chat_id):
    st = {r["key"]: r["value"] for r in con.execute(
        "SELECT key,value FROM settings WHERE key IN ('owner_pair_token','owner_pair_expires')")}
    good = st.get("owner_pair_token", "")
    if not good or not hmac.compare_digest(good, str(token or "")) or int(st.get("owner_pair_expires") or 0) < now():
        return False
    con.execute("INSERT INTO settings(key,value) VALUES('owner_chat_id',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(chat_id),))
    con.execute("UPDATE settings SET value='' WHERE key IN ('owner_pair_token','owner_pair_expires')")
    return True


# ---------------------------------------------------------------- аналитика посетителей
EVENT_TYPES = ("visit", "product", "cart", "checkout")
BOT_RE = re.compile(r"bot|spider|crawl|slurp|facebookexternalhit|preview|headless", re.I)


def ref_host(ref, own_host=""):
    """Откуда пришёл посетитель: «direct» или домен (без пути и параметров)."""
    ref = str(ref or "").strip()
    m = re.match(r"^https?://([^/:?#]+)", ref, re.I)
    if not m:
        return "direct"
    h = m.group(1).lower().lstrip(".")
    if h.startswith("www."):
        h = h[4:]
    if own_host and h == own_host.lower().split(":")[0].replace("www.", ""):
        return "direct"
    if h in ("t.me", "web.telegram.org", "telegram.org"):
        return "telegram"
    if h in ("wa.me", "web.whatsapp.com", "whatsapp.com", "l.wl.co"):
        return "whatsapp"
    if h.endswith("instagram.com"):
        return "instagram"
    if h.endswith("facebook.com") or h == "l.facebook.com":
        return "facebook"
    if "google." in h:
        return "google"
    if "yandex." in h or h == "ya.ru":
        return "yandex"
    return h[:60]


def device_of(declared, ua):
    if declared in ("mobile", "tablet", "desktop"):
        return declared
    ua = str(ua or "")
    if re.search(r"ipad|tablet", ua, re.I):
        return "tablet"
    if re.search(r"mobi|android|iphone", ua, re.I):
        return "mobile"
    return "desktop"


def record_event(con, vid, sid, etype, product_id=None, ref="", device="", lang="", user_id=None):
    if etype not in EVENT_TYPES:
        raise ShopError("bad_event", "Неизвестное событие")
    vid, sid = str(vid or ""), str(sid or "")
    if not (re.fullmatch(r"[A-Za-z0-9_-]{8,40}", vid) and re.fullmatch(r"[A-Za-z0-9_-]{8,40}", sid)):
        raise ShopError("bad_ids", "Некорректный идентификатор")
    pid = int(product_id) if str(product_id or "").isdigit() else None
    con.execute("INSERT INTO events(ts,vid,sid,type,product_id,ref,device,lang,user_id) VALUES(?,?,?,?,?,?,?,?,?)",
                (now(), vid, sid, etype, pid, ref if etype == "visit" else "", device,
                 lang if lang in ("ru", "tg") else "", user_id))


def _block(con, start, end):
    """Показатели за промежуток [start, end)."""
    ev = lambda q, *a: con.execute(q, a).fetchone()[0]
    visitors = ev("SELECT COUNT(DISTINCT vid) FROM events WHERE ts>=? AND ts<?", start, end)
    sessions = ev("SELECT COUNT(DISTINCT sid) FROM events WHERE ts>=? AND ts<?", start, end)
    views = ev("SELECT COUNT(*) FROM events WHERE type='product' AND ts>=? AND ts<?", start, end)
    carts = ev("SELECT COUNT(DISTINCT sid) FROM events WHERE type='cart' AND ts>=? AND ts<?", start, end)
    o = con.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) s FROM orders WHERE status!='cancelled' "
                    "AND created_at>=? AND created_at<?", (start, end)).fetchone()
    newc = ev("SELECT COUNT(*) FROM users WHERE created_at>=? AND created_at<?", start, end)
    return {"visitors": visitors, "sessions": sessions, "product_views": views, "carts": carts,
            "orders": o["n"], "revenue": round(o["s"], 2), "new_customers": newc,
            "conversion": round(100.0 * o["n"] / sessions, 1) if sessions else 0.0}


def _delta(cur, prev):
    if not prev:
        return None if not cur else 100.0
    return round(100.0 * (cur - prev) / prev, 1)


def analytics(con, days=30):
    days = max(7, min(int(days), 365))
    t = now()
    week = 7 * 86400
    cur, prev = _block(con, t - week, t + 1), _block(con, t - 2 * week, t - week)
    compare = {k: {"now": cur[k], "before": prev[k], "delta": _delta(cur[k], prev[k])} for k in cur}
    weeks = []
    for i in range(7, -1, -1):  # 8 «недель» по 7 дней, последняя — текущая
        s, e = t - (i + 1) * week, t - i * week
        b = _block(con, s, e + (1 if i == 0 else 0))
        b["from"] = time.strftime("%d.%m", time.localtime(s))
        b["to"] = time.strftime("%d.%m", time.localtime(e))
        weeks.append(b)
    better = sum(1 for k in ("visitors", "orders", "revenue") if cur[k] > prev[k])
    worse = sum(1 for k in ("visitors", "orders", "revenue") if cur[k] < prev[k])
    verdict = "better" if better > worse else "worse" if worse > better else "same"
    if not any(prev[k] for k in ("visitors", "orders", "revenue")) and not any(cur[k] for k in ("visitors", "orders", "revenue")):
        verdict = "empty"
    since = t - days * 86400
    by_day = {r["d"]: r for r in con.execute(
        "SELECT strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') d, COUNT(DISTINCT vid) v, COUNT(DISTINCT sid) s "
        "FROM events WHERE ts>=? GROUP BY d", (since,))}
    ord_day = {r["d"]: r for r in con.execute(
        "SELECT strftime('%Y-%m-%d', created_at, 'unixepoch', 'localtime') d, COUNT(*) n, SUM(total) s FROM orders "
        "WHERE status!='cancelled' AND created_at>=? GROUP BY d", (since,))}
    series = []
    for i in range(days - 1, -1, -1):
        d = time.strftime("%Y-%m-%d", time.localtime(t - i * 86400))
        v, o = by_day.get(d), ord_day.get(d)
        series.append({"date": d, "visitors": v["v"] if v else 0, "sessions": v["s"] if v else 0,
                       "orders": o["n"] if o else 0, "revenue": (o["s"] or 0) if o else 0})
    q = lambda sql, *a: [dict(r) for r in con.execute(sql, a)]
    sessions = con.execute("SELECT COUNT(DISTINCT sid) FROM events WHERE ts>=?", (since,)).fetchone()[0]
    stage = lambda typ: con.execute("SELECT COUNT(DISTINCT sid) FROM events WHERE type=? AND ts>=?", (typ, since)).fetchone()[0]
    orders_site = con.execute("SELECT COUNT(*) FROM orders WHERE status!='cancelled' AND created_at>=?", (since,)).fetchone()[0]
    funnel = [{"key": "sessions", "value": sessions}, {"key": "product", "value": stage("product")},
              {"key": "cart", "value": stage("cart")}, {"key": "checkout", "value": stage("checkout")},
              {"key": "orders", "value": orders_site}]
    first = {r["vid"]: r["f"] for r in con.execute("SELECT vid, MIN(ts) f FROM events GROUP BY vid")}
    active = [r["vid"] for r in con.execute("SELECT DISTINCT vid FROM events WHERE ts>=?", (since,))]
    new_v = sum(1 for v in active if first.get(v, 0) >= since)
    hours = {r["h"]: r["n"] for r in con.execute(
        "SELECT CAST(strftime('%H', ts, 'unixepoch', 'localtime') AS INTEGER) h, COUNT(DISTINCT sid) n "
        "FROM events WHERE ts>=? GROUP BY h", (since,))}
    return {
        "days": days, "online_now": con.execute("SELECT COUNT(DISTINCT vid) FROM events WHERE ts>=?", (t - 300,)).fetchone()[0],
        "compare": compare, "verdict": verdict, "weeks": weeks, "series": series, "funnel": funnel,
        "sources": q("SELECT ref name, COUNT(DISTINCT sid) n FROM events WHERE type='visit' AND ts>=? GROUP BY ref "
                     "ORDER BY n DESC LIMIT 8", since),
        "devices": q("SELECT device name, COUNT(DISTINCT vid) n FROM events WHERE ts>=? AND device!='' GROUP BY device "
                     "ORDER BY n DESC", since),
        "languages": q("SELECT lang name, COUNT(DISTINCT vid) n FROM events WHERE ts>=? AND lang!='' GROUP BY lang "
                       "ORDER BY n DESC", since),
        "new_vs_returning": {"new": new_v, "returning": max(0, len(active) - new_v)},
        "hours": [{"hour": h, "n": hours.get(h, 0)} for h in range(24)],
        "top_viewed": q("SELECT p.id id, p.name name, COUNT(*) views FROM events e JOIN products p ON p.id=e.product_id "
                        "WHERE e.type='product' AND e.ts>=? GROUP BY p.id ORDER BY views DESC LIMIT 8", since),
    }


def customers_overview(con):
    """Покупатели с активностью: сколько заказов, сколько потратили, когда были и в какой они группе."""
    t = now()
    rows = con.execute(
        "SELECT u.id,u.name,u.email,u.phone,u.created_at,u.last_login,(u.tg_chat_id IS NOT NULL AND u.tg_chat_id!='') tg,"
        "COUNT(CASE WHEN o.status!='cancelled' THEN 1 END) orders,"
        "COALESCE(SUM(CASE WHEN o.status!='cancelled' THEN o.total END),0) spent, MAX(o.created_at) last_order "
        "FROM users u LEFT JOIN orders o ON o.user_id=u.id GROUP BY u.id ORDER BY u.id DESC LIMIT 2000").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["tg"] = bool(d["tg"])
        d["phone_pretty"] = phone_pretty(d["phone"])
        d["phone"] = real_phone(d["phone"])
        d["email"] = d["email"] or ""
        if not d["orders"]:
            d["segment"] = "new" if t - d["created_at"] < 7 * 86400 else "never"
        elif t - (d["last_order"] or 0) <= 30 * 86400:
            d["segment"] = "active"
        else:
            d["segment"] = "sleeping"
        out.append(d)
    seg = {}
    for d in out:
        seg[d["segment"]] = seg.get(d["segment"], 0) + 1
    return out, seg
