"""MironShop — сервер магазина (Flask)."""
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid

from flask import Flask, jsonify, redirect, request, send_from_directory, session
from PIL import Image, ImageOps
from werkzeug.security import check_password_hash

import db
import mailer
import services as sv
import tg
from db import connect, now, tx
from env import load_env
from services import ShopError

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # корень проекта


def _secret_key():
    key = os.environ.get("SECRET_KEY", "").strip()
    if key:
        return key
    path = os.path.join(os.path.dirname(db.db_path()), "secret.key")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        return open(path).read().strip()
    key = secrets.token_hex(32)
    with open(path, "w") as f:
        f.write(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


def upload_dir():
    d = os.environ.get("UPLOAD_DIR") or os.path.join(os.path.dirname(db.db_path()), "uploads")
    os.makedirs(d, exist_ok=True)
    return d


_hits = {}
_hits_lock = threading.Lock()


def client_ip():
    if os.environ.get("TRUST_PROXY") == "1":
        xf = request.headers.get("X-Forwarded-For", "")
        if xf:
            return xf.split(",")[0].strip()
    return request.remote_addr or "?"


def limited(bucket, key, limit, window):
    """True, если лимит запросов превышен (скользящее окно)."""
    if os.environ.get("RATE_LIMIT", "1") == "0":
        return False
    t = time.time()
    with _hits_lock:
        k = (bucket, key)
        lst = [x for x in _hits.get(k, []) if t - x < window]
        if len(lst) >= limit:
            _hits[k] = lst
            return True
        lst.append(t)
        _hits[k] = lst
        if len(_hits) > 20000:
            _hits.clear()
    return False


def rate(bucket, limit, window, key=None):
    if limited(bucket, key or client_ip(), limit, window):
        raise ShopError("rate_limited", "Слишком много попыток. Подождите немного и повторите", 429)


def background(fn, *args):
    """Выполнить в фоне (уведомления не должны задерживать ответ покупателю)."""
    if os.environ.get("NOTIFY_SYNC") == "1":
        fn(*args)
        return
    threading.Thread(target=fn, args=args, daemon=True).start()


def integrity_error(e):
    if "branch_stock" in str(e) or "qty >= 0" in str(e):
        return ShopError("stock_branch", "Нельзя столько убрать: на главной точке меньше товара. Уменьшите остаток в программе «Склад и касса» на нужной точке", 409)
    return ShopError("sku_exists", "Товар с таким артикулом уже есть", 409)


def create_app():
    load_env()
    app = Flask(__name__, static_folder=None)
    key = _secret_key()
    app.secret_key = key
    os.environ["APP_SECRET"] = key
    app.config.update(
        MAX_CONTENT_LENGTH=60 * 1024 * 1024,
        SESSION_COOKIE_NAME="ms_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=30 * 24 * 3600,
        JSON_AS_ASCII=False,
    )
    db.init_db()
    static_dir = os.path.join(BASE, "frontend")

    # ---------------------------------------------------------- общие хуки
    def get_con():
        from flask import g
        if "con" not in g:
            g.con = connect()
        return g.con

    @app.teardown_appcontext
    def close_con(_):
        from flask import g
        con = g.pop("con", None)
        if con is not None:
            con.close()

    @app.before_request
    def csrf_guard():
        # Запросы, меняющие данные, должны идти из нашего JavaScript (заголовок нельзя подделать с чужого сайта).
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.path.startswith(("/api/", "/admin/api/", "/office/api/")):
            if request.headers.get("X-Requested-With") != "fetch":
                return jsonify(error="csrf", message="Запрос отклонён"), 403

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if request.path.startswith(("/api/", "/admin/api/", "/office/api/")):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(ShopError)
    def shop_error(e):
        return jsonify(error=e.code, message=e.message), e.status

    @app.errorhandler(404)
    def not_found(_):
        if request.path.startswith(("/api/", "/admin/api/", "/office/api/")):
            return jsonify(error="not_found", message="Не найдено"), 404
        return "Страница не найдена", 404

    @app.errorhandler(413)
    def too_big(_):
        return jsonify(error="too_big", message="Файл слишком большой (максимум 12 МБ)"), 413

    @app.errorhandler(500)
    def server_error(_):
        return jsonify(error="server", message="Ошибка сервера. Попробуйте позже"), 500

    def body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def current_user():
        uid = session.get("uid")
        if not uid:
            return None
        u = get_con().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            session.pop("uid", None)
        return u

    def need_user():
        u = current_user()
        if not u:
            raise ShopError("login_required", "Войдите в аккаунт", 401)
        return u

    def need_admin():
        if not session.get("admin"):
            raise ShopError("admin_required", "Требуется вход владельца", 401)
        row = get_con().execute("SELECT id FROM admins WHERE id=?", (session["admin"],)).fetchone()
        if not row:
            session.pop("admin", None)
            raise ShopError("admin_required", "Требуется вход владельца", 401)

    # ---------------------------------------------------------- страницы
    def erp_hosts():
        return [h.strip().lower() for h in os.environ.get("ERP_HOST", "").split(",") if h.strip()]

    @app.get("/")
    def index():
        # отдельный адрес для ERP: если заходят по ERP_HOST (например erp.vash-sait.tj) — открывается учёт, а не магазин
        if request.host.split(":")[0].lower() in erp_hosts():
            r = send_from_directory(os.path.join(static_dir, "erp"), "index.html")
            r.headers["Cache-Control"] = "no-cache"
            return r
        return send_from_directory(os.path.join(static_dir, "shop"), "index.html")

    @app.get("/admin")
    @app.get("/admin/")
    def admin_page():
        return send_from_directory(os.path.join(static_dir, "admin"), "index.html")

    @app.get("/erp")
    @app.get("/erp/")
    def erp_page():
        r = send_from_directory(os.path.join(static_dir, "erp"), "index.html")
        r.headers["Cache-Control"] = "no-cache"
        return r

    @app.get("/office")
    @app.get("/office/")
    def office_page():  # старый адрес
        return redirect("/erp", 301)

    @app.get("/sw.js")
    def sw():
        r = send_from_directory(os.path.join(static_dir, "shop"), "sw.js", mimetype="application/javascript")
        r.headers["Cache-Control"] = "no-cache"
        return r

    @app.get("/manifest.webmanifest")
    def manifest():
        return send_from_directory(os.path.join(static_dir, "shop"), "manifest.webmanifest", mimetype="application/manifest+json")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(static_dir, name)

    @app.get("/uploads/<path:name>")
    def uploads(name):
        r = send_from_directory(upload_dir(), name)
        r.headers["Cache-Control"] = "public, max-age=2592000, immutable"
        return r

    # ---------------------------------------------------------- витрина
    def public_settings(con):
        s = sv.settings(con)
        return {
            "shop_name": s.get("shop_name", "MironShop"), "phone": s.get("phone", ""),
            "phone_intl": re.sub(r"\D", "", s.get("whatsapp", "")), "address": s.get("address", ""),
            "hours": s.get("hours", ""), "announcement": s.get("announcement", ""),
            "delivery": {"ru": s.get("delivery_ru", ""), "tg": s.get("delivery_tg", "")},
            "payment": {"ru": s.get("payment_ru", ""), "tg": s.get("payment_tg", "")},
            "warranty": {"ru": s.get("warranty_ru", ""), "tg": s.get("warranty_tg", "")},
            "currency": {"ru": s.get("currency_ru", "сомони"), "tg": s.get("currency_tg", "сомонӣ")},
            "guest_checkout": s.get("guest_checkout", "1") == "1",
            "bot_enabled": tg.enabled(), "bot_username": tg.bot_username() if tg.enabled() else "",
            "ai_enabled": bool(tg.enabled() and os.environ.get("ANTHROPIC_API_KEY")),
            "email_auth": mailer.enabled(),
        }

    def categories(con):
        return [dict(r) for r in con.execute("SELECT * FROM categories ORDER BY sort,id")]

    def user_state(con, u):
        if not u:
            return {"me": None, "favorites": [], "cart": []}
        favs = [r["product_id"] for r in con.execute("SELECT product_id FROM favorites WHERE user_id=?", (u["id"],))]
        c = con.execute("SELECT items FROM carts WHERE user_id=?", (u["id"],)).fetchone()
        try:
            cart = json.loads(c["items"]) if c else []
        except ValueError:
            cart = []
        return {"me": sv.user_dict(u), "favorites": favs, "cart": cart}

    @app.get("/api/bootstrap")
    def bootstrap():
        con = get_con()
        u = current_user()
        counts = sv.category_counts(con)
        out = {"settings": public_settings(con),
               "categories": [dict(c, count=counts.get(c["id"], 0)) for c in categories(con)],
               "home": sv.home_sections(con)}  # товары каталога приходят постранично через /api/catalog
        out.update(user_state(con, u))
        return jsonify(out)

    @app.get("/api/catalog")
    def catalog_page():
        rate("catalog", 240, 60)
        a = request.args
        ids = [x for x in a.get("ids", "").split(",") if x.strip()]
        if ids:
            return jsonify(products=sv.products_by_ids(get_con(), ids))
        def num(k):
            v = a.get(k, "").replace(",", ".")
            try:
                return float(v) if v != "" else None
            except ValueError:
                raise ShopError("bad_filter", "Некорректная цена в фильтре")
        try:
            cat, page, per = int(a.get("cat") or 0), int(a.get("page") or 1), int(a.get("per") or 40)
        except ValueError:
            raise ShopError("bad_filter", "Некорректный фильтр")
        return jsonify(sv.catalog(get_con(), q=a.get("q", "")[:100], cat=cat, brand=a.get("brand", "")[:60], pmin=num("min"),
                                  pmax=num("max"), in_stock=a.get("stock") == "1", sort=a.get("sort", "new"), page=page,
                                  per=per, want_brands=a.get("brands") == "1",
                                  count=True if a.get("count") == "1" else None))

    @app.get("/api/products/<int:pid>/reviews")
    def reviews_get(pid):
        rows = get_con().execute("SELECT author,rating,text,created_at FROM reviews WHERE product_id=? "
                                 "ORDER BY created_at DESC LIMIT 50", (pid,)).fetchall()
        return jsonify(reviews=[dict(r) for r in rows])

    @app.post("/api/products/<int:pid>/reviews")
    def reviews_post(pid):
        con = get_con()
        u = need_user()
        rate("review", 10, 3600, "u%s" % u["id"])
        d = body()
        try:
            rating = int(d.get("rating"))
        except (TypeError, ValueError):
            rating = 0
        if not 1 <= rating <= 5:
            raise ShopError("bad_rating", "Поставьте оценку от 1 до 5")
        if not sv.get_product(con, pid):
            raise ShopError("not_found", "Товар не найден", 404)
        text = sv.clean(d.get("text"), 600)
        with tx(con):
            con.execute("DELETE FROM reviews WHERE product_id=? AND user_id=?", (pid, u["id"]))
            con.execute("INSERT INTO reviews(product_id,user_id,author,rating,text,created_at) VALUES(?,?,?,?,?,?)",
                        (pid, u["id"], u["name"], rating, text, now()))
        return jsonify(ok=True)

    # ---------------------------------------------------------- статистика посещений (без IP и личных данных)
    @app.post("/api/track")
    def track():
        rate("track", 240, 60)
        d = body()
        ua = request.headers.get("User-Agent", "")
        if sv.BOT_RE.search(ua):
            return jsonify(ok=True)
        u = current_user()
        sv.record_event(get_con(), d.get("vid"), d.get("sid"), d.get("type"), d.get("product_id"),
                        sv.ref_host(d.get("ref"), request.host) if d.get("type") == "visit" else "",
                        sv.device_of(d.get("device"), ua), d.get("lang"), u["id"] if u else None)
        return jsonify(ok=True)

    # ---------------------------------------------------------- заказы
    def notify_new_order(oid):
        con = connect()
        try:
            o = sv.get_order(con, oid)
            cur = sv.settings(con).get("currency_ru", "сомони")
            sv.notify_owner(con, sv.order_text(o, cur))
        finally:
            con.close()

    @app.post("/api/promo/check")
    def promo_check():
        con = get_con()
        rate("promo", 30, 600)
        d = body()
        lines, subtotal = sv.price_items(con, d.get("items"))
        disc, code = sv.promo_discount(con, d.get("code"), subtotal)
        return jsonify(code=code, subtotal=subtotal, discount=disc, total=round(subtotal - disc, 2))

    @app.post("/api/orders")
    def orders_create():
        con = get_con()
        u = current_user()
        if not u and sv.settings(con).get("guest_checkout", "1") != "1":
            raise ShopError("login_required", "Для заказа войдите в аккаунт или зарегистрируйтесь", 401)
        rate("order", 12, 3600)
        d = body()
        name = u["name"] if u and not d.get("name") else d.get("name")
        phone = sv.real_phone(u["phone"]) if u and not d.get("phone") else d.get("phone")
        o = sv.create_order(con, name=name, phone=phone, items=d.get("items"), delivery=d.get("delivery"),
                            address=d.get("address"), note=d.get("note"), promo=d.get("promo"),
                            user_id=u["id"] if u else None, source="site")
        background(notify_new_order, o["id"])
        return jsonify(order=o), 201

    @app.get("/api/my/orders")
    def my_orders():
        con = get_con()
        u = need_user()
        ids = [r["id"] for r in con.execute("SELECT id FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 50", (u["id"],))]
        return jsonify(orders=[sv.get_order(con, i) for i in ids])

    @app.put("/api/my/cart")
    def my_cart():
        con = get_con()
        u = need_user()
        items = []
        for it in (body().get("items") or [])[:200]:
            try:
                pid, qty = int(it["id"]), int(it["qty"])
            except (KeyError, TypeError, ValueError):
                continue
            if 1 <= qty <= 99999:
                items.append({"id": pid, "qty": qty})
        con.execute("INSERT INTO carts(user_id,items,updated_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE "
                    "SET items=excluded.items, updated_at=excluded.updated_at", (u["id"], json.dumps(items), now()))
        return jsonify(ok=True)

    @app.put("/api/my/favorites")
    def my_favorites():
        con = get_con()
        u = need_user()
        ids = set()
        for x in (body().get("ids") or [])[:2000]:
            try:
                ids.add(int(x))
            except (TypeError, ValueError):
                pass
        valid = [r["id"] for r in con.execute("SELECT id FROM products WHERE hidden=0")] if ids else []
        valid = [i for i in valid if i in ids]
        with tx(con):
            con.execute("DELETE FROM favorites WHERE user_id=?", (u["id"],))
            for i in valid:
                con.execute("INSERT INTO favorites(user_id,product_id,created_at) VALUES(?,?,?)", (u["id"], i, now()))
        return jsonify(ids=valid)

    @app.post("/api/my/profile")
    def my_profile():
        con = get_con()
        u = need_user()
        name = sv.clean(body().get("name"), 80)
        if not name:
            raise ShopError("bad_name", "Введите имя")
        con.execute("UPDATE users SET name=? WHERE id=?", (name, u["id"]))
        return jsonify(me=sv.user_dict(con.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()))

    # ---------------------------------------------------------- регистрация, вход, восстановление (по e-mail)
    def mask_email(e):
        name, _, dom = e.partition("@")
        return name[:2] + "***@" + dom

    def send_code(con, token, email):
        code = sv.pending_issue_code(con, token)
        try:
            mailer.send_code(email, code)
        except mailer.MailError:
            con.execute("DELETE FROM pending_auth WHERE token=?", (token,))
            raise ShopError("mail_failed", "Не удалось отправить письмо. Проверьте адрес и повторите чуть позже", 502)

    @app.post("/api/auth/register/start")
    def reg_start():
        con = get_con()
        rate("auth_start", 8, 900)
        email = sv.norm_email(body().get("email"))
        if not email:
            raise ShopError("bad_email", "Введите корректный адрес почты")
        if not mailer.enabled():
            raise ShopError("mail_off", "Регистрация временно недоступна. Оформите заказ без регистрации", 503)
        rate("auth_email", 3, 600, email)
        if con.execute("SELECT 1 FROM users WHERE lower(email)=?", (email,)).fetchone():
            raise ShopError("exists", "Эта почта уже зарегистрирована. Войдите или восстановите пароль", 409)
        token = sv.create_pending(con, "register", email)
        send_code(con, token, email)
        return jsonify(token=token, email=mask_email(email))

    @app.post("/api/auth/reset/start")
    def reset_start():
        con = get_con()
        rate("auth_start", 8, 900)
        email = sv.norm_email(body().get("email"))
        if not email:
            raise ShopError("bad_email", "Введите корректный адрес почты")
        if not mailer.enabled():
            raise ShopError("mail_off", "Восстановление пароля временно недоступно. Позвоните нам", 503)
        rate("auth_email", 3, 600, email)
        u = con.execute("SELECT * FROM users WHERE lower(email)=?", (email,)).fetchone()
        token = sv.create_pending(con, "reset", email, user_id=u["id"] if u else None)
        if u:  # ответ одинаковый, есть такая почта или нет: так нельзя узнать, кто зарегистрирован
            send_code(con, token, email)
        return jsonify(token=token, email=mask_email(email))

    @app.post("/api/auth/resend")
    def auth_resend():
        con = get_con()
        rate("auth_resend", 10, 900)
        token = str(body().get("token") or "")
        rate("auth_resend_tok", 3, 600, token[:40] or "-")
        r = sv.pending_get(con, token)
        if not r:
            raise ShopError("expired", "Время вышло. Начните заново", 410)
        if r["kind"] == "register" or r["user_id"]:
            send_code(con, token, r["phone"][len(sv.EMAIL_KEY):])
        return jsonify(ok=True)

    @app.post("/api/auth/verify")
    def auth_verify():
        con = get_con()
        rate("auth_verify", 20, 900)
        d = body()
        sv.pending_verify(con, d.get("token"), d.get("code"))
        return jsonify(ok=True)

    @app.post("/api/auth/finish")
    def auth_finish():
        con = get_con()
        rate("auth_finish", 20, 900)
        d = body()
        u = sv.pending_finish(con, d.get("token"), d.get("password"))
        session.clear()
        session["uid"] = u["id"]
        session.permanent = True
        return jsonify(me=sv.user_dict(u), **{k: v for k, v in user_state(con, u).items() if k != "me"})

    @app.post("/api/auth/login")
    def auth_login():
        con = get_con()
        d = body()
        rate("login", 10, 600)
        ident = d.get("email") or d.get("phone")
        rate("login_ident", 10, 900, sv.login_key(ident) or "-")
        u = sv.check_login(con, ident, d.get("password"))
        session.clear()
        session["uid"] = u["id"]
        session.permanent = d.get("remember", True) is not False
        return jsonify(me=sv.user_dict(u), **{k: v for k, v in user_state(con, u).items() if k != "me"})

    @app.post("/api/auth/logout")
    def auth_logout():
        session.pop("uid", None)
        return jsonify(ok=True)

    # ---------------------------------------------------------- админка: вход
    @app.post("/admin/api/login")
    def admin_login():
        con = get_con()
        d = body()
        rate("admin_login", 6, 900)
        rate("admin_login_user", 12, 1800, sv.clean(d.get("username"), 60).lower() or "-")
        a = con.execute("SELECT * FROM admins WHERE username=?", (sv.clean(d.get("username"), 60),)).fetchone()
        dummy = "pbkdf2:sha256:600000$x$0000000000000000000000000000000000000000000000000000000000000000"
        ok = check_password_hash(a["password_hash"] if a else dummy, str(d.get("password") or ""))
        if not a or not ok:
            raise ShopError("bad_login", "Неверный логин или пароль", 401)
        session.clear()
        session["admin"] = a["id"]
        session.permanent = False
        return jsonify(ok=True, username=a["username"])

    @app.post("/admin/api/logout")
    def admin_logout():
        session.pop("admin", None)
        return jsonify(ok=True)

    @app.get("/admin/api/me")
    def admin_me():
        if not session.get("admin"):
            return jsonify(admin=None)
        a = get_con().execute("SELECT username FROM admins WHERE id=?", (session["admin"],)).fetchone()
        return jsonify(admin=a["username"] if a else None)

    @app.post("/admin/api/password")
    def admin_password():
        need_admin()
        con = get_con()
        d = body()
        a = con.execute("SELECT * FROM admins WHERE id=?", (session["admin"],)).fetchone()
        if not check_password_hash(a["password_hash"], str(d.get("old") or "")):
            raise ShopError("bad_login", "Текущий пароль неверный", 401)
        new = str(d.get("new") or "")
        if len(new) < 8:
            raise ShopError("weak_password", "Новый пароль должен быть не короче 8 символов")
        from werkzeug.security import generate_password_hash
        con.execute("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(new), a["id"]))
        return jsonify(ok=True)

    # ---------------------------------------------------------- админка: товары и фото
    @app.get("/admin/api/products")
    def admin_products():
        need_admin()
        con, a = get_con(), request.args
        try:
            cat, page, per = int(a.get("cat") or 0), int(a.get("page") or 1), int(a.get("per") or 50)
        except ValueError:
            raise ShopError("bad_filter", "Некорректный фильтр")
        res = sv.catalog(con, q=a.get("q", "")[:100], cat=cat, sort=a.get("sort", "new"), page=page, per=per,
                         include_hidden=True, low=a.get("low") == "1", count=True)
        res["categories"] = categories(con)
        return jsonify(res)

    @app.post("/admin/api/products/discount")
    def admin_discount():
        need_admin()
        d = body()
        try:
            n = sv.bulk_discount(get_con(), int(d.get("category_id") or 0), float(d.get("percent") or 0), bool(d.get("reset")))
        except ValueError:
            raise ShopError("bad_percent", "Скидка должна быть числом")
        return jsonify(changed=n)

    @app.post("/admin/api/import")
    def admin_import():
        need_admin()
        f = request.files.get("file")
        if not f:
            raise ShopError("no_file", "Выберите файл CSV")
        return jsonify(sv.import_products_csv(get_con(), f.read()))

    @app.post("/admin/api/products")
    def admin_product_create():
        need_admin()
        con = get_con()
        data = sv.validate_product(body())
        data.setdefault("specs", "{}")
        ts = now()
        cols = list(data) + ["created_at", "updated_at"]
        vals = list(data.values()) + [ts, ts]
        try:
            cur = con.execute("INSERT INTO products(%s) VALUES(%s)" % (",".join(cols), ",".join("?" * len(cols))), vals)
        except sqlite3.IntegrityError as e:
            raise integrity_error(e)
        sv.refresh_search(con, cur.lastrowid)
        return jsonify(product=sv.get_product(con, cur.lastrowid, True)), 201

    @app.put("/admin/api/products/<int:pid>")
    def admin_product_update(pid):
        need_admin()
        con = get_con()
        if not con.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
            raise ShopError("not_found", "Товар не найден", 404)
        data = sv.validate_product(body(), partial=True)
        if data:
            data["updated_at"] = now()
            try:
                con.execute("UPDATE products SET %s WHERE id=?" % ",".join("%s=?" % k for k in data),
                            list(data.values()) + [pid])
            except sqlite3.IntegrityError as e:
                raise integrity_error(e)
            sv.refresh_search(con, pid)
        return jsonify(product=sv.get_product(con, pid, True))

    @app.delete("/admin/api/products/<int:pid>")
    def admin_product_delete(pid):
        need_admin()
        get_con().execute("DELETE FROM products WHERE id=?", (pid,))
        return jsonify(ok=True)

    def save_image(f):
        if not f:
            raise ShopError("no_file", "Выберите файл с фото")
        try:
            img = Image.open(f.stream)
            if img.format not in ("JPEG", "PNG", "WEBP", "GIF"):
                raise ValueError
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, mask=img.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
            img.thumbnail((1000, 1000))
        except Exception:
            raise ShopError("bad_image", "Это не фото. Загрузите JPG, PNG или WEBP")
        name = uuid.uuid4().hex + ".jpg"
        img.save(os.path.join(upload_dir(), name), "JPEG", quality=85, optimize=True)
        return "/uploads/" + name

    @app.post("/admin/api/upload")
    def admin_upload():
        need_admin()
        return jsonify(url=save_image(request.files.get("file"))), 201

    # ---------------------------------------------------------- админка: категории
    def cat_fields(d):
        name = sv.clean(d.get("name_ru"), 80)
        if not name:
            raise ShopError("bad_name", "Введите название категории")
        color = str(d.get("color") or "#64748b")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = "#64748b"
        try:
            sort = int(d.get("sort") or 0)
        except (TypeError, ValueError):
            sort = 0
        return name, sv.clean(d.get("name_tg"), 80), color, sort

    @app.post("/admin/api/categories")
    def admin_cat_create():
        need_admin()
        con = get_con()
        n, t, c, s = cat_fields(body())
        cur = con.execute("INSERT INTO categories(name_ru,name_tg,color,sort) VALUES(?,?,?,?)", (n, t, c, s))
        return jsonify(categories=categories(con), id=cur.lastrowid), 201

    @app.put("/admin/api/categories/<int:cid>")
    def admin_cat_update(cid):
        need_admin()
        con = get_con()
        n, t, c, s = cat_fields(body())
        con.execute("UPDATE categories SET name_ru=?,name_tg=?,color=?,sort=? WHERE id=?", (n, t, c, s, cid))
        return jsonify(categories=categories(con))

    @app.delete("/admin/api/categories/<int:cid>")
    def admin_cat_delete(cid):
        need_admin()
        con = get_con()
        con.execute("DELETE FROM categories WHERE id=?", (cid,))
        return jsonify(categories=categories(con))

    # ---------------------------------------------------------- админка: заказы, покупатели, статистика
    @app.get("/admin/api/orders")
    def admin_orders():
        need_admin()
        con = get_con()
        status = request.args.get("status", "")
        q = sv.clean(request.args.get("q"), 60)
        where, args = [], []
        if status in sv.ORDER_STATUSES:
            where.append("status=?")
            args.append(status)
        if q:
            where.append("(number LIKE ? OR name LIKE ? OR phone LIKE ?)")
            args += ["%%%s%%" % q] * 3
        try:
            limit = max(1, min(int(request.args.get("limit", 100)), 500))
            offset = max(0, int(request.args.get("offset", 0)))
        except ValueError:
            limit, offset = 100, 0
        sql = "SELECT id FROM orders" + (" WHERE " + " AND ".join(where) if where else "") + \
              " ORDER BY id DESC LIMIT ? OFFSET ?"
        ids = [r["id"] for r in con.execute(sql, args + [limit, offset])]
        total = con.execute("SELECT COUNT(*) FROM orders" + (" WHERE " + " AND ".join(where) if where else ""),
                            args).fetchone()[0]
        return jsonify(orders=[sv.get_order(con, i) for i in ids], total=total, statuses=sv.STATUS_RU)

    @app.put("/admin/api/orders/<int:oid>/status")
    def admin_order_status(oid):
        need_admin()
        con = get_con()
        o = sv.set_order_status(con, oid, body().get("status"))
        background(lambda: _notify_customer(oid))
        return jsonify(order=o)

    def _notify_customer(oid):
        c = connect()
        try:
            sv.notify_customer_status(c, sv.get_order(c, oid))
        finally:
            c.close()

    @app.get("/admin/api/customers")
    def admin_customers():
        need_admin()
        rows, seg = sv.customers_overview(get_con())
        return jsonify(customers=rows, segments=seg)

    @app.get("/admin/api/customers/<int:uid>")
    def admin_customer(uid):
        need_admin()
        con = get_con()
        u = con.execute("SELECT id,name,email,phone,created_at,last_login,tg_chat_id FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise ShopError("not_found", "Покупатель не найден", 404)
        ids = [r["id"] for r in con.execute("SELECT id FROM orders WHERE user_id=? ORDER BY id DESC", (uid,))]
        d = dict(u)
        d["tg"] = bool(d.pop("tg_chat_id"))
        d["phone_pretty"] = sv.phone_pretty(u["phone"])
        d["phone"] = sv.real_phone(u["phone"])
        d["email"] = u["email"] or ""
        return jsonify(customer=d, orders=[sv.get_order(con, i) for i in ids])

    @app.get("/admin/api/analytics")
    def admin_analytics():
        need_admin()
        try:
            days = int(request.args.get("days", 30))
        except ValueError:
            days = 30
        return jsonify(sv.analytics(get_con(), days))

    @app.get("/admin/api/stats")
    def admin_stats():
        need_admin()
        try:
            days = int(request.args.get("days", 30))
        except ValueError:
            days = 30
        return jsonify(sv.stats(get_con(), days))

    # ---------------------------------------------------------- админка: акции, отзывы, настройки
    def promo_fields(d):
        code = re.sub(r"[^A-Z0-9_-]", "", str(d.get("code") or "").upper())[:30]
        if not code:
            raise ShopError("bad_code", "Введите промокод (латиница и цифры)")
        kind = d.get("kind") if d.get("kind") in ("percent", "amount") else "percent"
        try:
            value = float(str(d.get("value")).replace(",", "."))
        except ValueError:
            value = 0
        if value <= 0 or (kind == "percent" and value > 100):
            raise ShopError("bad_value", "Некорректное значение скидки")
        try:
            min_total = max(0.0, float(str(d.get("min_total") or 0).replace(",", ".")))
        except ValueError:
            min_total = 0.0
        mu = d.get("max_uses")
        max_uses = int(mu) if str(mu or "").isdigit() and int(mu) > 0 else None
        ex = d.get("expires_at")
        expires = int(ex) if str(ex or "").isdigit() and int(ex) > 0 else None
        return code, kind, value, min_total, max_uses, expires, 1 if d.get("active", True) not in (False, 0, "0") else 0

    @app.get("/admin/api/promos")
    def admin_promos():
        need_admin()
        return jsonify(promos=[dict(r) for r in get_con().execute("SELECT * FROM promo_codes ORDER BY id DESC")])

    @app.post("/admin/api/promos")
    def admin_promo_create():
        need_admin()
        con = get_con()
        code, kind, value, mn, mx, ex, act = promo_fields(body())
        if con.execute("SELECT 1 FROM promo_codes WHERE code=?", (code,)).fetchone():
            raise ShopError("exists", "Такой промокод уже есть", 409)
        con.execute("INSERT INTO promo_codes(code,kind,value,min_total,max_uses,expires_at,active,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?)", (code, kind, value, mn, mx, ex, act, now()))
        return jsonify(promos=[dict(r) for r in con.execute("SELECT * FROM promo_codes ORDER BY id DESC")]), 201

    @app.put("/admin/api/promos/<int:pid>")
    def admin_promo_update(pid):
        need_admin()
        con = get_con()
        code, kind, value, mn, mx, ex, act = promo_fields(body())
        if con.execute("SELECT 1 FROM promo_codes WHERE code=? AND id!=?", (code, pid)).fetchone():
            raise ShopError("exists", "Такой промокод уже есть", 409)
        con.execute("UPDATE promo_codes SET code=?,kind=?,value=?,min_total=?,max_uses=?,expires_at=?,active=? WHERE id=?",
                    (code, kind, value, mn, mx, ex, act, pid))
        return jsonify(promos=[dict(r) for r in con.execute("SELECT * FROM promo_codes ORDER BY id DESC")])

    @app.delete("/admin/api/promos/<int:pid>")
    def admin_promo_delete(pid):
        need_admin()
        con = get_con()
        con.execute("DELETE FROM promo_codes WHERE id=?", (pid,))
        return jsonify(promos=[dict(r) for r in con.execute("SELECT * FROM promo_codes ORDER BY id DESC")])

    @app.get("/admin/api/reviews")
    def admin_reviews():
        need_admin()
        rows = get_con().execute("SELECT r.id,r.author,r.rating,r.text,r.created_at,p.name product FROM reviews r "
                                 "LEFT JOIN products p ON p.id=r.product_id ORDER BY r.id DESC LIMIT 200").fetchall()
        return jsonify(reviews=[dict(r) for r in rows])

    @app.delete("/admin/api/reviews/<int:rid>")
    def admin_review_delete(rid):
        need_admin()
        get_con().execute("DELETE FROM reviews WHERE id=?", (rid,))
        return jsonify(ok=True)

    PUBLIC_KEYS = ["shop_name", "phone", "whatsapp", "address", "hours", "announcement", "delivery_ru", "delivery_tg",
                   "payment_ru", "payment_tg", "warranty_ru", "warranty_tg", "guest_checkout", "currency_ru",
                   "currency_tg"]

    def system_info(con):
        s = sv.settings(con)
        return {"mail_provider": mailer.provider(), "bot_enabled": tg.enabled(), "bot_username": tg.bot_username() if tg.enabled() else "",
                "ai_enabled": bool(os.environ.get("ANTHROPIC_API_KEY")),
                "owner_paired": bool(s.get("owner_chat_id")),
                "ai_model": os.environ.get("AI_MODEL", "claude-sonnet-5-5")}

    @app.get("/admin/api/settings")
    def admin_settings():
        need_admin()
        con = get_con()
        s = sv.settings(con)
        return jsonify(settings={k: s.get(k, "") for k in PUBLIC_KEYS}, system=system_info(con))

    @app.put("/admin/api/settings")
    def admin_settings_save():
        need_admin()
        con = get_con()
        d = {k: v for k, v in body().items() if k in PUBLIC_KEYS}
        if "guest_checkout" in d:
            d["guest_checkout"] = "1" if d["guest_checkout"] in (True, 1, "1", "true") else "0"
        for k in list(d):
            d[k] = str(d[k]).strip()[:1000]
        sv.set_settings(con, d)
        s = sv.settings(con)
        return jsonify(settings={k: s.get(k, "") for k in PUBLIC_KEYS}, system=system_info(con))

    @app.post("/admin/api/owner-pair")
    def admin_owner_pair():
        """Создаёт одноразовую ссылку: владелец открывает её в Telegram и бот запоминает его чат для уведомлений."""
        need_admin()
        con = get_con()
        if not tg.enabled():
            raise ShopError("bot_off", "Сначала впишите TELEGRAM_BOT_TOKEN в файл .env и перезапустите магазин", 503)
        token = sv.owner_pair_create(con)
        return jsonify(url="https://t.me/%s?start=owner_%s" % (tg.bot_username(), token), expires_in=900)

    @app.post("/admin/api/owner-unpair")
    def admin_owner_unpair():
        need_admin()
        sv.set_settings(get_con(), {"owner_chat_id": ""})
        return jsonify(ok=True)

    @app.post("/admin/api/test-telegram")
    def admin_test_telegram():
        need_admin()
        con = get_con()
        ok = sv.notify_owner(con, "Проверка связи: уведомления MironShop работают ✅")
        if not ok:
            raise ShopError("tg_fail", "Не удалось отправить. Проверьте токен и привязку владельца", 502)
        return jsonify(ok=True)

    import erp
    erp.register(app, get_con, body, rate, save_image)
    return app


app = None


def get_app():
    global app
    if app is None:
        app = create_app()
    return app


if __name__ == "__main__":
    get_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", 4444)), debug=False)
