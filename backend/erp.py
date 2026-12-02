"""MironShop Склад и касса: учёт остатков, продажи, закупки, клиенты и долги, расходы, отчёты.

Работает в той же базе, что и интернет-магазин: остатки и цены общие.
Страница: /office, API: /office/api/*.
Роли: owner (владелец — всё), seller (продавец — касса, клиенты), storekeeper (кладовщик — склад, закупки, поставщики).
"""
import csv
import os
import io
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from flask import Response, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import services as sv
from db import now, tx
from services import ShopError

METHODS = ("cash", "card", "transfer")
METHOD_RU = {"cash": "Наличные", "card": "Карта", "transfer": "Перевод"}
ROLE_RU = {"owner": "Владелец", "seller": "Продавец", "storekeeper": "Кладовщик"}
EPS = 0.005


def money_s(x):
    x = round(float(x), 2)
    return ("%d" % x) if x == int(x) else ("%.2f" % x)


def r2(x):
    return round(float(x) + 0.0, 2)


def num(v, label, lo=0.0, hi=100_000_000.0, allow_zero=True):
    try:
        x = float(str(v).replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        raise ShopError("bad_number", "%s: введите число" % label)
    if x != x or x < lo or x > hi or (not allow_zero and x <= 0):
        raise ShopError("bad_number", "%s: некорректное значение" % label)
    return r2(x)


def whole(v, label, lo=1, hi=1_000_000):
    try:
        f = float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        raise ShopError("bad_qty", "%s: введите целое число" % label)
    if f != int(f) or int(f) < lo or int(f) > hi:
        raise ShopError("bad_qty", "%s: нужно целое число от %d до %d" % (label, lo, hi))
    return int(f)


PERMS = {"sell": "Оформлять продажи и возвраты", "price": "Менять цены", "product_add": "Добавлять и править товары", "product_delete": "Удалять товары",
         "finance": "Видеть и вести финансы", "reports": "Смотреть отчёты", "stock": "Менять остатки (приход, перемещение, инвентаризация)"}
ROLE_PERMS = {"owner": list(PERMS), "seller": ["sell"], "storekeeper": ["stock", "product_add"]}


def auto_price(cost, pct, step=1):
    """Цена из закупки: закупка + наценка %, округлённая ВВЕРХ до шага (чтобы не уйти в минус на округлении)."""
    import math
    p = float(cost) * (1 + float(pct) / 100.0)
    if step and step > 0:
        p = math.ceil(p / step - 1e-9) * step
    return round(p, 2)


def register(app, get_con, body, rate, save_image=None):
    # ------------------------------------------------------------ доступ
    def me():
        sid = session.get("staff")
        if not sid:
            return None
        u = get_con().execute("SELECT * FROM staff WHERE id=? AND active=1", (sid,)).fetchone()
        if not u:
            session.pop("staff", None)
        elif now() - (u["last_seen"] or 0) >= 30:  # отметка «в системе» (не чаще раза в 30 секунд)
            try:
                get_con().execute("UPDATE staff SET last_seen=? WHERE id=?", (now(), u["id"]))
            except sqlite3.Error:
                pass
        return u

    def perms_of(u):
        if u["role"] == "owner":
            return list(PERMS)
        raw = (u["perms"] or "").strip()
        if raw == "":
            return list(ROLE_PERMS[u["role"]])
        return [p for p in raw.split(",") if p in PERMS]

    def has(u, p):
        return p in perms_of(u)

    def need(*roles):  # need("owner") — только владелец; need() — просто «вошёл в систему»
        u = me()
        if not u:
            raise ShopError("staff_required", "Войдите в систему", 401)
        if roles and u["role"] != "owner":
            raise ShopError("forbidden", "Этот раздел доступен только владельцу", 403)
        return u

    def need_perm(*perms):
        u = me()
        if not u:
            raise ShopError("staff_required", "Войдите в систему", 401)
        if u["role"] != "owner" and not any(has(u, p) for p in perms):
            raise ShopError("forbidden", "У вас нет права на это действие. Попросите владельца включить его", 403)
        return u

    def log(u, action, detail="", branch=None):
        try:
            get_con().execute("INSERT INTO audit(ts,staff_id,branch_id,action,detail) VALUES(?,?,?,?,?)",
                              (now(), u["id"] if u else None, branch if branch is not None else (u["branch_id"] if u else None), action, str(detail)[:500]))
        except sqlite3.Error:
            pass

    def first_branch(con):
        r = con.execute("SELECT MIN(id) FROM branches WHERE active=1").fetchone()
        return r[0] if r and r[0] else None

    def branch_of(u):
        """Точка, на которой выполняется операция (продажа, приход…). Владелец выбирает её слева, остальные привязаны к своей."""
        con = get_con()
        if u["role"] == "owner":
            bid = session.get("branch")
            if bid is None:
                bid = first_branch(con)
                session["branch"] = bid
            if not bid:
                raise ShopError("pick_branch", "Для этой операции выберите конкретную точку слева (не «Все точки»)")
        else:
            bid = u["branch_id"]
        b = con.execute("SELECT id FROM branches WHERE id=? AND active=1", (bid,)).fetchone() if bid else None
        if not b:
            raise ShopError("no_branch", "Вам не назначена точка. Попросите владельца назначить магазин или склад", 403)
        return b["id"]

    def scope(u):
        """Для просмотра: id точки, либо None = все точки (только владелец)."""
        if u["role"] == "owner":
            bid = session.get("branch")
            return int(bid) if bid else (None if bid == 0 else first_branch(get_con()))
        return u["branch_id"] or -1

    def can_cost(u):
        return u["role"] == "owner" or has(u, "price") or has(u, "stock")

    def tz_offset(con):
        r = con.execute("SELECT value FROM settings WHERE key='tz_offset'").fetchone()
        try:
            return int(float(r["value"])) if r else 5  # Таджикистан UTC+5
        except ValueError:
            return 5

    def period(con):
        """from/to (ГГГГ-ММ-ДД, по местному времени) -> метки времени [start, end)."""
        off = tz_offset(con)
        a = request.args

        def parse(s, default):
            try:
                d = datetime.strptime(s, "%Y-%m-%d")
            except (TypeError, ValueError):
                return default
            return int(d.replace(tzinfo=timezone.utc).timestamp()) - off * 3600
        today0 = (now() + off * 3600) // 86400 * 86400 - off * 3600
        start = parse(a.get("from"), today0)
        end = parse(a.get("to"), today0) + 86400
        if end <= start:
            end = start + 86400
        if end - start > 800 * 86400:
            raise ShopError("bad_period", "Период слишком большой (не больше 2 лет)")
        return start, end, off

    def page_args(default=50):
        try:
            page = max(1, min(int(request.args.get("page") or 1), 5000))
            per = max(1, min(int(request.args.get("per") or default), 200))
        except ValueError:
            raise ShopError("bad_filter", "Некорректный номер страницы")
        return page, per

    def user_dict(u):
        return {"id": u["id"], "username": u["username"], "name": u["name"] or u["username"], "role": u["role"],
                "role_ru": ROLE_RU[u["role"]], "perms": perms_of(u), "perms_ru": [PERMS[x] for x in perms_of(u)]}

    # ------------------------------------------------------------ вход
    @app.post("/office/api/login")
    def office_login():
        con = get_con()
        d = body()
        username = sv.clean(d.get("username"), 60).lower()
        rate("office_login", 10, 900)
        rate("office_login_user", 12, 1800, username or "-")
        pw = str(d.get("password") or "")
        dummy = "pbkdf2:sha256:600000$x$0000000000000000000000000000000000000000000000000000000000000000"
        u = con.execute("SELECT * FROM staff WHERE username=? AND active=1", (username,)).fetchone()
        ok = check_password_hash(u["password_hash"] if u else dummy, pw)
        if not (u and ok):
            # владелец магазина входит со своим логином и паролем от админ-панели
            a = con.execute("SELECT * FROM admins WHERE lower(username)=?", (username,)).fetchone()
            ok2 = check_password_hash(a["password_hash"] if a else dummy, pw)
            if not (a and ok2):
                raise ShopError("bad_login", "Неверный логин или пароль", 401)
            key = "@" + a["username"].lower()
            u = con.execute("SELECT * FROM staff WHERE username=?", (key,)).fetchone()
            if u:
                con.execute("UPDATE staff SET password_hash=?, active=1, role='owner' WHERE id=?", (a["password_hash"], u["id"]))
            else:
                con.execute("INSERT INTO staff(username,password_hash,name,role,active,created_at) VALUES(?,?,?,?,1,?)",
                            (key, a["password_hash"], "Владелец", "owner", now()))
            u = con.execute("SELECT * FROM staff WHERE username=?", (key,)).fetchone()
        want = d.get("branch_id")  # магазин, выбранный на экране входа
        if want not in (None, ""):
            want = int(want or 0)
            if u["role"] != "owner" and not con.execute("SELECT 1 FROM branches WHERE id=? AND active=1 AND (id=? OR parent_id=?)", (u["branch_id"], want, want)).fetchone():
                raise ShopError("bad_login", "Неверный магазин, логин или пароль", 401)
        session["staff"] = u["id"]
        session.permanent = False
        if u["role"] == "owner":
            session["branch"] = want if want not in (None, "") else first_branch(con)
        log(u, "Вход в систему", "")
        return jsonify(user=user_dict(u))

    @app.get("/office/api/public/branches")
    def public_branches():
        rows = get_con().execute("SELECT id,name,kind,parent_id FROM branches WHERE active=1 ORDER BY id").fetchall()
        return jsonify(branches=[dict(r) for r in rows])

    @app.post("/office/api/logout")
    def office_logout():
        session.pop("staff", None)
        session.pop("branch", None)
        return jsonify(ok=True)

    @app.get("/office/api/me")
    def office_me():
        u = me()
        if not u:
            return jsonify(user=None)
        con = get_con()
        shop = {r["key"]: r["value"] for r in con.execute(
            "SELECT key,value FROM settings WHERE key IN ('shop_name','phone','address','currency_ru')")}
        if u["role"] == "owner":
            branches = [dict(r) for r in con.execute("SELECT id,name,kind FROM branches WHERE active=1 ORDER BY id")]
            cur = scope(u)
        else:
            branches = [dict(r) for r in con.execute("SELECT id,name,kind FROM branches WHERE id=?", (u["branch_id"],))]
            cur = u["branch_id"]
        return jsonify(user=user_dict(u), shop=shop, branches=branches, branch=cur or 0)

    @app.post("/office/api/branch")
    def office_set_branch():
        need("owner")
        bid = body().get("branch_id")
        if not bid:
            session["branch"] = 0
            return jsonify(branch=0)
        if not get_con().execute("SELECT 1 FROM branches WHERE id=? AND active=1", (int(bid),)).fetchone():
            raise ShopError("not_found", "Точка не найдена", 404)
        session["branch"] = int(bid)
        return jsonify(branch=int(bid))

    @app.get("/office/api/branches")
    def branches_list():
        u = need()
        rows = get_con().execute("SELECT id,name,kind,active,parent_id FROM branches ORDER BY id").fetchall()
        if u["role"] != "owner":
            rows = [r for r in rows if r["active"]]
        return jsonify(branches=[dict(r) for r in rows])

    @app.post("/office/api/branches")
    def branches_create():
        need("owner")
        d = body()
        name = sv.clean(d.get("name"), 60)
        if not name:
            n = get_con().execute("SELECT COUNT(*) FROM branches WHERE kind='shop'").fetchone()[0] + 1
            name = "Магазин №%d" % n if d.get("kind", "shop") == "shop" else "Склад №%d" % n
        kind = d.get("kind") if d.get("kind") in ("shop", "warehouse") else "shop"
        con = get_con()
        parent = int(d["parent_id"]) if d.get("parent_id") else None
        cur = con.execute("INSERT INTO branches(name,kind,active,created_at,parent_id) VALUES(?,?,1,?,?)", (name, kind, now(), parent))
        wid = None
        if kind == "shop" and d.get("with_warehouse"):  # у каждого магазина свой склад
            n = name.replace("Магазин", "Склад", 1) if name.startswith("Магазин") else "Склад: " + name
            wid = con.execute("INSERT INTO branches(name,kind,active,created_at,parent_id) VALUES(?,?,1,?,?)", (n, "warehouse", now(), cur.lastrowid)).lastrowid
        log(need("owner"), "Добавлена точка", name)
        return jsonify(id=cur.lastrowid, warehouse_id=wid), 201

    @app.put("/office/api/branches/<int:bid>")
    def branches_update(bid):
        need("owner")
        con = get_con()
        row = con.execute("SELECT * FROM branches WHERE id=?", (bid,)).fetchone()
        if not row:
            raise ShopError("not_found", "Точка не найдена", 404)
        d = body()
        name = sv.clean(d.get("name", row["name"]), 60) or row["name"]
        kind = d.get("kind") if d.get("kind") in ("shop", "warehouse") else row["kind"]
        active = row["active"] if "active" not in d else (1 if d["active"] else 0)
        if not active:
            if con.execute("SELECT COUNT(*) FROM branches WHERE active=1 AND id!=?", (bid,)).fetchone()[0] == 0:
                raise ShopError("last_branch", "Нельзя отключить последнюю точку")
            if con.execute("SELECT 1 FROM branch_stock WHERE branch_id=? AND qty>0 LIMIT 1", (bid,)).fetchone():
                raise ShopError("has_stock", "На этой точке есть товар. Сначала перенесите остатки на другую точку", 409)
        parent = row["parent_id"] if "parent_id" not in d else (int(d["parent_id"]) if d.get("parent_id") else None)
        con.execute("UPDATE branches SET name=?, kind=?, active=?, parent_id=? WHERE id=?", (name, kind, active, parent, bid))
        return jsonify(ok=True)

    @app.post("/office/api/password")
    def office_password():
        u = need()
        d = body()
        con = get_con()
        if u["username"].startswith("@"):
            raise ShopError("owner_pw", "Пароль владельца меняется в админ-панели (Настройки)")
        if not check_password_hash(u["password_hash"], str(d.get("old") or "")):
            raise ShopError("bad_login", "Текущий пароль неверный", 401)
        new = str(d.get("new") or "")
        if len(new) < 8:
            raise ShopError("weak_password", "Новый пароль должен быть не короче 8 символов")
        con.execute("UPDATE staff SET password_hash=? WHERE id=?", (generate_password_hash(new), u["id"]))
        return jsonify(ok=True)

    # ------------------------------------------------------------ сотрудники
    @app.get("/office/api/staff")
    def staff_list():
        need("owner")
        rows = get_con().execute("SELECT s.id,s.username,s.name,s.role,s.active,s.created_at,s.branch_id,s.perms,b.name AS branch FROM staff s "
                                 "LEFT JOIN branches b ON b.id=s.branch_id ORDER BY s.role='owner' DESC, s.id").fetchall()
        return jsonify(staff=[dict(r, role_ru=ROLE_RU[r["role"]], branch=r["branch"] or "все точки", perms=perms_of(r)) for r in rows], all_perms=PERMS)

    def perms_value(d):
        if "perms" not in d:
            return None
        p = d.get("perms")
        if not isinstance(p, list):
            raise ShopError("bad_perms", "Некорректные права")
        p = [x for x in p if x in PERMS]
        return ",".join(p) if p else "-"

    def staff_branch(con, d, role, current=None):
        if role == "owner":
            return None
        bid = d.get("branch_id", current)
        if bid in (None, ""):
            bid = first_branch(con)
        if not con.execute("SELECT 1 FROM branches WHERE id=? AND active=1", (int(bid),)).fetchone():
            raise ShopError("no_branch", "Выберите точку, на которой работает сотрудник")
        return int(bid)

    @app.post("/office/api/staff")
    def staff_create():
        need("owner")
        d = body()
        con = get_con()
        username = sv.clean(d.get("username"), 30).lower()
        if not re.fullmatch(r"[a-z0-9._-]{3,30}", username):
            raise ShopError("bad_username", "Логин: 3–30 латинских букв, цифр, точка, дефис или подчёркивание")
        role = d.get("role")
        if role not in ("seller", "storekeeper", "owner"):
            raise ShopError("bad_role", "Выберите должность")
        pw = str(d.get("password") or "")
        if len(pw) < 8:
            raise ShopError("weak_password", "Пароль должен быть не короче 8 символов")
        try:
            cur = con.execute("INSERT INTO staff(username,password_hash,name,role,active,created_at,branch_id,perms) VALUES(?,?,?,?,1,?,?,?)",
                              (username, generate_password_hash(pw), sv.clean(d.get("name"), 60), role, now(), staff_branch(con, d, role), perms_value(d) or ""))
            log(get_con() and me(), "Создан сотрудник", "%s (%s)" % (username, ROLE_RU[role]))
        except sqlite3.IntegrityError:
            raise ShopError("exists", "Такой логин уже есть", 409)
        return jsonify(id=cur.lastrowid), 201

    @app.put("/office/api/staff/<int:sid>")
    def staff_update(sid):
        owner = need("owner")
        d = body()
        con = get_con()
        row = con.execute("SELECT * FROM staff WHERE id=?", (sid,)).fetchone()
        if not row:
            raise ShopError("not_found", "Сотрудник не найден", 404)
        sets, args = [], []
        if "name" in d:
            sets.append("name=?"); args.append(sv.clean(d.get("name"), 60))
        if "role" in d or "branch_id" in d:
            role = d.get("role", row["role"])
            if role not in ("seller", "storekeeper", "owner"):
                raise ShopError("bad_role", "Выберите должность")
            sets.append("role=?"); args.append(role)
            sets.append("branch_id=?"); args.append(staff_branch(con, d, role, row["branch_id"]))
        if "active" in d:
            sets.append("active=?"); args.append(1 if d["active"] else 0)
        if "perms" in d:
            sets.append("perms=?"); args.append(perms_value(d))
        if d.get("password"):
            if len(str(d["password"])) < 8:
                raise ShopError("weak_password", "Пароль должен быть не короче 8 символов")
            if row["username"].startswith("@"):
                raise ShopError("owner_pw", "Пароль владельца меняется в админ-панели")
            sets.append("password_hash=?"); args.append(generate_password_hash(str(d["password"])))
        if sid == owner["id"] and (d.get("active") is False or ("role" in d and d["role"] != "owner")):
            raise ShopError("self", "Нельзя отключить или понизить самого себя")
        if sets:
            con.execute("UPDATE staff SET %s WHERE id=?" % ",".join(sets), args + [sid])
            log(owner, "Изменён сотрудник", "%s: %s" % (row["username"], ", ".join(x.split("=")[0] for x in sets)))
        return jsonify(ok=True)

    # ------------------------------------------------------------ остатки по точкам
    def change_stock(con, branch_id, pid, delta, reason, ref="", note="", staff_id=None, ts=None):
        """Единственное место, где меняется остаток: точка + общий остаток на сайте + журнал движения. Вызывать внутри транзакции."""
        ts = ts or now()
        con.execute("INSERT OR IGNORE INTO branch_stock(branch_id,product_id,qty) VALUES(?,?,0)", (branch_id, pid))
        ok = con.execute("UPDATE branch_stock SET qty=qty+? WHERE branch_id=? AND product_id=? AND qty+?>=0", (delta, branch_id, pid, delta)).rowcount
        if not ok:
            have = con.execute("SELECT qty FROM branch_stock WHERE branch_id=? AND product_id=?", (branch_id, pid)).fetchone()["qty"]
            name = con.execute("SELECT name FROM products WHERE id=?", (pid,)).fetchone()
            raise ShopError("no_stock", "«%s»: на этой точке только %d" % (name["name"] if name else "товар", have), 409)
        con.execute("UPDATE products SET stock=stock+?, updated_at=? WHERE id=?", (delta, ts, pid))
        after = con.execute("SELECT qty FROM branch_stock WHERE branch_id=? AND product_id=?", (branch_id, pid)).fetchone()["qty"]
        con.execute("INSERT INTO stock_moves(ts,product_id,delta,after,reason,ref,note,staff_id,branch_id) VALUES(?,?,?,?,?,?,?,?,?)",
                    (ts, pid, delta, after, reason, ref, note, staff_id, branch_id))
        return after

    def branch_qty(con, branch_id, pid):
        r = con.execute("SELECT qty FROM branch_stock WHERE branch_id=? AND product_id=?", (branch_id, pid)).fetchone()
        return r["qty"] if r else 0

    # ------------------------------------------------------------ товары и поиск
    PROD_COLS = "id,name,sku,barcode,price,cost,price_min,price_max,min_stock,image,stock,unit,category_id,brand,hidden"

    def prod_out(r, u, qty=None):
        d = {"id": r["id"], "name": r["name"], "sku": r["sku"] or "", "barcode": r["barcode"] or "", "price": r["price"], "price_min": r["price_min"], "price_max": r["price_max"],
             "min_stock": r["min_stock"], "image": r["image"] or "", "stock": r["stock"] if qty is None else qty,
             "unit": r["unit"], "category_id": r["category_id"], "brand": r["brand"], "hidden": bool(r["hidden"])}
        if can_cost(u):
            d["cost"] = r["cost"]
        return d

    def fetch_products(con, ids, u, branch=None, breakdown=False):
        """branch=id — остаток этой точки; branch=None — общий остаток (только владелец), при breakdown ещё и по точкам."""
        if not ids:
            return []
        mark = ",".join("?" * len(ids))
        rows = {r["id"]: r for r in con.execute("SELECT %s FROM products WHERE id IN (%s)" % (PROD_COLS, mark), ids)}
        qty = {}
        if branch:
            qty = {r["product_id"]: r["qty"] for r in con.execute("SELECT product_id,qty FROM branch_stock WHERE branch_id=? AND product_id IN (%s)" % mark, [branch] + list(ids))}
        by = {}
        if breakdown and not branch and u["role"] == "owner":
            for r in con.execute("SELECT product_id,branch_id,qty FROM branch_stock WHERE qty>0 AND product_id IN (%s)" % mark, ids):
                by.setdefault(r["product_id"], {})[str(r["branch_id"])] = r["qty"]
        out = []
        for i in ids:
            if i in rows:
                d = prod_out(rows[i], u, qty.get(i, 0) if branch else None)
                if breakdown and not branch:
                    d["by_branch"] = by.get(i, {})
                out.append(d)
        return out

    @app.get("/office/api/pos/search")
    def pos_search():
        u = need_perm("sell", "stock")
        con = get_con()
        q = request.args.get("q", "").strip()[:100]
        if not q:
            return jsonify(products=[])
        bid = branch_of(u)
        exact = con.execute("SELECT id FROM products WHERE sku=? OR barcode=? LIMIT 1", (q, q)).fetchone()  # штрихкод/артикул
        if exact:
            return jsonify(products=fetch_products(con, [exact["id"]], u, bid), exact=True)
        res = sv.catalog(con, q=q, per=20, include_hidden=True, count=False, sort="pop")
        return jsonify(products=fetch_products(con, [p["id"] for p in res["products"]], u, bid))

    @app.get("/office/api/products")
    def office_products():
        u = need_perm("sell", "stock", "price", "product_add")
        con = get_con()
        a = request.args
        page, per = page_args(50)
        try:
            cat = int(a.get("cat") or 0)
        except ValueError:
            cat = 0
        sc = scope(u)
        res = sv.catalog(con, q=a.get("q", "")[:100], cat=cat, page=page, per=per, include_hidden=True, branch=sc,
                         low=a.get("low") == "1", count=True, sort=a.get("sort", "new") if a.get("sort") in ("new", "cheap", "exp", "pop") else "new")
        out = {"products": fetch_products(con, [p["id"] for p in res["products"]], u, sc, breakdown=a.get("all") == "1"), "total": res["total"],
               "page": res["page"], "more": res["more"], "per": per, "branch": sc or 0}
        out["categories"] = [dict(r) for r in con.execute("SELECT id,name_ru FROM categories ORDER BY sort,id")]
        return jsonify(out)

    def product_fields(d, partial):
        out = {}
        name = sv.clean(d.get("name"), 200)
        if not partial or "name" in d:
            if not name:
                raise ShopError("bad_name", "Введите название товара")
            out["name"] = name
        if not partial or "price" in d:
            out["price"] = num(d.get("price"), "Цена продажи")
        if "cost" in d:
            out["cost"] = num(d.get("cost") or 0, "Закупочная цена")
        for k, label in (("price_min", "Минимальная цена"), ("price_max", "Максимальная цена")):
            if k in d:
                out[k] = num(d.get(k) or 0, label)
        if out.get("price_min") and out.get("price_max") and out["price_min"] > out["price_max"]:
            raise ShopError("bad_limits", "Минимальная цена не может быть больше максимальной")
        if "min_stock" in d:
            out["min_stock"] = whole(d.get("min_stock") or 0, "Минимальный остаток", 0, 1_000_000)
        if "barcode" in d:
            out["barcode"] = sv.clean(d.get("barcode"), 60) or None
        if "image" in d:
            im = sv.clean(d.get("image"), 300)
            out["image"] = im if (im.startswith("/uploads/") or im.startswith("https://") or im.startswith("http://") or not im) else ""
        if "sku" in d:
            out["sku"] = sv.clean(d.get("sku"), 60) or None
        if "unit" in d:
            out["unit"] = sv.clean(d.get("unit"), 20) or "шт."
        if "brand" in d:
            out["brand"] = sv.clean(d.get("brand"), 60)
        if "category_id" in d:
            c = d.get("category_id")
            out["category_id"] = int(c) if str(c).isdigit() else None
        if "hidden" in d:
            out["hidden"] = 1 if d.get("hidden") else 0
        return out

    @app.post("/office/api/products")
    def office_product_create():
        u = need_perm("product_add")
        con = get_con()
        d = body()
        f = product_fields(d, False)
        f.setdefault("cost", 0)
        stock = whole(d.get("stock") or 0, "Остаток", 0, 10_000_000) if d.get("stock") not in (None, "") else 0
        bid = branch_of(u) if stock else None
        ts = now()
        try:
            with tx(con):
                cols = list(f) + ["stock", "created_at", "updated_at"]
                cur = con.execute("INSERT INTO products(%s) VALUES(%s)" % (",".join(cols), ",".join("?" * len(cols))),
                                  list(f.values()) + [0, ts, ts])
                pid = cur.lastrowid
                if stock:
                    change_stock(con, bid, pid, stock, "initial", note="Начальный остаток", staff_id=u["id"], ts=ts)
        except sqlite3.IntegrityError:
            raise ShopError("sku_exists", "Товар с таким артикулом уже есть", 409)
        sv.refresh_search(con, pid)
        return jsonify(product=fetch_products(con, [pid], u, bid)[0]), 201

    @app.put("/office/api/products/<int:pid>")
    def office_product_update(pid):
        u = need_perm("product_add", "price")
        con = get_con()
        if not con.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
            raise ShopError("not_found", "Товар не найден", 404)
        f = product_fields(body(), True)
        if f:
            f["updated_at"] = now()
            try:
                con.execute("UPDATE products SET %s WHERE id=?" % ",".join("%s=?" % k for k in f), list(f.values()) + [pid])
            except sqlite3.IntegrityError:
                raise ShopError("sku_exists", "Товар с таким артикулом уже есть", 409)
            sv.refresh_search(con, pid)
        return jsonify(product=fetch_products(con, [pid], u, scope(u))[0])

    # ------------------------------------------------------------ контрагенты
    BAL_CUSTOMER = ("(COALESCE((SELECT SUM(total) FROM sales s WHERE s.partner_id=p.id AND s.status='done'),0)"
                    " - COALESCE((SELECT SUM(total) FROM sale_returns rt WHERE rt.partner_id=p.id),0)"
                    " - COALESCE((SELECT SUM(CASE y.direction WHEN 'in' THEN y.amount ELSE -y.amount END) FROM payments y WHERE y.partner_id=p.id),0))")
    BAL_SUPPLIER = ("(COALESCE((SELECT SUM(total) FROM receipts r WHERE r.partner_id=p.id),0)"
                    " - COALESCE((SELECT SUM(CASE y.direction WHEN 'out' THEN y.amount ELSE -y.amount END) FROM payments y WHERE y.partner_id=p.id),0))")

    def kind_roles(kind):
        if kind not in ("customer", "supplier"):
            raise ShopError("bad_kind", "Некорректный тип")
        return ("sell",) if kind == "customer" else ("stock",)

    @app.get("/office/api/partners")
    def partners_list():
        kind = request.args.get("kind", "customer")
        need_perm(*kind_roles(kind))
        con = get_con()
        page, per = page_args(50)
        q = request.args.get("q", "").strip()[:60]
        cond, args = "p.kind=?", [kind]
        if q:
            like = "%" + q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            cond += " AND (lower(p.name) LIKE ? ESCAPE '\\' OR p.phone LIKE ? ESCAPE '\\')"
            args += [like, like]
        if request.args.get("debt") == "1":
            cond += " AND %s > 0.005" % (BAL_CUSTOMER if kind == "customer" else BAL_SUPPLIER)
        bal = BAL_CUSTOMER if kind == "customer" else BAL_SUPPLIER
        total = con.execute("SELECT COUNT(*) FROM partners p WHERE " + cond, args).fetchone()[0]
        rows = con.execute("SELECT p.id,p.name,p.phone,p.note,%s AS balance FROM partners p WHERE %s ORDER BY p.name LIMIT ? OFFSET ?"
                           % (bal, cond), args + [per, (page - 1) * per]).fetchall()
        return jsonify(partners=[dict(r, balance=r2(r["balance"])) for r in rows], total=total, page=page, per=per,
                       more=page * per < total)

    @app.post("/office/api/partners")
    def partners_create():
        d = body()
        kind = d.get("kind", "customer")
        need_perm(*kind_roles(kind))
        name = sv.clean(d.get("name"), 100)
        if not name:
            raise ShopError("bad_name", "Введите имя или название")
        cur = get_con().execute("INSERT INTO partners(kind,name,phone,note,created_at) VALUES(?,?,?,?,?)",
                                (kind, name, sv.clean(d.get("phone"), 30), sv.clean(d.get("note"), 300), now()))
        return jsonify(id=cur.lastrowid, name=name), 201

    @app.put("/office/api/partners/<int:pid>")
    def partners_update(pid):
        con = get_con()
        row = con.execute("SELECT * FROM partners WHERE id=?", (pid,)).fetchone()
        if not row:
            raise ShopError("not_found", "Не найдено", 404)
        need_perm(*kind_roles(row["kind"]))
        d = body()
        name = sv.clean(d.get("name", row["name"]), 100)
        if not name:
            raise ShopError("bad_name", "Введите имя или название")
        con.execute("UPDATE partners SET name=?, phone=?, note=? WHERE id=?",
                    (name, sv.clean(d.get("phone", row["phone"]), 30), sv.clean(d.get("note", row["note"]), 300), pid))
        return jsonify(ok=True)

    @app.get("/office/api/partners/<int:pid>")
    def partners_card(pid):
        con = get_con()
        row = con.execute("SELECT p.*, %s AS cb, %s AS sb FROM partners p WHERE p.id=?" % (BAL_CUSTOMER, BAL_SUPPLIER), (pid,)).fetchone()
        if not row:
            raise ShopError("not_found", "Не найдено", 404)
        need_perm(*kind_roles(row["kind"]))
        ops = []
        if row["kind"] == "customer":
            for r in con.execute("SELECT id,number,ts,total,status FROM sales WHERE partner_id=? ORDER BY ts DESC LIMIT 60", (pid,)):
                ops.append({"type": "sale", "id": r["id"], "ts": r["ts"], "amount": r["total"], "label": "Продажа №" + r["number"]
                            + (" (отменена)" if r["status"] == "void" else "")})
        else:
            for r in con.execute("SELECT id,number,ts,total FROM receipts WHERE partner_id=? ORDER BY ts DESC LIMIT 60", (pid,)):
                ops.append({"type": "receipt", "id": r["id"], "ts": r["ts"], "amount": r["total"], "label": "Приход №" + r["number"]})
        for r in con.execute("SELECT ts,direction,amount,method,note FROM payments WHERE partner_id=? ORDER BY ts DESC LIMIT 60", (pid,)):
            ops.append({"type": "payment", "ts": r["ts"], "amount": r["amount"],
                        "label": ("Оплата получена" if r["direction"] == "in" else "Оплата выдана") + ", " + METHOD_RU.get(r["method"], r["method"])
                        + (" — " + r["note"] if r["note"] else "")})
        ops.sort(key=lambda o: -o["ts"])
        bal = row["cb"] if row["kind"] == "customer" else row["sb"]
        return jsonify(partner={"id": row["id"], "kind": row["kind"], "name": row["name"], "phone": row["phone"], "note": row["note"],
                                "balance": r2(bal)}, operations=ops[:80])

    @app.post("/office/api/partners/<int:pid>/payment")
    def partners_payment(pid):
        con = get_con()
        row = con.execute("SELECT * FROM partners WHERE id=?", (pid,)).fetchone()
        if not row:
            raise ShopError("not_found", "Не найдено", 404)
        u = need_perm(*kind_roles(row["kind"]))
        d = body()
        amount = num(d.get("amount"), "Сумма", 0, 100_000_000, allow_zero=False)
        method = d.get("method") if d.get("method") in METHODS else "cash"
        con.execute("INSERT INTO payments(ts,staff_id,partner_id,direction,amount,method,note,branch_id) VALUES(?,?,?,?,?,?,?,?)",
                    (now(), u["id"], pid, "in" if row["kind"] == "customer" else "out", amount, method, sv.clean(d.get("note"), 200),
                     branch_of(u) if u["role"] != "owner" else (scope(u))))
        return jsonify(ok=True), 201

    # ------------------------------------------------------------ продажи
    def new_number(con, table, prefix, rid):
        n = "%s%06d" % (prefix, rid)
        con.execute("UPDATE %s SET number=? WHERE id=?" % table, (n, rid))
        return n

    def read_lines(d, label):
        items = d.get("items")
        if not isinstance(items, list) or not items:
            raise ShopError("empty", "%s: добавьте хотя бы один товар" % label)
        if len(items) > 300:
            raise ShopError("too_many", "Слишком много позиций (не больше 300)")
        return items

    @app.post("/office/api/sales")
    def sale_create():
        u = need_perm("sell")
        con = get_con()
        d = body()
        rate("office_sale", 120, 60, str(u["id"]))
        lines = read_lines(d, "Продажа")
        bid = branch_of(u)
        partner_id = None
        if d.get("partner_id"):
            p = con.execute("SELECT id FROM partners WHERE id=? AND kind='customer'", (int(d["partner_id"]),)).fetchone()
            if not p:
                raise ShopError("no_partner", "Клиент не найден")
            partner_id = p["id"]
        method = d.get("method") if d.get("method") in METHODS else "cash"
        discount = num(d.get("discount") or 0, "Скидка")
        ts = now()
        with tx(con):
            parsed, subtotal, cost_total = [], 0.0, 0.0
            for it in lines:
                pid = int(it.get("product_id") or 0)
                qty = whole(it.get("qty"), "Количество")
                row = con.execute("SELECT id,name,unit,price,cost,stock,price_min,price_max FROM products WHERE id=?", (pid,)).fetchone()
                if not row:
                    raise ShopError("no_product", "Товар не найден")
                price = num(it["price"], "Цена", allow_zero=False) if it.get("price") not in (None, "") else row["price"]
                if not has(u, "price") and ((row["price_min"] and price + EPS < row["price_min"]) or (row["price_max"] and price > row["price_max"] + EPS)):
                    lo, hi = row["price_min"] or 0, row["price_max"] or 0
                    raise ShopError("price_limit", "«%s»: цена должна быть %s" % (row["name"], ("от %s до %s" % (money_s(lo), money_s(hi))) if lo and hi else ("не ниже %s" % money_s(lo)) if lo else ("не выше %s" % money_s(hi))), 403)
                if row["cost"] > 0 and price + EPS < row["cost"] and not has(u, "price"):
                    raise ShopError("below_cost", "«%s»: цена ниже закупочной (%s) — это продажа в минус. Обратитесь к владельцу" % (row["name"], money_s(row["cost"])), 403)
                parsed.append((pid, row["name"], row["unit"], qty, price, row["cost"]))
                subtotal += qty * price
                cost_total += qty * row["cost"]
            subtotal = r2(subtotal)
            if discount > subtotal:
                raise ShopError("bad_discount", "Скидка больше суммы продажи")
            total = r2(subtotal - discount)
            if not has(u, "price") and cost_total > 0 and total + EPS < cost_total:
                raise ShopError("below_cost", "Продажа ниже закупочной цены. Это может сделать только сотрудник с правом «Менять цены»", 403)
            paid = total if d.get("paid") in (None, "") else num(d.get("paid"), "Оплачено")
            if paid > total + EPS:
                raise ShopError("overpaid", "Оплата больше суммы чека")
            if total - paid > EPS and not partner_id:
                raise ShopError("need_partner", "Чтобы продать в долг, выберите клиента")
            cur = con.execute("INSERT INTO sales(number,ts,staff_id,partner_id,branch_id,total,paid,cost,method,note,discount) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                              ("t" + secrets.token_hex(6), ts, u["id"], partner_id, bid, total, paid, r2(cost_total), method,
                               sv.clean(d.get("note"), 200), discount))
            sid = cur.lastrowid
            number = new_number(con, "sales", "", sid)
            for pid, name, unit, qty, price, cost in parsed:
                con.execute("INSERT INTO sale_items(sale_id,product_id,name,unit,qty,price,cost) VALUES(?,?,?,?,?,?,?)",
                            (sid, pid, name, unit, qty, price, cost))
                change_stock(con, bid, pid, -qty, "sale", number, "", u["id"], ts)
            if paid > EPS:
                con.execute("INSERT INTO payments(ts,staff_id,partner_id,direction,amount,method,sale_id,branch_id) VALUES(?,?,?,?,?,?,?,?)",
                            (ts, u["id"], partner_id, "in", paid, method, sid, bid))
        return jsonify(sale=sale_detail(con, sid)), 201

    def sale_detail(con, sid):
        s = con.execute("SELECT s.*, st.name AS staff_name, st.username AS staff_user, p.name AS partner_name, b.name AS branch_name "
                        "FROM sales s LEFT JOIN staff st ON st.id=s.staff_id LEFT JOIN partners p ON p.id=s.partner_id LEFT JOIN branches b ON b.id=s.branch_id WHERE s.id=?", (sid,)).fetchone()
        if not s:
            raise ShopError("not_found", "Чек не найден", 404)
        items = [dict(r) for r in con.execute("SELECT product_id,name,unit,qty,price FROM sale_items WHERE sale_id=? ORDER BY id", (sid,))]
        back = {r["product_id"]: r["q"] for r in con.execute("SELECT ri.product_id, SUM(ri.qty) q FROM return_items ri JOIN sale_returns rt ON rt.id=ri.return_id WHERE rt.sale_id=? GROUP BY ri.product_id", (sid,))}
        for it in items:  # возвращённое распределяется по строкам чека по порядку
            take = min(it["qty"], back.get(it["product_id"], 0)); it["returned"] = take
            if it["product_id"] in back:
                back[it["product_id"]] -= take
        rets = [dict(r) for r in con.execute("SELECT number,ts,total,refund FROM sale_returns WHERE sale_id=? ORDER BY ts", (sid,))]
        return {"id": s["id"], "number": s["number"], "ts": s["ts"], "total": s["total"], "paid": s["paid"], "debt": r2(s["total"] - s["paid"]),
                "discount": s["discount"], "method": s["method"], "method_ru": METHOD_RU.get(s["method"], s["method"]), "status": s["status"],
                "note": s["note"], "seller": s["staff_name"] or s["staff_user"], "staff_id": s["staff_id"], "partner_id": s["partner_id"], "branch_id": s["branch_id"], "branch": s["branch_name"] or "",
                "partner": s["partner_name"] or "", "items": items, "returns": rets}

    @app.get("/office/api/sales")
    def sales_list():
        u = need_perm("sell")
        con = get_con()
        start, end, _ = period(con)
        page, per = page_args(50)
        cond, args = "s.ts>=? AND s.ts<?", [start, end]
        sc = scope(u)
        if sc:
            cond += " AND s.branch_id=?"; args.append(sc)
        if u["role"] != "owner":
            cond += " AND s.staff_id=?"; args.append(u["id"])
        q = request.args.get("q", "").strip()[:40]
        if q:
            cond += " AND (s.number LIKE ? ESCAPE '\\' OR p.name LIKE ? ESCAPE '\\')"
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args += [like, like]
        base = "FROM sales s LEFT JOIN staff st ON st.id=s.staff_id LEFT JOIN partners p ON p.id=s.partner_id WHERE " + cond
        total = con.execute("SELECT COUNT(*) " + base, args).fetchone()[0]
        agg = con.execute("SELECT COALESCE(SUM(s.total),0), COALESCE(SUM(s.paid),0) " + base + " AND s.status='done'", args).fetchone()
        rows = con.execute("SELECT s.id,s.number,s.ts,s.total,s.paid,s.method,s.status,st.name AS seller,st.username AS su,p.name AS partner,"
                           "(SELECT name FROM branches WHERE id=s.branch_id) AS branch " + base
                           + " ORDER BY s.ts DESC, s.id DESC LIMIT ? OFFSET ?", args + [per, (page - 1) * per]).fetchall()
        return jsonify(sales=[{"id": r["id"], "number": r["number"], "ts": r["ts"], "total": r["total"], "paid": r["paid"], "status": r["status"],
                               "method_ru": METHOD_RU.get(r["method"], ""), "seller": r["seller"] or r["su"], "partner": r["partner"] or "", "branch": r["branch"] or ""} for r in rows],
                       total=total, sum_total=r2(agg[0]), sum_paid=r2(agg[1]), page=page, per=per, more=page * per < total)

    @app.get("/office/api/sales/<int:sid>")
    def sales_one(sid):
        u = need_perm("sell")
        d = sale_detail(get_con(), sid)
        if u["role"] != "owner" and (d["staff_id"] != u["id"] or d["branch_id"] != u["branch_id"]):
            raise ShopError("forbidden", "Этот чек оформил другой сотрудник", 403)
        return jsonify(sale=d)

    @app.post("/office/api/sales/<int:sid>/void")
    def sales_void(sid):
        u = need("owner")
        con = get_con()
        ts = now()
        with tx(con):
            s = con.execute("SELECT * FROM sales WHERE id=?", (sid,)).fetchone()
            if not s:
                raise ShopError("not_found", "Чек не найден", 404)
            if s["status"] == "void":
                raise ShopError("already", "Чек уже отменён", 409)
            if con.execute("SELECT 1 FROM sale_returns WHERE sale_id=?", (sid,)).fetchone():
                raise ShopError("has_returns", "По этому чеку уже были возвраты — отмена невозможна", 409)
            con.execute("UPDATE sales SET status='void' WHERE id=?", (sid,))
            back = s["branch_id"] or first_branch(con)
            for it in con.execute("SELECT product_id,qty FROM sale_items WHERE sale_id=?", (sid,)).fetchall():
                if it["product_id"]:  # товар возвращается на ту точку, где был продан
                    change_stock(con, back, it["product_id"], it["qty"], "void", s["number"], "Отмена чека", u["id"], ts)
            if s["paid"] > EPS:  # деньги возвращаются покупателю
                con.execute("INSERT INTO payments(ts,staff_id,partner_id,direction,amount,method,sale_id,note,branch_id) VALUES(?,?,?,?,?,?,?,?,?)",
                            (ts, u["id"], s["partner_id"], "out", s["paid"], s["method"], sid, "Возврат по отменённому чеку " + s["number"], s["branch_id"]))
        return jsonify(ok=True)

    # ------------------------------------------------------------ валюты
    def currency_rate(con, code):
        code = (code or "TJS").upper()
        if code == "TJS":
            return "TJS", 1.0
        if not con.execute("SELECT 1 FROM currencies WHERE code=?", (code,)).fetchone():
            raise ShopError("bad_currency", "Неизвестная валюта")
        r = con.execute("SELECT rate FROM rates WHERE code=? ORDER BY ts DESC, id DESC LIMIT 1", (code,)).fetchone()
        if not r:
            raise ShopError("no_rate", "Для валюты %s не задан курс. Укажите его в разделе «Настройки → Валюты»" % code)
        return code, float(r["rate"])

    # ------------------------------------------------------------ приход товара
    @app.post("/office/api/receipts")
    def receipt_create():
        u = need_perm("stock")
        con = get_con()
        d = body()
        lines = read_lines(d, "Приход")
        bid = branch_of(u)
        partner_id = None
        if d.get("partner_id"):
            p = con.execute("SELECT id FROM partners WHERE id=? AND kind='supplier'", (int(d["partner_id"]),)).fetchone()
            if not p:
                raise ShopError("no_partner", "Поставщик не найден")
            partner_id = p["id"]
        method = d.get("method") if d.get("method") in METHODS else "cash"
        cur_code, cur_rate = currency_rate(con, d.get("currency"))
        invoice = sv.clean(d.get("invoice"), 60)
        ts = now()
        rules, repriced = pricing_get(con), []
        with tx(con):
            total, parsed = 0.0, []
            for it in lines:
                pid = int(it.get("product_id") or 0)
                qty = whole(it.get("qty"), "Количество")
                cost_f = num(it.get("cost"), "Закупочная цена", allow_zero=False)
                cost = r2(cost_f * cur_rate)
                row = con.execute("SELECT id,name,stock,cost,price,price_min FROM products WHERE id=?", (pid,)).fetchone()
                if not row:
                    raise ShopError("no_product", "Товар не найден")
                # средневзвешенная закупочная цена
                old_stock, old_cost = row["stock"], row["cost"]
                new_cost = r2((old_stock * old_cost + qty * cost) / (old_stock + qty)) if old_stock > 0 and old_cost > 0 else cost
                con.execute("UPDATE products SET cost=?, updated_at=? WHERE id=?", (new_cost, ts, pid))
                chosen = it.get("price")
                if chosen not in (None, "") and has(u, "price"):  # цену продажи указали прямо при приходе
                    newp = num(chosen, "Цена продажи", 0, 100_000_000, allow_zero=False)
                    if newp + EPS < cost:
                        raise ShopError("below_cost", "«%s»: цена продажи %s ниже закупки %s" % (row["name"], money_s(newp), money_s(cost)))
                    pm = num(it.get("price_min"), "Минимальная цена", 0, 100_000_000, allow_zero=True) if it.get("price_min") not in (None, "") else row["price_min"]
                    if pm > newp + EPS:
                        raise ShopError("bad_min", "«%s»: минимальная цена больше цены продажи" % row["name"])
                    if abs(newp - row["price"]) > 0.004 or abs(pm - row["price_min"]) > 0.004:
                        con.execute("UPDATE products SET price=?, price_min=? WHERE id=?", (newp, pm, pid))
                        repriced.append("%s: %s → %s" % (row["name"], money_s(row["price"]), money_s(newp)))
                elif rules["markup"] > 0 and new_cost > 0:  # автоцена: не даём цене остаться ниже допустимой после подорожания закупки
                    floor = auto_price(new_cost, rules["min_margin"], rules["round"]) if rules["min_margin"] > 0 else new_cost
                    if row["price"] <= 0 or row["price"] < floor:
                        newp = auto_price(new_cost, rules["markup"], rules["round"])
                        con.execute("UPDATE products SET price=?, price_min=CASE WHEN price_min>? THEN ? ELSE price_min END WHERE id=?", (newp, newp, newp, pid))
                        repriced.append("%s: %s → %s" % (row["name"], money_s(row["price"]), money_s(newp)))
                parsed.append((pid, row["name"], qty, cost, cost_f))
                total += qty * cost
            total = r2(total)
            paid = 0.0 if d.get("paid") in (None, "") else num(d.get("paid"), "Оплачено")
            if paid > total + EPS:
                raise ShopError("overpaid", "Оплата больше суммы прихода")
            if total - paid > EPS and not partner_id:
                raise ShopError("need_partner", "Если оплата неполная, выберите поставщика, чтобы записать долг")
            cur = con.execute("INSERT INTO receipts(number,ts,staff_id,partner_id,branch_id,total,paid,note,currency,rate,invoice) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                              ("t" + secrets.token_hex(6), ts, u["id"], partner_id, bid, total, paid, sv.clean(d.get("note"), 200), cur_code, cur_rate, invoice))
            rid = cur.lastrowid
            number = new_number(con, "receipts", "П", rid)
            for pid, name, qty, cost, cost_f in parsed:
                con.execute("INSERT INTO receipt_items(receipt_id,product_id,name,qty,cost,cost_foreign) VALUES(?,?,?,?,?,?)", (rid, pid, name, qty, cost, cost_f))
                change_stock(con, bid, pid, qty, "receipt", number, "", u["id"], ts)
            if paid > EPS:
                con.execute("INSERT INTO payments(ts,staff_id,partner_id,direction,amount,method,receipt_id,branch_id) VALUES(?,?,?,?,?,?,?,?)",
                            (ts, u["id"], partner_id, "out", paid, method, rid, bid))
        log(u, "Приход товара", "№%s на %s, %s" % (number, money_s(total), cur_code), bid)
        if repriced:
            log(u, "Автоцена после прихода", "; ".join(repriced[:10]) + (" …" if len(repriced) > 10 else ""), bid)
        return jsonify(id=rid, number=number, total=total, repriced=repriced), 201

    @app.get("/office/api/receipts")
    def receipts_list():
        u = need_perm("stock")
        con = get_con()
        start, end, _ = period(con)
        page, per = page_args(50)
        sc = scope(u)
        bc, ba = (" AND r.branch_id=?", [sc]) if sc else ("", [])
        total = con.execute("SELECT COUNT(*) FROM receipts r WHERE r.ts>=? AND r.ts<?" + bc, [start, end] + ba).fetchone()[0]
        rows = con.execute("SELECT r.id,r.number,r.ts,r.total,r.paid,r.currency,r.rate,r.invoice,p.name AS partner,r.note,(SELECT name FROM branches WHERE id=r.branch_id) AS branch FROM receipts r LEFT JOIN partners p ON p.id=r.partner_id "
                           "WHERE r.ts>=? AND r.ts<?" + bc + " ORDER BY r.ts DESC, r.id DESC LIMIT ? OFFSET ?", [start, end] + ba + [per, (page - 1) * per]).fetchall()
        out = []
        for r in rows:
            items = [dict(i) for i in con.execute("SELECT name,qty,cost,cost_foreign FROM receipt_items WHERE receipt_id=?", (r["id"],))]
            out.append(dict(r, partner=r["partner"] or "", branch=r["branch"] or "", items=items))
        return jsonify(receipts=out, total=total, page=page, per=per, more=page * per < total)

    # ------------------------------------------------------------ инвентаризация, списание, движение
    def move_stock(con, u, bid, pid, new_stock, reason, note):
        if not con.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
            raise ShopError("no_product", "Товар не найден")
        delta = new_stock - branch_qty(con, bid, pid)
        if delta == 0:
            return 0
        change_stock(con, bid, pid, delta, reason, "", note, u["id"])
        return delta

    @app.post("/office/api/stock/inventory")
    def stock_inventory():
        u = need_perm("stock")
        con = get_con()
        items = body().get("items")
        if not isinstance(items, list) or not items or len(items) > 1000:
            raise ShopError("empty", "Введите фактические остатки")
        changed = 0
        bid = branch_of(u)
        with tx(con):
            for it in items:
                actual = whole(it.get("actual"), "Фактический остаток", 0, 10_000_000)
                if move_stock(con, u, bid, int(it.get("product_id") or 0), actual, "inventory", "Инвентаризация"):
                    changed += 1
        return jsonify(changed=changed)

    @app.post("/office/api/stock/writeoff")
    def stock_writeoff():
        u = need_perm("stock")
        con = get_con()
        d = body()
        qty = whole(d.get("qty"), "Количество")
        pid = int(d.get("product_id") or 0)
        bid = branch_of(u)
        with tx(con):
            if not con.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
                raise ShopError("no_product", "Товар не найден")
            change_stock(con, bid, pid, -qty, "writeoff", "", sv.clean(d.get("note"), 200) or "Списание", u["id"])
        return jsonify(ok=True)

    REASON_RU = {"sale": "Продажа", "receipt": "Приход", "inventory": "Инвентаризация", "writeoff": "Списание",
                 "void": "Отмена чека", "initial": "Начальный остаток", "transfer_out": "Отправлено на другую точку",
                 "transfer_in": "Получено с другой точки", "online": "Заказ с сайта", "online_cancel": "Отмена заказа с сайта", "return": "Возврат от покупателя",
                 "transfer_cancel": "Отмена перемещения"}

    @app.get("/office/api/stock/moves")
    def stock_moves():
        u = need_perm("stock")
        con = get_con()
        try:
            pid = int(request.args.get("product_id") or 0)
        except ValueError:
            pid = 0
        page, per = page_args(50)
        cond, args = ("m.product_id=?", [pid]) if pid else ("1=1", [])
        sc = scope(u)
        if sc:
            cond += " AND m.branch_id=?"; args.append(sc)
        rows = con.execute("SELECT m.ts,m.delta,m.after,m.reason,m.ref,m.note,p.name AS product,st.name AS who,st.username AS su,(SELECT name FROM branches WHERE id=m.branch_id) AS branch FROM stock_moves m "
                           "LEFT JOIN products p ON p.id=m.product_id LEFT JOIN staff st ON st.id=m.staff_id WHERE " + cond +
                           " ORDER BY m.ts DESC, m.id DESC LIMIT ? OFFSET ?", args + [per + 1, (page - 1) * per]).fetchall()
        return jsonify(moves=[{"ts": r["ts"], "delta": r["delta"], "after": r["after"], "reason": REASON_RU.get(r["reason"], r["reason"]), "ref": r["ref"],
                               "note": r["note"], "product": r["product"] or "", "who": r["who"] or r["su"] or "", "branch": r["branch"] or ""} for r in rows[:per]],
                       page=page, more=len(rows) > per)

    # ------------------------------------------------------------ перемещение между точками
    @app.post("/office/api/transfers")
    def transfer_create():
        u = need_perm("stock")
        con = get_con()
        d = body()
        src = branch_of(u)
        try:
            dst = int(d.get("to_branch") or 0)
        except ValueError:
            dst = 0
        to = con.execute("SELECT id,name FROM branches WHERE id=? AND active=1", (dst,)).fetchone()
        if not to:
            raise ShopError("no_branch", "Выберите точку, куда отправляете товар")
        if dst == src:
            raise ShopError("same_branch", "Выберите другую точку: товар нельзя переместить на ту же")
        frm = con.execute("SELECT name FROM branches WHERE id=?", (src,)).fetchone()["name"]
        lines = read_lines(d, "Перемещение")
        note = sv.clean(d.get("note"), 200)
        ts = now()
        with tx(con):
            cur = con.execute("INSERT INTO transfers(number,ts,staff_id,from_branch,to_branch,note) VALUES(?,?,?,?,?,?)",
                              ("t" + secrets.token_hex(6), ts, u["id"], src, dst, note))
            tid = cur.lastrowid
            number = new_number(con, "transfers", "Т", tid)
            seen = set()
            for it in lines:
                pid = int(it.get("product_id") or 0)
                qty = whole(it.get("qty"), "Количество")
                row = con.execute("SELECT name FROM products WHERE id=?", (pid,)).fetchone()
                if not row:
                    raise ShopError("no_product", "Товар не найден")
                if pid in seen:
                    raise ShopError("dup", "Товар «%s» указан дважды" % row["name"])
                seen.add(pid)
                con.execute("INSERT INTO transfer_items(transfer_id,product_id,name,qty) VALUES(?,?,?,?)", (tid, pid, row["name"], qty))
                change_stock(con, src, pid, -qty, "transfer_out", number, "→ " + to["name"] + " (в пути)", u["id"], ts)  # товар «в пути», пока получатель не подтвердит
        log(u, "Отправлено перемещение", "№%s: %s → %s" % (number, frm, to["name"]), src)
        return jsonify(id=tid, number=number), 201

    def transfer_row(con, tid):
        t = con.execute("SELECT * FROM transfers WHERE id=?", (tid,)).fetchone()
        if not t:
            raise ShopError("not_found", "Перемещение не найдено", 404)
        return t

    @app.post("/office/api/transfers/<int:tid>/receive")
    def transfer_receive(tid):
        u = need_perm("stock")
        con = get_con()
        ts = now()
        with tx(con):
            t = transfer_row(con, tid)
            if t["status"] != "sent":
                raise ShopError("done", "Это перемещение уже обработано", 409)
            if u["role"] != "owner" and u["branch_id"] != t["to_branch"]:
                raise ShopError("forbidden", "Получить товар может только сотрудник точки-получателя", 403)
            frm = con.execute("SELECT name FROM branches WHERE id=?", (t["from_branch"],)).fetchone()["name"]
            for it in con.execute("SELECT product_id,qty FROM transfer_items WHERE transfer_id=?", (tid,)).fetchall():
                if it["product_id"]:
                    change_stock(con, t["to_branch"], it["product_id"], it["qty"], "transfer_in", t["number"], "← " + frm, u["id"], ts)
            con.execute("UPDATE transfers SET status='received', done_ts=?, done_by=? WHERE id=?", (ts, u["id"], tid))
        log(u, "Получено перемещение", "№" + t["number"], t["to_branch"])
        return jsonify(ok=True)

    @app.post("/office/api/transfers/<int:tid>/cancel")
    def transfer_cancel(tid):
        u = need_perm("stock")
        con = get_con()
        ts = now()
        with tx(con):
            t = transfer_row(con, tid)
            if t["status"] != "sent":
                raise ShopError("done", "Это перемещение уже обработано", 409)
            if u["role"] != "owner" and u["branch_id"] != t["from_branch"]:
                raise ShopError("forbidden", "Отменить может только отправитель", 403)
            for it in con.execute("SELECT product_id,qty FROM transfer_items WHERE transfer_id=?", (tid,)).fetchall():
                if it["product_id"]:
                    change_stock(con, t["from_branch"], it["product_id"], it["qty"], "transfer_cancel", t["number"], "Отмена перемещения", u["id"], ts)
            con.execute("UPDATE transfers SET status='cancelled', done_ts=?, done_by=? WHERE id=?", (ts, u["id"], tid))
        log(u, "Отменено перемещение", "№" + t["number"], t["from_branch"])
        return jsonify(ok=True)

    @app.get("/office/api/transfers")
    def transfers_list():
        u = need_perm("stock")
        con = get_con()
        start, end, _ = period(con)
        page, per = page_args(30)
        sc = scope(u)
        cond, args = "t.ts>=? AND t.ts<?", [start, end]
        if sc:
            cond += " AND (t.from_branch=? OR t.to_branch=?)"; args += [sc, sc]
        total = con.execute("SELECT COUNT(*) FROM transfers t WHERE " + cond, args).fetchone()[0]
        rows = con.execute("SELECT t.id,t.number,t.ts,t.note,t.status,t.from_branch,t.to_branch,fb.name AS from_name,tb.name AS to_name,st.name AS who FROM transfers t "
                           "JOIN branches fb ON fb.id=t.from_branch JOIN branches tb ON tb.id=t.to_branch LEFT JOIN staff st ON st.id=t.staff_id WHERE " + cond +
                           " ORDER BY t.ts DESC, t.id DESC LIMIT ? OFFSET ?", args + [per, (page - 1) * per]).fetchall()
        out = [dict(r, who=r["who"] or "", items=[dict(i) for i in con.execute("SELECT name,qty FROM transfer_items WHERE transfer_id=?", (r["id"],))]) for r in rows]
        return jsonify(transfers=out, total=total, page=page, per=per, more=page * per < total)

    # ------------------------------------------------------------ финансы: расходы, зарплаты, авансы, премии, прочие доходы
    KIND_RU = {"expense": "Расход", "salary": "Зарплата", "advance": "Аванс", "bonus": "Премия", "income": "Прочий доход"}

    @app.get("/office/api/expenses")
    def expenses_list():
        u = need_perm("finance")
        con = get_con()
        start, end, _ = period(con)
        sc = scope(u)
        rows = con.execute("SELECT e.id,e.ts,e.kind,e.category,e.amount,e.currency,e.rate,e.orig_amount,e.method,e.note,st.name AS who,tg.name AS target,"
                           "(SELECT name FROM branches WHERE id=e.branch_id) AS branch FROM expenses e LEFT JOIN staff st ON st.id=e.staff_id LEFT JOIN staff tg ON tg.id=e.target_staff_id "
                           "WHERE e.ts>=? AND e.ts<?" + (" AND e.branch_id=?" if sc else "") + " ORDER BY e.ts DESC LIMIT 500", [start, end] + ([sc] if sc else [])).fetchall()
        out = [dict(r, method_ru=METHOD_RU.get(r["method"], ""), kind_ru=KIND_RU.get(r["kind"], r["kind"]), target=r["target"] or "", branch=r["branch"] or "") for r in rows]
        return jsonify(expenses=out, sum=r2(sum(r["amount"] for r in rows if r["kind"] != "income")), income=r2(sum(r["amount"] for r in rows if r["kind"] == "income")))

    @app.post("/office/api/expenses")
    def expenses_create():
        u = need_perm("finance")
        con = get_con()
        d = body()
        kind = d.get("kind") if d.get("kind") in KIND_RU else "expense"
        orig = num(d.get("amount"), "Сумма", 0, 100_000_000, allow_zero=False)
        code, rate_ = currency_rate(con, d.get("currency"))
        amount = r2(orig * rate_)
        if amount <= 0:
            raise ShopError("bad_number", "Сумма слишком мала")
        cat = sv.clean(d.get("category"), 60) or ("" if kind == "expense" else KIND_RU[kind])
        if not cat:
            raise ShopError("bad_category", "Укажите статью расхода (аренда, транспорт…)")
        target = None
        if d.get("target_staff_id"):
            if not con.execute("SELECT 1 FROM staff WHERE id=?", (int(d["target_staff_id"]),)).fetchone():
                raise ShopError("no_staff", "Сотрудник не найден")
            target = int(d["target_staff_id"])
        method = d.get("method") if d.get("method") in METHODS else "cash"
        bid = branch_of(u)
        con.execute("INSERT INTO expenses(ts,staff_id,category,amount,method,note,branch_id,kind,currency,rate,orig_amount,target_staff_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (now(), u["id"], cat, amount, method, sv.clean(d.get("note"), 200), bid, kind, code, rate_, orig, target))
        log(u, "Финансовая операция", "%s: %s %s %s" % (KIND_RU[kind], money_s(orig), code, cat), bid)
        return jsonify(ok=True), 201

    @app.delete("/office/api/expenses/<int:eid>")
    def expenses_delete(eid):
        u = need("owner")
        con = get_con()
        r = con.execute("SELECT * FROM expenses WHERE id=?", (eid,)).fetchone()
        if r:
            log(u, "Удалена финансовая операция", "%s %s %s" % (KIND_RU.get(r["kind"], ""), money_s(r["amount"]), r["category"]), r["branch_id"])
            con.execute("DELETE FROM expenses WHERE id=?", (eid,))
        return jsonify(ok=True)

    @app.get("/office/api/finance/history")
    def finance_history():
        u = need_perm("finance")
        con = get_con()
        start, end, _ = period(con)
        page, per = page_args(50)
        sc = scope(u)
        bw = " AND branch_id=?" if sc else ""
        ba = [sc] if sc else []
        sql = ("SELECT * FROM (SELECT y.ts AS ts, y.branch_id AS branch_id, CASE WHEN y.direction='in' THEN 'Приход денег' ELSE 'Расход денег' END AS type, "
               "CASE WHEN y.sale_id IS NOT NULL THEN 'Продажа' WHEN y.receipt_id IS NOT NULL THEN 'Закупка' WHEN y.direction='in' THEN 'Оплата от клиента' ELSE 'Выплата поставщику' END AS category, "
               "y.amount AS amount, 'TJS' AS currency, y.method AS method, y.note AS note, y.staff_id AS staff_id, CASE WHEN y.direction='in' THEN 1 ELSE -1 END AS sign FROM payments y WHERE y.ts>=? AND y.ts<?" + bw.replace("branch_id", "y.branch_id") +
               " UNION ALL SELECT e.ts, e.branch_id, CASE e.kind WHEN 'salary' THEN 'Зарплата' WHEN 'advance' THEN 'Аванс' WHEN 'bonus' THEN 'Премия' WHEN 'income' THEN 'Прочий доход' ELSE 'Расход' END, e.category, "
               "e.amount, e.currency, e.method, e.note, e.staff_id, CASE WHEN e.kind='income' THEN 1 ELSE -1 END FROM expenses e WHERE e.ts>=? AND e.ts<?" + bw.replace("branch_id", "e.branch_id") + ") ")
        args = [start, end] + ba + [start, end] + ba
        total = con.execute("SELECT COUNT(*) FROM (" + sql[len("SELECT * FROM ("):-2] + ")", args).fetchone()[0]
        rows = con.execute("SELECT h.*, (SELECT name FROM branches WHERE id=h.branch_id) AS branch, COALESCE(NULLIF(st.name,''), st.username) AS who FROM (" + sql[len("SELECT * FROM ("):-2] + ") h LEFT JOIN staff st ON st.id=h.staff_id "
                           "ORDER BY h.ts DESC LIMIT ? OFFSET ?", args + [per, (page - 1) * per]).fetchall()
        return jsonify(items=[dict(r, method_ru=METHOD_RU.get(r["method"], ""), branch=r["branch"] or "", who=r["who"] or "") for r in rows], total=total, page=page, per=per, more=page * per < total)

    # ------------------------------------------------------------ отчёты
    def kpi(con, start, end, sc):
        """Показатели за период по точке (sc) или по всем (None): продажи минус возвраты, расходы, прочие доходы."""
        bs, ba = (" AND branch_id=?", [sc]) if sc else ("", [])
        s = con.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) rev, COALESCE(SUM(cost),0) cost, COALESCE(SUM(discount),0) disc FROM sales WHERE status='done' AND ts>=? AND ts<?" + bs, [start, end] + ba).fetchone()
        rt = con.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) t, COALESCE(SUM(cost),0) c FROM sale_returns WHERE ts>=? AND ts<?" + bs, [start, end] + ba).fetchone()
        ex = con.execute("SELECT COALESCE(SUM(CASE WHEN kind='income' THEN 0 ELSE amount END),0) e, COALESCE(SUM(CASE WHEN kind='income' THEN amount ELSE 0 END),0) i FROM expenses WHERE ts>=? AND ts<?" + bs, [start, end] + ba).fetchone()
        rec = con.execute("SELECT COALESCE(SUM(total),0) FROM receipts WHERE ts>=? AND ts<?" + bs, [start, end] + ba).fetchone()[0]
        on_rev = on_cost = 0.0
        on_n = 0
        if not sc:  # заказы с сайта не привязаны к точке
            o = con.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) rev FROM orders WHERE status='completed' AND updated_at>=? AND updated_at<?", (start, end)).fetchone()
            on_n, on_rev = o["n"], o["rev"]
            on_cost = con.execute("SELECT COALESCE(SUM(oi.qty*COALESCE(p.cost,0)),0) FROM order_items oi JOIN orders o ON o.id=oi.order_id LEFT JOIN products p ON p.id=oi.product_id "
                                  "WHERE o.status='completed' AND o.updated_at>=? AND o.updated_at<?", (start, end)).fetchone()[0]
        revenue = s["rev"] - rt["t"]
        profit = (s["rev"] - s["cost"]) - (rt["t"] - rt["c"])
        return {"count": s["n"], "gross": r2(s["rev"]), "returns": r2(rt["t"]), "returns_count": rt["n"], "revenue": r2(revenue),
                "cost": r2(s["cost"] - rt["c"]), "profit": r2(profit), "discount": r2(s["disc"]),
                "online_count": on_n, "online_revenue": r2(on_rev), "online_profit": r2(on_rev - on_cost),
                "expenses": r2(ex["e"]), "other_income": r2(ex["i"]), "purchases": r2(rec),
                "net_profit": r2(profit + (on_rev - on_cost) + ex["i"] - ex["e"])}

    @app.get("/office/api/reports/summary")
    def report_summary():
        u = need_perm("reports", "finance")
        con = get_con()
        start, end, off = period(con)
        sc = scope(u)  # None = все точки
        bs, ba = (" AND branch_id=?", [sc]) if sc else ("", [])
        sb = bs.replace("branch_id", "s.branch_id")
        k = kpi(con, start, end, sc)
        today0 = (now() + off * 3600) // 86400 * 86400 - off * 3600
        today = kpi(con, today0, today0 + 86400, sc)
        cash = {m: 0.0 for m in METHODS}
        for r in con.execute("SELECT method, SUM(CASE direction WHEN 'in' THEN amount ELSE -amount END) v FROM payments WHERE ts>=? AND ts<?" + bs + " GROUP BY method", [start, end] + ba):
            cash[r["method"]] = r["v"] or 0
        for r in con.execute("SELECT method, SUM(CASE WHEN kind='income' THEN amount ELSE -amount END) v FROM expenses WHERE ts>=? AND ts<?" + bs + " GROUP BY method", [start, end] + ba):
            cash[r["method"]] = cash.get(r["method"], 0) + (r["v"] or 0)
        top = [dict(r, revenue=r2(r["revenue"]), profit=r2(r["profit"])) for r in con.execute(
            "SELECT si.name AS name, SUM(si.qty) AS qty, SUM(si.qty*si.price) AS revenue, SUM(si.qty*(si.price-si.cost)) AS profit "
            "FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE s.status='done' AND s.ts>=? AND s.ts<?" + sb +
            " GROUP BY COALESCE(si.product_id, si.name) ORDER BY profit DESC LIMIT 10", [start, end] + ba)]
        cats = [{"name": r["n"] or "Без категории", "revenue": r2(r["rev"]), "qty": r["q"]} for r in con.execute(
            "SELECT c.name_ru n, SUM(si.qty*si.price) rev, SUM(si.qty) q FROM sale_items si JOIN sales s ON s.id=si.sale_id LEFT JOIN products p ON p.id=si.product_id "
            "LEFT JOIN categories c ON c.id=p.category_id WHERE s.status='done' AND s.ts>=? AND s.ts<?" + sb + " GROUP BY c.id ORDER BY rev DESC LIMIT 12", [start, end] + ba)]
        # по дням: выручка, прибыль, расходы
        days = {}
        def day(d):
            return days.setdefault(d, {"day": d, "revenue": 0.0, "profit": 0.0, "expenses": 0.0, "returns": 0.0, "count": 0})
        for r in con.execute("SELECT date(ts+?, 'unixepoch') d, COUNT(*) c, SUM(total) rev, SUM(total-cost) prof FROM sales WHERE status='done' AND ts>=? AND ts<?" + bs + " GROUP BY d", [off * 3600, start, end] + ba):
            x = day(r["d"]); x["revenue"] += r["rev"]; x["profit"] += r["prof"]; x["count"] += r["c"]
        for r in con.execute("SELECT date(ts+?, 'unixepoch') d, SUM(total) t, SUM(total-cost) p FROM sale_returns WHERE ts>=? AND ts<?" + bs + " GROUP BY d", [off * 3600, start, end] + ba):
            x = day(r["d"]); x["revenue"] -= r["t"]; x["profit"] -= r["p"]; x["returns"] += r["t"]
        for r in con.execute("SELECT date(ts+?, 'unixepoch') d, SUM(amount) a FROM expenses WHERE kind!='income' AND ts>=? AND ts<?" + bs + " GROUP BY d", [off * 3600, start, end] + ba):
            day(r["d"])["expenses"] += r["a"]
        series = [{k_: (r2(v) if isinstance(v, float) else v) for k_, v in days[d].items()} for d in sorted(days)]
        # выручка по часам (для «Сегодня»)
        hours = [0.0] * 24
        for r in con.execute("SELECT CAST(strftime('%H', ts+?, 'unixepoch') AS INTEGER) h, SUM(total) t FROM sales WHERE status='done' AND ts>=? AND ts<?" + bs + " GROUP BY h", [off * 3600, start, end] + ba):
            hours[r["h"]] = r2(r["t"])
        sellers = [{"name": r["n"], "count": r["c"], "total": r2(r["t"])} for r in con.execute(
            "SELECT COALESCE(NULLIF(st.name,''), st.username) n, COUNT(*) c, SUM(s.total) t FROM sales s LEFT JOIN staff st ON st.id=s.staff_id "
            "WHERE s.status='done' AND s.ts>=? AND s.ts<?" + sb + " GROUP BY s.staff_id ORDER BY t DESC", [start, end] + ba)]
        # распределение чеков по сумме (гистограмма)
        edges = [0, 50, 100, 200, 500, 1000, 2000, 5000]
        hist = []
        for i, lo in enumerate(edges):
            hi = edges[i + 1] if i + 1 < len(edges) else None
            q = "SELECT COUNT(*) FROM sales WHERE status='done' AND ts>=? AND ts<? AND total>=?" + bs
            a_ = [start, end, lo] + ba
            if hi is not None:
                q += " AND total<?"; a_ = [start, end, lo] + [hi] + ba
                q = "SELECT COUNT(*) FROM sales WHERE status='done' AND ts>=? AND ts<? AND total>=? AND total<?" + bs
            hist.append({"label": ("%d–%d" % (lo, hi)) if hi else ("%d+" % lo), "count": con.execute(q, a_).fetchone()[0]})
        debts_in = con.execute("SELECT COALESCE(SUM(b),0) FROM (SELECT %s AS b FROM partners p WHERE p.kind='customer') WHERE b>0.005" % BAL_CUSTOMER).fetchone()[0]
        debts_out = con.execute("SELECT COALESCE(SUM(b),0) FROM (SELECT %s AS b FROM partners p WHERE p.kind='supplier') WHERE b>0.005" % BAL_SUPPLIER).fetchone()[0]
        nprod = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        nocost = con.execute("SELECT COUNT(*) FROM products WHERE cost=0").fetchone()[0]
        lowq = "COALESCE(NULLIF(p.min_stock,0),5)"
        if sc:
            st = con.execute("SELECT COALESCE(SUM(b.qty*p.cost),0) cv, COALESCE(SUM(b.qty*p.price),0) rv, SUM(b.qty), SUM(b.qty>0) have, SUM(b.qty>0 AND b.qty<=%s) low "
                             "FROM branch_stock b JOIN products p ON p.id=b.product_id WHERE b.branch_id=?" % lowq, (sc,)).fetchone()
            stock = {"cost_value": r2(st["cv"]), "retail_value": r2(st["rv"]), "low": st["low"] or 0, "zero": nprod - (st["have"] or 0), "qty": st[2] or 0}
        else:
            st = con.execute("SELECT COALESCE(SUM(stock*cost),0) cv, COALESCE(SUM(stock*price),0) rv, SUM(stock>0 AND stock<=%s) low, SUM(stock=0) zero, SUM(stock) q FROM products p" % lowq).fetchone()
            stock = {"cost_value": r2(st["cv"]), "retail_value": r2(st["rv"]), "low": st["low"] or 0, "zero": st["zero"] or 0, "qty": st["q"] or 0}
        stock.update({"no_cost": nocost, "products": nprod, "below_cost": con.execute("SELECT COUNT(*) FROM products WHERE cost>0 AND price<=cost").fetchone()[0]})
        by_branch, branch_series = [], []
        if not sc:
            for b in con.execute("SELECT id,name,kind FROM branches WHERE active=1 ORDER BY id"):
                kb = kpi(con, start, end, b["id"])
                sv_ = con.execute("SELECT COALESCE(SUM(k.qty*p.cost),0), COALESCE(SUM(k.qty),0) FROM branch_stock k JOIN products p ON p.id=k.product_id WHERE k.branch_id=?", (b["id"],)).fetchone()
                by_branch.append({"id": b["id"], "name": b["name"], "kind": b["kind"], "count": kb["count"], "revenue": kb["revenue"], "profit": kb["profit"],
                                  "expenses": kb["expenses"], "net": r2(kb["profit"] + kb["other_income"] - kb["expenses"]), "stock_cost": r2(sv_[0]), "stock_qty": sv_[1]})
                m = {r["d"]: r2(r["rev"]) for r in con.execute("SELECT date(ts+?, 'unixepoch') d, SUM(total) rev FROM sales WHERE status='done' AND ts>=? AND ts<? AND branch_id=? GROUP BY d",
                                                              (off * 3600, start, end, b["id"]))}
                branch_series.append({"id": b["id"], "name": b["name"], "values": [m.get(x["day"], 0) for x in series]})
        flow = {"in": 0.0, "out": 0.0}
        for r in con.execute("SELECT direction, SUM(amount) v FROM payments WHERE ts>=? AND ts<?" + bs + " GROUP BY direction", [start, end] + ba):
            flow[r["direction"]] = r["v"] or 0
        flow["out"] += con.execute("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE kind!='income' AND ts>=? AND ts<?" + bs, [start, end] + ba).fetchone()[0]
        flow["in"] += con.execute("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE kind='income' AND ts>=? AND ts<?" + bs, [start, end] + ba).fetchone()[0]
        return jsonify(period={"from": start, "to": end}, branch=sc or 0, kpi=k, today=today,
                       pos={"count": k["count"], "revenue": k["revenue"], "cost": k["cost"], "profit": k["profit"], "discount": k["discount"]},
                       online={"count": k["online_count"], "revenue": k["online_revenue"], "profit": k["online_profit"], "included": not sc},
                       expenses=k["expenses"], other_income=k["other_income"], purchases=k["purchases"], net_profit=k["net_profit"],
                       cash={m_: r2(v) for m_, v in cash.items()}, cash_total=r2(sum(cash.values())), flow={"in": r2(flow["in"]), "out": r2(flow["out"])},
                       top=top, categories=cats, series=series, hours=hours, sellers=sellers, histogram=hist, by_branch=by_branch, branch_series=branch_series,
                       debts={"customers_owe": r2(debts_in), "we_owe": r2(debts_out)}, stock=stock)

    @app.get("/office/api/reports/today")
    def report_today():
        u = need_perm("sell")
        con = get_con()
        start, end, _ = period(con)
        r = con.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) t FROM sales WHERE status='done' AND staff_id=? AND ts>=? AND ts<?",
                        (u["id"], start, end)).fetchone()  # свои чеки (чужие точки и чужие чеки не видны)
        return jsonify(count=r["n"], total=r2(r["t"]))

    @app.get("/office/api/reports/sales.csv")
    def report_csv():
        u = need_perm("reports")
        con = get_con()
        start, end, _ = period(con)
        sc = scope(u)
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Чек", "Дата", "Точка", "Продавец", "Клиент", "Сумма", "Оплачено", "Себестоимость", "Прибыль", "Способ", "Статус"])
        off = tz_offset(con)
        for r in con.execute("SELECT s.number,s.ts,COALESCE(NULLIF(st.name,''),st.username) AS who,p.name AS partner,s.total,s.paid,s.cost,s.method,s.status,"
                             "(SELECT name FROM branches WHERE id=s.branch_id) AS branch "
                             "FROM sales s LEFT JOIN staff st ON st.id=s.staff_id LEFT JOIN partners p ON p.id=s.partner_id "
                             "WHERE s.ts>=? AND s.ts<?" + (" AND s.branch_id=?" if sc else "") + " ORDER BY s.ts", [start, end] + ([sc] if sc else [])):
            w.writerow([r["number"], datetime.fromtimestamp(r["ts"] + off * 3600, timezone.utc).strftime("%Y-%m-%d %H:%M"), r["branch"] or "", r["who"] or "",
                        r["partner"] or "", r["total"], r["paid"], r["cost"], r2(r["total"] - r["cost"]), METHOD_RU.get(r["method"], ""),
                        "отменён" if r["status"] == "void" else "ок"])
        data = "﻿" + buf.getvalue()
        return Response(data, mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=sales.csv", "Cache-Control": "no-store"})

    # ------------------------------------------------------------ возврат товара от покупателя
    @app.post("/office/api/sales/<int:sid>/return")
    def sale_return(sid):
        u = need_perm("sell")
        con = get_con()
        d = body()
        lines = read_lines(d, "Возврат")
        refund = "credit" if d.get("refund") == "credit" else "cash"
        method = d.get("method") if d.get("method") in METHODS else None
        ts = now()
        with tx(con):
            sale = con.execute("SELECT * FROM sales WHERE id=?", (sid,)).fetchone()
            if not sale:
                raise ShopError("not_found", "Чек не найден", 404)
            if sale["status"] == "void":
                raise ShopError("void", "Чек отменён — возвращать нечего", 409)
            if u["role"] != "owner" and u["branch_id"] != sale["branch_id"]:
                raise ShopError("forbidden", "Чек оформлен в другом магазине", 403)
            ratio = sale["total"] / (sale["total"] + sale["discount"]) if (sale["total"] + sale["discount"]) > 0 else 1
            total, cost_total, parsed = 0.0, 0.0, []
            for it in lines:
                pid = int(it.get("product_id") or 0)
                qty = whole(it.get("qty"), "Количество")
                agg = con.execute("SELECT SUM(qty) q, SUM(qty*price) a, SUM(qty*cost) c, MAX(name) n FROM sale_items WHERE sale_id=? AND product_id=?", (sid, pid)).fetchone()
                if not agg or not agg["q"]:
                    raise ShopError("no_item", "Этого товара не было в чеке")
                done = con.execute("SELECT COALESCE(SUM(ri.qty),0) FROM return_items ri JOIN sale_returns rt ON rt.id=ri.return_id WHERE rt.sale_id=? AND ri.product_id=?", (sid, pid)).fetchone()[0]
                if qty > agg["q"] - done:
                    raise ShopError("too_many", "«%s»: можно вернуть не больше %d" % (agg["n"], agg["q"] - done), 409)
                price, cost = agg["a"] / agg["q"], agg["c"] / agg["q"]
                total += qty * price * ratio
                cost_total += qty * cost
                parsed.append((pid, agg["n"], qty, r2(price * ratio), r2(cost)))
            total, cost_total = r2(total), r2(cost_total)
            if refund == "cash":
                refunded = con.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE sale_id=? AND direction='out'", (sid,)).fetchone()[0]
                if total > sale["paid"] - refunded + EPS:
                    raise ShopError("refund_limit", "Деньги можно вернуть только в пределах оплаченного (%s). Остальное зачтите в долг клиента" % money_s(sale["paid"] - refunded))
            elif not sale["partner_id"]:
                raise ShopError("need_partner", "Зачесть в долг можно только клиенту, записанному в чеке")
            cur = con.execute("INSERT INTO sale_returns(number,ts,staff_id,sale_id,branch_id,partner_id,total,cost,refund,method,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                              ("t" + secrets.token_hex(6), ts, u["id"], sid, sale["branch_id"], sale["partner_id"], total, cost_total, refund, method or sale["method"], sv.clean(d.get("note"), 200)))
            rid = cur.lastrowid
            number = new_number(con, "sale_returns", "В", rid)
            for pid, name, qty, price, cost in parsed:
                con.execute("INSERT INTO return_items(return_id,product_id,name,qty,price,cost) VALUES(?,?,?,?,?,?)", (rid, pid, name, qty, price, cost))
                change_stock(con, sale["branch_id"] or first_branch(con), pid, qty, "return", number, "Возврат по чеку " + sale["number"], u["id"], ts)
            if refund == "cash":
                con.execute("INSERT INTO payments(ts,staff_id,partner_id,direction,amount,method,sale_id,note,branch_id) VALUES(?,?,?,?,?,?,?,?,?)",
                            (ts, u["id"], sale["partner_id"], "out", total, method or sale["method"], sid, "Возврат по чеку " + sale["number"], sale["branch_id"]))
        log(u, "Возврат товара", "чек №%s, сумма %s" % (sale["number"], money_s(total)), sale["branch_id"])
        return jsonify(number=number, total=total, sale=sale_detail(con, sid)), 201

    # ------------------------------------------------------------ фото товара, удаление
    @app.post("/office/api/upload")
    def office_upload():
        need_perm("product_add")
        if not save_image:
            raise ShopError("no_upload", "Загрузка фото недоступна", 501)
        return jsonify(url=save_image(request.files.get("file"))), 201

    @app.delete("/office/api/products/<int:pid>")
    def office_product_delete(pid):
        u = need_perm("product_delete")
        con = get_con()
        row = con.execute("SELECT name,stock FROM products WHERE id=?", (pid,)).fetchone()
        if not row:
            raise ShopError("not_found", "Товар не найден", 404)
        if row["stock"] > 0 and request.args.get("force") != "1":
            raise ShopError("has_stock", "Остаток товара: %d. Если удалить, он исчезнет из учёта. Подтвердите удаление" % row["stock"], 409)
        con.execute("DELETE FROM products WHERE id=?", (pid,))
        log(u, "Удалён товар", "%s (остаток %d)" % (row["name"], row["stock"]))
        return jsonify(ok=True)

    # ------------------------------------------------------------ категории и бренды
    @app.get("/office/api/categories")
    def cats_list():
        need_perm("sell", "stock", "price", "product_add")
        rows = get_con().execute("SELECT c.id,c.name_ru AS name,(SELECT COUNT(*) FROM products p WHERE p.category_id=c.id) AS count FROM categories c ORDER BY c.sort,c.id").fetchall()
        return jsonify(categories=[dict(r) for r in rows])

    @app.post("/office/api/categories")
    def cats_create():
        u = need_perm("product_add")
        name = sv.clean(body().get("name"), 80)
        if not name:
            raise ShopError("bad_name", "Введите название категории")
        con = get_con()
        if name.lower() in [r[0].lower() for r in con.execute("SELECT name_ru FROM categories")]:
            raise ShopError("exists", "Такая категория уже есть", 409)
        n = con.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
        cid = con.execute("INSERT INTO categories(name_ru,name_tg,color,sort) VALUES(?,?,?,?)", (name, name, "#12b5a6", n)).lastrowid
        log(u, "Добавлена категория", name)
        return jsonify(id=cid), 201

    @app.put("/office/api/categories/<int:cid>")
    def cats_update(cid):
        u = need_perm("product_add")
        name = sv.clean(body().get("name"), 80)
        if not name:
            raise ShopError("bad_name", "Введите название категории")
        get_con().execute("UPDATE categories SET name_ru=?, name_tg=CASE WHEN name_tg='' OR name_tg=name_ru THEN ? ELSE name_tg END WHERE id=?", (name, name, cid))
        log(u, "Переименована категория", name)
        return jsonify(ok=True)

    @app.delete("/office/api/categories/<int:cid>")
    def cats_delete(cid):
        u = need_perm("product_delete")
        con = get_con()
        n = con.execute("SELECT COUNT(*) FROM products WHERE category_id=?", (cid,)).fetchone()[0]
        if n and request.args.get("force") != "1":
            raise ShopError("in_use", "Категория используется в %d товарах. Если удалить, у них не будет категории. Подтвердите" % n, 409)
        con.execute("UPDATE products SET category_id=NULL WHERE category_id=?", (cid,))
        con.execute("DELETE FROM categories WHERE id=?", (cid,))
        log(u, "Удалена категория", "id %d, товаров: %d" % (cid, n))
        return jsonify(ok=True)

    @app.get("/office/api/brands")
    def brands_list():
        need_perm("sell", "stock", "price", "product_add")
        rows = get_con().execute("SELECT b.id,b.name,(SELECT COUNT(*) FROM products p WHERE p.brand=b.name) AS count FROM brands b ORDER BY b.name").fetchall()
        return jsonify(brands=[dict(r) for r in rows])

    @app.post("/office/api/brands")
    def brands_create():
        u = need_perm("product_add")
        name = sv.clean(body().get("name"), 60)
        if not name:
            raise ShopError("bad_name", "Введите название бренда")
        try:
            bid = get_con().execute("INSERT INTO brands(name) VALUES(?)", (name,)).lastrowid
        except sqlite3.IntegrityError:
            raise ShopError("exists", "Такой бренд уже есть", 409)
        log(u, "Добавлен бренд", name)
        return jsonify(id=bid), 201

    @app.put("/office/api/brands/<int:bid>")
    def brands_update(bid):
        u = need_perm("product_add")
        con = get_con()
        name = sv.clean(body().get("name"), 60)
        row = con.execute("SELECT name FROM brands WHERE id=?", (bid,)).fetchone()
        if not row or not name:
            raise ShopError("bad_name", "Введите название бренда")
        try:
            with tx(con):
                con.execute("UPDATE brands SET name=? WHERE id=?", (name, bid))
                con.execute("UPDATE products SET brand=? WHERE brand=?", (name, row["name"]))
        except sqlite3.IntegrityError:
            raise ShopError("exists", "Такой бренд уже есть", 409)
        log(u, "Переименован бренд", "%s → %s" % (row["name"], name))
        return jsonify(ok=True)

    @app.delete("/office/api/brands/<int:bid>")
    def brands_delete(bid):
        u = need_perm("product_delete")
        con = get_con()
        row = con.execute("SELECT name FROM brands WHERE id=?", (bid,)).fetchone()
        if not row:
            raise ShopError("not_found", "Бренд не найден", 404)
        n = con.execute("SELECT COUNT(*) FROM products WHERE brand=?", (row["name"],)).fetchone()[0]
        if n and request.args.get("force") != "1":
            raise ShopError("in_use", "Бренд используется в %d товарах. Если удалить, у них не будет бренда. Подтвердите" % n, 409)
        con.execute("UPDATE products SET brand='' WHERE brand=?", (row["name"],))
        con.execute("DELETE FROM brands WHERE id=?", (bid,))
        log(u, "Удалён бренд", "%s, товаров: %d" % (row["name"], n))
        return jsonify(ok=True)

    # ------------------------------------------------------------ валюты и курсы
    @app.get("/office/api/currencies")
    def currencies_list():
        need()
        con = get_con()
        out = []
        for c in con.execute("SELECT code,name,symbol FROM currencies ORDER BY code"):
            h = [dict(r) for r in con.execute("SELECT r.rate,r.ts,COALESCE(NULLIF(st.name,''),st.username) AS who FROM rates r LEFT JOIN staff st ON st.id=r.staff_id WHERE r.code=? ORDER BY r.ts DESC, r.id DESC LIMIT 20", (c["code"],))]
            out.append(dict(c, rate=h[0]["rate"] if h else None, history=h))
        return jsonify(currencies=[{"code": "TJS", "name": "Таджикский сомони", "symbol": "с.", "rate": 1, "history": []}] + out)

    @app.post("/office/api/currencies/rate")
    def currencies_rate():
        u = need_perm("finance")
        d = body()
        code = sv.clean(d.get("code"), 5).upper()
        if code == "TJS" or not get_con().execute("SELECT 1 FROM currencies WHERE code=?", (code,)).fetchone():
            raise ShopError("bad_currency", "Выберите валюту (основная валюта — сомони — всегда 1)")
        rate_ = num(d.get("rate"), "Курс", 0, 1_000_000, allow_zero=False)
        get_con().execute("INSERT INTO rates(code,rate,ts,staff_id) VALUES(?,?,?,?)", (code, rate_, now(), u["id"]))
        log(u, "Новый курс", "1 %s = %s TJS" % (code, money_s(rate_)))
        return jsonify(ok=True), 201

    @app.post("/office/api/currencies")
    def currencies_create():
        u = need("owner")
        d = body()
        code = sv.clean(d.get("code"), 5).upper()
        if not re.fullmatch(r"[A-Z]{3}", code) or code == "TJS":
            raise ShopError("bad_currency", "Код валюты — три латинские буквы, например EUR")
        name = sv.clean(d.get("name"), 40) or code
        try:
            get_con().execute("INSERT INTO currencies(code,name,symbol) VALUES(?,?,?)", (code, name, sv.clean(d.get("symbol"), 4)))
        except sqlite3.IntegrityError:
            raise ShopError("exists", "Такая валюта уже есть", 409)
        log(u, "Добавлена валюта", code)
        return jsonify(ok=True), 201

    # ------------------------------------------------------------ журнал действий
    @app.get("/office/api/audit")
    def audit_list():
        need("owner")
        con = get_con()
        page, per = page_args(50)
        start, end, _ = period(con)
        cond, args = "a.ts>=? AND a.ts<?", [start, end]
        if request.args.get("staff_id"):
            cond += " AND a.staff_id=?"; args.append(int(request.args["staff_id"]))
        total = con.execute("SELECT COUNT(*) FROM audit a WHERE " + cond, args).fetchone()[0]
        rows = con.execute("SELECT a.ts,a.action,a.detail,COALESCE(NULLIF(st.name,''),st.username) AS who,(SELECT name FROM branches WHERE id=a.branch_id) AS branch FROM audit a "
                           "LEFT JOIN staff st ON st.id=a.staff_id WHERE " + cond + " ORDER BY a.ts DESC, a.id DESC LIMIT ? OFFSET ?", args + [per, (page - 1) * per]).fetchall()
        return jsonify(items=[dict(r, who=r["who"] or "", branch=r["branch"] or "") for r in rows], total=total, page=page, per=per, more=page * per < total)

    # ------------------------------------------------------------ остатки: движение по каждому товару
    @app.get("/office/api/stock/report")
    def stock_report():
        u = need_perm("stock", "sell", "reports")
        con = get_con()
        a = request.args
        page, per = page_args(30)
        sc = scope(u)
        res = sv.catalog(con, q=a.get("q", "")[:100], page=page, per=per, include_hidden=True, branch=sc, low=a.get("low") == "1", count=True)
        ids = [p["id"] for p in res["products"]]
        out = []
        if ids:
            mark = ",".join("?" * len(ids))
            bw, ba = (" AND branch_id=?", [sc]) if sc else ("", [])
            agg = {}
            for r in con.execute("SELECT product_id, reason, SUM(delta) d FROM stock_moves WHERE product_id IN (%s)%s GROUP BY product_id, reason" % (mark, bw), ids + ba):
                agg.setdefault(r["product_id"], {})[r["reason"]] = r["d"]
            for p in fetch_products(con, ids, u, sc):
                m = agg.get(p["id"], {})
                g = lambda *ks: sum(m.get(k, 0) for k in ks)  # noqa: E731
                out.append({"id": p["id"], "name": p["name"], "sku": p["sku"], "min_stock": p["min_stock"], "remaining": p["stock"],
                            "initial": g("initial"), "received": g("receipt", "transfer_in"), "sold": -g("sale", "online"),
                            "returned": g("return", "void", "online_cancel", "transfer_cancel"), "moved_out": -g("transfer_out"),
                            "writeoff": -g("writeoff"), "adjusted": g("inventory"),
                            "low": p["stock"] <= (p["min_stock"] or 5)})
        return jsonify(items=out, total=res["total"], page=res["page"], per=per, more=res["more"])

    # ------------------------------------------------------------ Excel-выгрузки
    def xlsx_response(title, header, rows, filename):
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        wb = Workbook()
        ws = wb.active
        ws.title = title[:31]
        ws.append(header)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="0B3B6F")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for r in rows:
            ws.append([("'" + v if isinstance(v, str) and v[:1] in "=+-@" else v) for v in r])  # защита от формул
        for i, h in enumerate(header, 1):
            width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:300] if i - 1 < len(r)])
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(max(width + 2, 10), 50)
        ws.freeze_panes = "A2"
        buf = io.BytesIO()
        wb.save(buf)
        return Response(buf.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=" + filename})

    @app.get("/office/api/reports/export.xlsx")
    def report_xlsx():
        u = need_perm("reports")
        con = get_con()
        start, end, off = period(con)
        sc = scope(u)
        kind = request.args.get("kind", "sales")
        bs, ba = (" AND branch_id=?", [sc]) if sc else ("", [])
        fmt = lambda ts: datetime.fromtimestamp(ts + off * 3600, timezone.utc).strftime("%Y-%m-%d %H:%M")  # noqa: E731
        bn = "(SELECT name FROM branches WHERE id=%s.branch_id)"
        who = "COALESCE(NULLIF(st.name,''),st.username)"
        if kind == "sales":
            head = ["Чек", "Дата", "Точка", "Продавец", "Клиент", "Скидка", "Сумма", "Оплачено", "Себестоимость", "Прибыль", "Способ", "Статус"]
            rows = [[r["number"], fmt(r["ts"]), r["b"] or "", r["w"] or "", r["p"] or "", r["discount"], r["total"], r["paid"], r["cost"], r2(r["total"] - r["cost"]),
                     METHOD_RU.get(r["method"], ""), "отменён" if r["status"] == "void" else "ок"]
                    for r in con.execute("SELECT s.*, " + bn % "s" + " b, " + who + " w, p.name p FROM sales s LEFT JOIN staff st ON st.id=s.staff_id LEFT JOIN partners p ON p.id=s.partner_id "
                                         "WHERE s.ts>=? AND s.ts<?" + bs.replace("branch_id", "s.branch_id") + " ORDER BY s.ts", [start, end] + ba)]
        elif kind == "returns":
            head = ["Возврат", "Дата", "Точка", "Чек", "Сотрудник", "Сумма", "Как вернули", "Причина"]
            rows = [[r["number"], fmt(r["ts"]), r["b"] or "", r["sn"], r["w"] or "", r["total"], "в долг клиента" if r["refund"] == "credit" else "деньгами", r["note"]]
                    for r in con.execute("SELECT t.*, " + bn % "t" + " b, " + who + " w, (SELECT number FROM sales WHERE id=t.sale_id) sn FROM sale_returns t LEFT JOIN staff st ON st.id=t.staff_id "
                                         "WHERE t.ts>=? AND t.ts<?" + bs.replace("branch_id", "t.branch_id") + " ORDER BY t.ts", [start, end] + ba)]
        elif kind == "purchases":
            head = ["Приход", "Дата", "Точка", "Поставщик", "Накладная", "Валюта", "Курс", "Сумма, TJS", "Оплачено, TJS"]
            rows = [[r["number"], fmt(r["ts"]), r["b"] or "", r["p"] or "", r["invoice"] or "", r["currency"], r["rate"], r["total"], r["paid"]]
                    for r in con.execute("SELECT r.*, " + bn % "r" + " b, p.name p FROM receipts r LEFT JOIN partners p ON p.id=r.partner_id WHERE r.ts>=? AND r.ts<?" +
                                         bs.replace("branch_id", "r.branch_id") + " ORDER BY r.ts", [start, end] + ba)]
        elif kind == "finance":
            head = ["Дата", "Точка", "Вид", "Категория", "Сумма, TJS", "Валюта", "Сотрудник", "Способ", "Комментарий"]
            rows = [[fmt(r["ts"]), r["b"] or "", KIND_RU.get(r["kind"], r["kind"]), r["category"], r["amount"] if r["kind"] == "income" else -r["amount"], r["currency"],
                     r["tg"] or "", METHOD_RU.get(r["method"], ""), r["note"]]
                    for r in con.execute("SELECT e.*, " + bn % "e" + " b, (SELECT COALESCE(NULLIF(name,''),username) FROM staff WHERE id=e.target_staff_id) tg FROM expenses e "
                                         "WHERE e.ts>=? AND e.ts<?" + bs.replace("branch_id", "e.branch_id") + " ORDER BY e.ts", [start, end] + ba)]
        elif kind == "movements":
            head = ["Дата", "Точка", "Товар", "Артикул", "Изменение", "Остаток после", "Причина", "Документ", "Сотрудник"]
            rows = [[fmt(r["ts"]), r["b"] or "", r["pn"] or "", r["sku"] or "", r["delta"], r["after"], MOVE_RU.get(r["reason"], r["reason"]), r["ref"], r["w"] or ""]
                    for r in con.execute("SELECT m.*, " + bn % "m" + " b, p.name pn, p.sku sku, " + who + " w FROM stock_moves m LEFT JOIN products p ON p.id=m.product_id "
                                         "LEFT JOIN staff st ON st.id=m.staff_id WHERE m.ts>=? AND m.ts<?" + bs.replace("branch_id", "m.branch_id") + " ORDER BY m.ts LIMIT 50000", [start, end] + ba)]
        elif kind == "stock":
            if sc:
                q, a_ = ("SELECT p.name,p.sku,p.barcode,p.cost,p.price,k.qty,p.min_stock FROM products p LEFT JOIN branch_stock k ON k.product_id=p.id AND k.branch_id=? ORDER BY p.name LIMIT 100000", [sc])
            else:
                q, a_ = ("SELECT p.name,p.sku,p.barcode,p.cost,p.price,p.stock qty,p.min_stock FROM products p ORDER BY p.name LIMIT 100000", [])
            head = ["Товар", "Артикул", "Штрихкод", "Закупка", "Цена", "Остаток", "Мин. остаток", "Сумма по закупке"]
            full = can_cost(u)
            rows = [[r["name"], r["sku"] or "", r["barcode"] or "", r["cost"] if full else "", r["price"], r["qty"] or 0, r["min_stock"], r2((r["qty"] or 0) * r["cost"]) if full else ""]
                    for r in con.execute(q, a_)]
        elif kind == "debts":
            head = ["Партнёр", "Тип", "Телефон", "Баланс (долг), TJS"]
            rows = []
            for typ, bal in (("customer", BAL_CUSTOMER), ("supplier", BAL_SUPPLIER)):
                for r in con.execute("SELECT p.name,p.phone,%s AS b FROM partners p WHERE p.kind=? ORDER BY b DESC" % bal, (typ,)):
                    if abs(r["b"]) > 0.005:
                        rows.append([r["name"], "Клиент должен нам" if typ == "customer" else "Мы должны поставщику", r["phone"] or "", r2(r["b"])])
        else:
            raise ShopError("bad_kind", "Неизвестный отчёт")
        return xlsx_response(kind, head, rows, "miron_%s_%s.xlsx" % (kind, time.strftime("%Y%m%d")))

    MOVE_RU = {"initial": "Начальный остаток", "receipt": "Приход", "sale": "Продажа", "online": "Заказ с сайта", "return": "Возврат от покупателя", "void": "Отмена чека",
               "online_cancel": "Отмена заказа", "transfer_out": "Отправлено на другую точку", "transfer_in": "Получено с другой точки", "transfer_cancel": "Отмена перемещения",
               "writeoff": "Списание", "inventory": "Инвентаризация"}

    # ------------------------------------------------------------ резервные копии
    @app.get("/office/api/backups")
    def backups_list():
        need("owner")
        import backup
        return jsonify(backups=backup.list_backups())

    @app.post("/office/api/backups")
    def backups_make():
        u = need("owner")
        import backup
        p = backup.make_backup("manual")
        log(u, "Создана резервная копия", p.rsplit("/", 1)[-1])
        return jsonify(name=p.rsplit("/", 1)[-1]), 201

    @app.get("/office/api/backup/download")
    def backup_download():
        u = need("owner")
        import backup
        name = request.args.get("name") or ""
        if name:
            if not re.fullmatch(r"[A-Za-z0-9_]+\.db", name) or name not in [b["name"] for b in backup.list_backups()]:
                raise ShopError("not_found", "Копия не найдена", 404)
            path = os.path.join(backup.backup_dir(), name)
        else:
            path = backup.make_backup("manual")
            name = os.path.basename(path)
        log(u, "Скачана резервная копия", name)
        with open(path, "rb") as f:
            data = f.read()
        return Response(data, mimetype="application/octet-stream", headers={"Content-Disposition": "attachment; filename=" + name})

    @app.post("/office/api/restore")
    def backup_restore():
        u = need("owner")
        import backup
        import tempfile
        f = request.files.get("file")
        if not f:
            raise ShopError("no_file", "Выберите файл резервной копии")
        if request.form.get("confirm") != "ВОССТАНОВИТЬ":
            raise ShopError("confirm", "Для восстановления введите слово ВОССТАНОВИТЬ")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "upload.db")
            f.save(p)
            bad = backup.check_file(p)
            if bad:
                raise ShopError("bad_backup", bad)
            safety = backup.restore(p)
        session.clear()  # все сессии (в т.ч. текущая) могли относиться к старым данным
        return jsonify(ok=True, safety=safety)

    # ------------------------------------------------------------ автоцена и защита от убытка
    def pricing_get(con):
        st = {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM settings WHERE key LIKE 'erp_%'")}
        f = lambda k, d: (float(st[k]) if st.get(k, "") not in ("",) else d)  # noqa: E731
        try:
            return {"markup": f("erp_markup", 0), "min_margin": f("erp_min_margin", 0), "round": f("erp_round", 1)}
        except ValueError:
            return {"markup": 0, "min_margin": 0, "round": 1}

    @app.get("/office/api/pricing")
    def pricing_read():
        need()
        return jsonify(pricing_get(get_con()))

    @app.put("/office/api/pricing")
    def pricing_write():
        u = need("owner")
        d = body()
        con = get_con()
        vals = {"erp_markup": num(d.get("markup"), "Наценка", 0, 1000), "erp_min_margin": num(d.get("min_margin"), "Минимальная наценка", 0, 1000),
                "erp_round": num(d.get("round"), "Округление", 0, 1000, allow_zero=True)}
        if vals["erp_min_margin"] > vals["erp_markup"] and vals["erp_markup"] > 0:
            raise ShopError("bad_margin", "Минимальная наценка не может быть больше обычной")
        for k, v in vals.items():
            con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
        log(u, "Изменены правила цен", "наценка %s%%, минимум %s%%, округление %s" % (vals["erp_markup"], vals["erp_min_margin"], vals["erp_round"]))
        return jsonify(pricing_get(con))

    @app.post("/office/api/pricing/apply")
    def pricing_apply():
        """Пересчитывает цены товаров по закупке. Только владелец. Меняет только то, что просили: only='empty' — у кого цена не указана, 'minus' — у кого цена ниже закупки, 'all' — у всех."""
        u = need("owner")
        con = get_con()
        mode = body().get("only")
        p = pricing_get(con)
        if mode not in ("empty", "minus", "all") or p["markup"] <= 0:
            raise ShopError("no_rules", "Сначала задайте наценку в настройках цен")
        cond = {"empty": "price<=0", "minus": "price<cost", "all": "1=1"}[mode]
        n = 0
        with tx(con):
            for r in con.execute("SELECT id,cost,price_min FROM products WHERE cost>0 AND " + cond).fetchall():
                price = auto_price(r["cost"], p["markup"], p["round"])
                mn = auto_price(r["cost"], p["min_margin"], p["round"]) if p["min_margin"] > 0 else r["price_min"]
                con.execute("UPDATE products SET price=?, price_min=? WHERE id=?", (price, min(mn, price) if mn else 0, r["id"]))
                n += 1
        log(u, "Автоцена пересчитана", "режим %s, товаров %d" % (mode, n))
        return jsonify(changed=n)

    @app.get("/office/api/products/minus")
    def products_minus():
        need_perm("price", "product_add", "reports")
        rows = get_con().execute("SELECT id,name,sku,cost,price,stock FROM products WHERE cost>0 AND price<=cost ORDER BY (price-cost) LIMIT 100").fetchall()
        total = get_con().execute("SELECT COUNT(*) FROM products WHERE cost>0 AND price<=cost").fetchone()[0]
        return jsonify(products=[dict(r, loss=r2(r["cost"] - r["price"])) for r in rows], total=total)

    # ------------------------------------------------------------ кто работает
    @app.get("/office/api/staff/activity")
    def staff_activity():
        need("owner")
        con = get_con()
        _, _, off = period(con)
        t0 = (now() + off * 3600) // 86400 * 86400 - off * 3600
        out = []
        for s in con.execute("SELECT s.id,s.username,s.name,s.role,s.last_seen,s.branch_id,b.name AS branch FROM staff s LEFT JOIN branches b ON b.id=s.branch_id WHERE s.active=1 ORDER BY s.role='owner' DESC, s.id"):
            sales = con.execute("SELECT COUNT(*) c, COALESCE(SUM(total),0) t, MAX(ts) l FROM sales WHERE status='done' AND staff_id=? AND ts>=?", (s["id"], t0)).fetchone()
            login = con.execute("SELECT MAX(ts) FROM audit WHERE staff_id=? AND action='Вход в систему'", (s["id"],)).fetchone()[0]
            acts = con.execute("SELECT COUNT(*) FROM audit WHERE staff_id=? AND ts>=?", (s["id"], t0)).fetchone()[0]
            out.append({"id": s["id"], "name": s["name"] or s["username"], "role": s["role"], "role_ru": ROLE_RU[s["role"]], "branch": s["branch"] or "все точки",
                        "last_seen": s["last_seen"] or 0, "last_login": login or 0, "sales_count": sales["c"], "sales_total": r2(sales["t"]), "last_sale": sales["l"] or 0, "actions_today": acts})
        return jsonify(staff=out, now=now())
