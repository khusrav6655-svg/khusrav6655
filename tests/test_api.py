import io
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import cleanup, fresh_env  # noqa: E402
from fake_servers import FakeMail, FakeTelegram  # noqa: E402

H = {"X-Requested-With": "fetch"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tgs = FakeTelegram()
        self.mail = FakeMail()
        self.dir = fresh_env(self.tgs.url, extra={"BREVO_API_KEY": "brevo-test-key", "MAIL_FROM": "shop@example.com",
                                                  "MAIL_API_BASE": self.mail.url})
        for k in ("RESEND_API_KEY", "SMTP_HOST"):
            os.environ.pop(k, None)
        import manage
        import app as appmod
        import db
        db.init_db()
        manage.make_admin("owner", "strongpass1")
        manage.seed_demo()
        self.app = appmod.create_app()
        self.c = self.app.test_client()
        self.db = db
        self.sv = __import__("services")

    def tearDown(self):
        self.tgs.stop()
        self.mail.stop()
        cleanup(self.dir)

    def j(self, method, url, data=None, client=None, headers=H):
        c = client or self.c
        kw = {"headers": headers}
        if data is not None:
            kw["json"] = data
        r = getattr(c, method)(url, **kw)
        return r.status_code, (r.get_json(silent=True) or {})

    def products(self):
        """Все товары демо-каталога (через постраничный /api/catalog)."""
        out, page = [], 1
        while True:
            d = self.j("get", "/api/catalog?per=100&sort=cheap&page=%d" % page)[1]
            out += d["products"]
            if not d["more"]:
                return out
            page += 1

    def admin(self):
        c = self.app.test_client()
        self.assertEqual(self.j("post", "/admin/api/login", {"username": "owner", "password": "strongpass1"}, c)[0], 200)
        return c


class TestPublic(Base):
    def test_bootstrap_has_no_product_list_and_hidden_products_are_hidden(self):
        st, d = self.j("get", "/api/bootstrap")
        self.assertEqual(st, 200)
        self.assertNotIn("products", d)  # каталог приходит постранично
        self.assertGreater(len(d["categories"]), 10)
        self.assertEqual(set(d["home"]), {"popular", "news", "sale"})
        self.assertTrue(d["home"]["news"])
        ps = self.products()
        n = len(ps)
        self.assertGreater(n, 20)
        a = self.admin()
        pid = ps[0]["id"]
        self.j("put", "/admin/api/products/%d" % pid, {"hidden": True}, a)
        ps2 = self.products()
        self.assertEqual(len(ps2), n - 1)
        self.assertNotIn(pid, [p["id"] for p in ps2])
        self.assertEqual(self.j("get", "/api/catalog?ids=%d" % pid)[1]["products"], [])  # скрытый не отдаётся и по id

    def test_csrf_header_required(self):
        st, d = self.j("post", "/api/auth/login", {"phone": "1", "password": "x"}, headers={})
        self.assertEqual(st, 403)

    def test_security_headers(self):
        r = self.c.get("/api/bootstrap")
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")

    def test_admin_endpoints_need_login(self):
        for m, u in [("get", "/admin/api/products"), ("get", "/admin/api/orders"), ("get", "/admin/api/stats"),
                     ("get", "/admin/api/customers"), ("get", "/admin/api/settings"), ("post", "/admin/api/upload"),
                     ("delete", "/admin/api/products/1"), ("post", "/admin/api/products")]:
            st, d = self.j(m, u, {} if m != "get" else None)
            self.assertEqual(st, 401, u)

    def test_sql_injection_attempt_is_harmless(self):
        st, d = self.j("get", "/api/products/1%27%20OR%201=1--/reviews")
        self.assertIn(st, (200, 404))
        st, d = self.j("post", "/api/auth/login", {"phone": "' OR 1=1 --", "password": "' OR '1'='1"})
        self.assertEqual(st, 401)


class TestOrders(Base):

    def test_guest_order_uses_server_prices_and_stock(self):
        p = [x for x in self.products() if x["name"] == "Автомат IEK 16А"][0]
        stock0 = p["stock"]
        st, d = self.j("post", "/api/orders", {"name": "Али", "phone": "92 601 20 02", "delivery": "pickup",
                                               "items": [{"id": p["id"], "qty": 3, "price": 1}]})
        self.assertEqual(st, 201, d)
        o = d["order"]
        self.assertEqual(o["total"], p["price"] * 3)  # цена из базы, а не из запроса
        self.assertEqual(o["phone"], "992926012002")
        self.assertTrue(o["number"].startswith("MS-"))
        p2 = [x for x in self.products() if x["id"] == p["id"]][0]
        self.assertEqual(p2["stock"], stock0 - 3)

    def test_out_of_stock_rejected_and_nothing_changes(self):
        ps = self.products()
        a, b = ps[0], ps[1]
        st, d = self.j("post", "/api/orders", {"name": "Али", "phone": "926012002", "items": [
            {"id": a["id"], "qty": 1}, {"id": b["id"], "qty": b["stock"] + 1}]})
        self.assertEqual(st, 409)
        a2 = [x for x in self.products() if x["id"] == a["id"]][0]
        self.assertEqual(a2["stock"], a["stock"])  # первая позиция не списалась

    def test_validation(self):
        pid = self.products()[0]["id"]
        for payload in [{"name": "", "phone": "926012002"}, {"name": "A", "phone": "12"},
                        {"name": "A", "phone": "926012002", "delivery": "delivery", "address": ""}]:
            payload["items"] = [{"id": pid, "qty": 1}]
            self.assertEqual(self.j("post", "/api/orders", payload)[0], 400)
        for items in [[], [{"id": pid, "qty": 0}], [{"id": pid, "qty": -5}], [{"id": 99999, "qty": 1}], "x"]:
            st, _ = self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "items": items})
            self.assertIn(st, (400, 409))

    def test_guest_checkout_can_be_disabled(self):
        a = self.admin()
        self.j("put", "/admin/api/settings", {"guest_checkout": False}, a)
        pid = self.products()[0]["id"]
        st, d = self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "items": [{"id": pid, "qty": 1}]})
        self.assertEqual(st, 401)
        self.assertEqual(d["error"], "login_required")

    def test_promo(self):
        a = self.admin()
        st, d = self.j("post", "/admin/api/promos", {"code": "sale10", "kind": "percent", "value": 10, "max_uses": 1}, a)
        self.assertEqual(st, 201)
        p = self.products()[0]
        st, d = self.j("post", "/api/promo/check", {"code": "SALE10", "items": [{"id": p["id"], "qty": 10}]})
        self.assertEqual(st, 200)
        self.assertAlmostEqual(d["discount"], p["price"] * 10 * 0.1, 2)
        st, d = self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "promo": "sale10",
                                               "items": [{"id": p["id"], "qty": 10}]})
        self.assertEqual(st, 201)
        self.assertAlmostEqual(d["order"]["total"], p["price"] * 10 * 0.9, 2)
        st, d = self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "promo": "sale10",
                                               "items": [{"id": p["id"], "qty": 1}]})
        self.assertEqual(st, 400)  # лимит использований исчерпан
        st, d = self.j("post", "/api/promo/check", {"code": "NOPE", "items": [{"id": p["id"], "qty": 1}]})
        self.assertEqual(st, 400)

    def test_cancel_restores_stock_and_cannot_reopen(self):
        a = self.admin()
        p = self.products()[0]
        st, d = self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "items": [{"id": p["id"], "qty": 5}]})
        oid = d["order"]["id"]
        self.assertEqual(self.j("put", "/admin/api/orders/%d/status" % oid, {"status": "cancelled"}, a)[0], 200)
        self.assertEqual([x for x in self.products() if x["id"] == p["id"]][0]["stock"], p["stock"])
        self.assertEqual(self.j("put", "/admin/api/orders/%d/status" % oid, {"status": "new"}, a)[0], 409)
        self.assertEqual(self.j("put", "/admin/api/orders/%d/status" % oid, {"status": "bogus"}, a)[0], 400)

    def test_owner_notified_in_telegram(self):
        self.sv.set_settings(self.db.connect(), {"owner_chat_id": "777"})
        p = self.products()[0]
        self.j("post", "/api/orders", {"name": "Али", "phone": "926012002", "items": [{"id": p["id"], "qty": 2}]})
        msgs = self.tgs.sent(777)
        self.assertEqual(len(msgs), 1)
        self.assertIn("Новый заказ", msgs[0]["text"])
        self.assertIn(p["name"], msgs[0]["text"])

    def test_telegram_down_does_not_break_order(self):
        self.sv.set_settings(self.db.connect(), {"owner_chat_id": "777"})
        os.environ["TELEGRAM_API_BASE"] = "http://127.0.0.1:1"
        p = self.products()[0]
        st, d = self.j("post", "/api/orders", {"name": "Али", "phone": "926012002", "items": [{"id": p["id"], "qty": 1}]})
        self.assertEqual(st, 201)


class TestAuth(Base):
    def register(self, email="ali@example.com", password="secret12"):
        st, d = self.j("post", "/api/auth/register/start", {"email": email})
        self.assertEqual(st, 200, d)
        self.assertEqual(d["email"], "al***@example.com")  # адрес в ответе скрыт частично
        code = self.mail.last_code(email)
        self.assertIsNotNone(code)
        self.assertEqual(self.j("post", "/api/auth/verify", {"token": d["token"], "code": code})[0], 200)
        return self.j("post", "/api/auth/finish", {"token": d["token"], "password": password}), d["token"]

    def test_full_registration_login_logout_reset(self):
        (st, d), _ = self.register()
        self.assertEqual(st, 200, d)
        self.assertEqual(d["me"]["email"], "ali@example.com")
        self.assertEqual(d["me"]["phone"], "")  # телефон при регистрации не нужен и не хранится
        self.assertEqual(self.j("get", "/api/bootstrap")[1]["me"]["email"], "ali@example.com")
        mail = self.mail.mails[0]
        self.assertEqual((mail["provider"], mail["key"], mail["from"]), ("brevo", "brevo-test-key", "shop@example.com"))
        self.assertIn(self.mail.last_code(), mail["subject"])
        self.assertEqual(self.j("post", "/api/auth/logout", {})[0], 200)
        self.assertIsNone(self.j("get", "/api/bootstrap")[1]["me"])
        self.assertEqual(self.j("post", "/api/auth/login", {"email": "ali@example.com", "password": "wrong"})[0], 401)
        self.assertEqual(self.j("post", "/api/auth/login", {"email": "ALI@Example.com", "password": "secret12"})[0], 200)  # регистр не важен
        # дубликат почты
        self.assertEqual(self.j("post", "/api/auth/register/start", {"email": "ali@example.com"})[0], 409)
        # восстановление пароля
        self.j("post", "/api/auth/logout", {})
        st, d = self.j("post", "/api/auth/reset/start", {"email": "ali@example.com"})
        self.assertEqual(st, 200, d)
        code = self.mail.last_code("ali@example.com")
        self.assertEqual(self.j("post", "/api/auth/verify", {"token": d["token"], "code": code})[0], 200)
        self.assertEqual(self.j("post", "/api/auth/finish", {"token": d["token"], "password": "newpass99"})[0], 200)
        self.j("post", "/api/auth/logout", {})
        self.assertEqual(self.j("post", "/api/auth/login", {"email": "ali@example.com", "password": "secret12"})[0], 401)
        self.assertEqual(self.j("post", "/api/auth/login", {"email": "ali@example.com", "password": "newpass99"})[0], 200)

    def test_legacy_phone_users_can_still_log_in(self):
        con = self.db.connect()
        from werkzeug.security import generate_password_hash
        con.execute("INSERT INTO users(name,phone,password_hash,created_at) VALUES('Старый','992926012002',?,1)",
                    (generate_password_hash("oldpass1"),))
        st, d = self.j("post", "/api/auth/login", {"phone": "92 601 20 02", "password": "oldpass1"})
        self.assertEqual(st, 200, d)
        self.assertEqual((d["me"]["name"], d["me"]["phone"], d["me"]["email"]), ("Старый", "992926012002", ""))

    def test_reset_does_not_reveal_unknown_email(self):
        st, d = self.j("post", "/api/auth/reset/start", {"email": "nobody@example.com"})
        self.assertEqual(st, 200)  # ответ как у существующей почты
        self.assertEqual(len(self.mail.mails), 0)  # но письмо не уходит
        st, r = self.j("post", "/api/auth/verify", {"token": d["token"], "code": "123456"})
        self.assertEqual((st, r["error"]), (400, "wrong_code"))
        self.assertEqual(self.j("post", "/api/auth/finish", {"token": d["token"], "password": "secret12"})[0], 409)

    def test_bad_email_and_resend(self):
        for bad in ("", "abc", "a@b", "a b@c.com", "x@@y.com"):
            self.assertEqual(self.j("post", "/api/auth/register/start", {"email": bad})[0], 400, bad)
        st, d = self.j("post", "/api/auth/register/start", {"email": "ali@example.com"})
        first = self.mail.last_code()
        self.assertEqual(self.j("post", "/api/auth/resend", {"token": d["token"]})[0], 200)
        self.assertEqual(len(self.mail.mails), 2)
        second = self.mail.last_code()
        if first != second:  # старый код после повторной отправки уже не подходит
            self.assertEqual(self.j("post", "/api/auth/verify", {"token": d["token"], "code": first})[0], 400)
        self.assertEqual(self.j("post", "/api/auth/verify", {"token": d["token"], "code": second})[0], 200)
        self.assertEqual(self.j("post", "/api/auth/resend", {"token": "nonsense"})[0], 410)

    def test_wrong_code_rejected_and_locked_after_5(self):
        st, d = self.j("post", "/api/auth/register/start", {"email": "ali@example.com"})
        code = self.mail.last_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            self.assertEqual(self.j("post", "/api/auth/verify", {"token": d["token"], "code": wrong})[0], 400)
        st, r = self.j("post", "/api/auth/verify", {"token": d["token"], "code": code})
        self.assertEqual(st, 429)  # даже верный код после 5 ошибок не принимается
        self.assertEqual(self.j("post", "/api/auth/finish", {"token": d["token"], "password": "secret12"})[0], 409)

    def test_cannot_finish_without_verified_code(self):
        st, d = self.j("post", "/api/auth/register/start", {"email": "ali@example.com"})
        self.assertEqual(self.j("post", "/api/auth/finish", {"token": d["token"], "password": "secret12"})[0], 409)

    def test_weak_password_and_expired_code(self):
        st, d = self.j("post", "/api/auth/register/start", {"email": "ali@example.com"})
        code = self.mail.last_code()
        self.j("post", "/api/auth/verify", {"token": d["token"], "code": code})
        self.assertEqual(self.j("post", "/api/auth/finish", {"token": d["token"], "password": "123"})[0], 400)
        con = self.db.connect()
        con.execute("UPDATE pending_auth SET code_expires=1, verified=0")
        self.assertEqual(self.j("post", "/api/auth/verify", {"token": d["token"], "code": code})[0], 410)

    def test_registration_unavailable_without_mail_settings(self):
        for k in ("BREVO_API_KEY", "RESEND_API_KEY", "SMTP_HOST", "MAIL_FROM"):
            os.environ.pop(k, None)
        st, d = self.j("post", "/api/auth/register/start", {"email": "ali@example.com"})
        self.assertEqual((st, d["error"]), (503, "mail_off"))
        self.assertFalse(self.j("get", "/api/bootstrap")[1]["settings"]["email_auth"])

    def test_mail_provider_failure_is_reported_and_leaves_no_pending(self):
        self.mail.fail = True
        st, d = self.j("post", "/api/auth/register/start", {"email": "ali@example.com"})
        self.assertEqual((st, d["error"]), (502, "mail_failed"))
        self.assertEqual(self.db.connect().execute("SELECT COUNT(*) FROM pending_auth").fetchone()[0], 0)

    def test_resend_provider_format(self):
        os.environ.pop("BREVO_API_KEY"); os.environ["RESEND_API_KEY"] = "re_test"
        st, d = self.j("post", "/api/auth/register/start", {"email": "ali@example.com"})
        self.assertEqual(st, 200, d)
        m = self.mail.mails[0]
        self.assertEqual((m["provider"], m["key"]), ("resend", "Bearer re_test"))
        self.assertIn("shop@example.com", m["from"])

    def test_favorites_cart_orders_for_user(self):
        (st, d), _ = self.register()
        ps = self.products()
        ids = [ps[0]["id"], ps[1]["id"], 99999]
        st, f = self.j("put", "/api/my/favorites", {"ids": ids})
        self.assertEqual(sorted(f["ids"]), sorted(ids[:2]))
        self.j("put", "/api/my/cart", {"items": [{"id": ps[0]["id"], "qty": 2}]})
        b = self.j("get", "/api/bootstrap")[1]
        self.assertEqual(b["cart"], [{"id": ps[0]["id"], "qty": 2}])
        self.assertEqual(len(b["favorites"]), 2)
        self.assertEqual(self.j("post", "/api/orders", {"delivery": "pickup", "items": b["cart"]})[0], 400)  # телефона в профиле нет
        st, o = self.j("post", "/api/orders", {"name": "Али", "phone": "926012002", "delivery": "pickup", "items": b["cart"]})
        self.assertEqual(st, 201, o)
        self.assertEqual(o["order"]["name"], "Али")
        self.assertEqual(len(self.j("get", "/api/my/orders")[1]["orders"]), 1)
        self.assertEqual(self.j("get", "/api/bootstrap")[1]["cart"], [])  # корзина очищена после заказа

    def test_reviews_require_login(self):
        ps = self.products()
        pid = ps[0]["id"]
        self.assertEqual(self.j("post", "/api/products/%d/reviews" % pid, {"rating": 5})[0], 401)
        self.register()
        self.assertEqual(self.j("post", "/api/products/%d/reviews" % pid, {"rating": 9})[0], 400)
        self.assertEqual(self.j("post", "/api/products/%d/reviews" % pid, {"rating": 4, "text": "<b>ок</b>"})[0], 200)
        rv = self.j("get", "/api/products/%d/reviews" % pid)[1]["reviews"]
        self.assertEqual(len(rv), 1)
        p = [x for x in self.products() if x["id"] == pid][0]
        self.assertEqual((p["rating"], p["reviews"]), (4.0, 1))


class TestAdmin(Base):
    def test_login_and_wrong_password(self):
        self.assertEqual(self.j("post", "/admin/api/login", {"username": "owner", "password": "bad"})[0], 401)
        self.assertEqual(self.j("post", "/admin/api/login", {"username": "nobody", "password": "strongpass1"})[0], 401)
        a = self.admin()
        self.assertEqual(self.j("get", "/admin/api/me", client=a)[1]["admin"], "owner")
        self.j("post", "/admin/api/logout", {}, a)
        self.assertEqual(self.j("get", "/admin/api/products", client=a)[0], 401)

    def test_customer_session_is_not_admin(self):
        c = self.app.test_client()
        self.assertEqual(self.j("get", "/admin/api/products", client=c)[0], 401)

    def test_product_crud_and_validation(self):
        a = self.admin()
        cats = self.j("get", "/admin/api/products", client=a)[1]["categories"]
        st, d = self.j("post", "/admin/api/products", {"name": "Тест", "price": "12,5", "stock": 7,
                                                       "category_id": cats[0]["id"], "specs": "Ток: 16 А; Тип: C"}, a)
        self.assertEqual(st, 201, d)
        p = d["product"]
        self.assertEqual((p["price"], p["stock"], p["specs"]["Ток"]), (12.5, 7, "16 А"))
        self.assertEqual(self.j("post", "/admin/api/products", {"name": "", "price": 1}, a)[0], 400)
        self.assertEqual(self.j("post", "/admin/api/products", {"name": "X", "price": -1}, a)[0], 400)
        self.assertEqual(self.j("post", "/admin/api/products", {"name": "X", "price": "abc"}, a)[0], 400)
        self.assertEqual(self.j("post", "/admin/api/products", {"name": "X", "price": 1, "image": "javascript:alert(1)"}, a)[0], 400)
        st, d = self.j("put", "/admin/api/products/%d" % p["id"], {"price": 99, "stock": 0, "old_price": 120}, a)
        self.assertEqual((d["product"]["price"], d["product"]["stock"], d["product"]["old_price"]), (99, 0, 120))
        self.assertEqual(self.j("delete", "/admin/api/products/%d" % p["id"], client=a)[0], 200)
        self.assertEqual(self.j("put", "/admin/api/products/%d" % p["id"], {"price": 1}, a)[0], 404)

    def test_delete_product_keeps_order_history(self):
        a = self.admin()
        ps = self.products()
        st, d = self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "items": [{"id": ps[0]["id"], "qty": 1}]})
        self.j("delete", "/admin/api/products/%d" % ps[0]["id"], client=a)
        o = self.j("get", "/admin/api/orders", client=a)[1]["orders"][0]
        self.assertEqual(o["items"][0]["name"], ps[0]["name"])

    def test_upload_image(self):
        from PIL import Image
        a = self.admin()
        buf = io.BytesIO()
        Image.new("RGBA", (2000, 1500), (255, 0, 0, 128)).save(buf, "PNG")
        buf.seek(0)
        r = a.post("/admin/api/upload", data={"file": (buf, "x.png")}, headers=H, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 201, r.get_json())
        url = r.get_json()["url"]
        got = self.c.get(url)
        self.assertEqual(got.status_code, 200)
        img = Image.open(io.BytesIO(got.data))
        self.assertLessEqual(max(img.size), 1000)
        bad = a.post("/admin/api/upload", data={"file": (io.BytesIO(b"<?php echo 1;?>"), "x.php")}, headers=H,
                     content_type="multipart/form-data")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.c.get("/uploads/../secret.key").status_code, 404)

    def test_stats_customers_categories_settings_reviews(self):
        a = self.admin()
        ps = self.products()
        self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "items": [{"id": ps[0]["id"], "qty": 4}]})
        s = self.j("get", "/admin/api/stats?days=7", client=a)[1]
        self.assertEqual(s["orders"], 1)
        self.assertEqual(s["revenue"], ps[0]["price"] * 4)
        self.assertEqual(len(s["series"]), 7)
        self.assertEqual(s["top"][0]["qty"], 4)
        self.assertEqual(self.j("get", "/admin/api/customers", client=a)[0], 200)
        st, d = self.j("post", "/admin/api/categories", {"name_ru": "Новая", "name_tg": "Нав", "color": "#112233"}, a)
        self.assertEqual(st, 201)
        cid = d["id"]
        st, d = self.j("put", "/admin/api/categories/%d" % cid, {"name_ru": "Новая2", "color": "bad"}, a)
        self.assertEqual([c for c in d["categories"] if c["id"] == cid][0]["color"], "#64748b")
        self.assertEqual(self.j("delete", "/admin/api/categories/%d" % cid, client=a)[0], 200)
        st, d = self.j("put", "/admin/api/settings", {"phone": "+992 11", "evil": "x", "announcement": "Акция!"}, a)
        self.assertEqual(d["settings"]["phone"], "+992 11")
        self.assertNotIn("evil", d["settings"])
        self.assertEqual(self.j("get", "/api/bootstrap")[1]["settings"]["announcement"], "Акция!")
        self.assertNotIn("owner_chat_id", json.dumps(self.j("get", "/api/bootstrap")[1]))  # приватное не утекает

    def test_owner_pairing_token_is_single_use(self):
        a = self.admin()
        st, d = self.j("post", "/admin/api/owner-pair", {}, a)
        self.assertEqual(st, 200)
        token = d["url"].split("owner_")[1]
        con = self.db.connect()
        self.assertFalse(self.sv.owner_pair_consume(con, "wrong", 42))
        self.assertTrue(self.sv.owner_pair_consume(con, token, 42))
        self.assertFalse(self.sv.owner_pair_consume(con, token, 43))  # повторно нельзя
        self.assertEqual(self.sv.settings(con)["owner_chat_id"], "42")
        self.assertEqual(self.j("post", "/admin/api/test-telegram", {}, a)[0], 200)
        self.assertEqual(self.tgs.sent(42)[-1]["text"].startswith("Проверка связи"), True)

    def test_change_password(self):
        a = self.admin()
        self.assertEqual(self.j("post", "/admin/api/password", {"old": "x", "new": "newpassword1"}, a)[0], 401)
        self.assertEqual(self.j("post", "/admin/api/password", {"old": "strongpass1", "new": "short"}, a)[0], 400)
        self.assertEqual(self.j("post", "/admin/api/password", {"old": "strongpass1", "new": "newpassword1"}, a)[0], 200)
        self.assertEqual(self.j("post", "/admin/api/login", {"username": "owner", "password": "newpassword1"})[0], 200)


class TestRateLimit(Base):
    def test_admin_login_bruteforce_blocked(self):
        os.environ["RATE_LIMIT"] = "1"
        import app as appmod
        appmod._hits.clear()
        codes = [self.j("post", "/admin/api/login", {"username": "owner", "password": "bad%d" % i})[0] for i in range(9)]
        self.assertEqual(codes[:6], [401] * 6)
        self.assertIn(429, codes[6:])
        # даже верный пароль теперь не пускает, пока действует блокировка
        self.assertEqual(self.j("post", "/admin/api/login", {"username": "owner", "password": "strongpass1"})[0], 429)
        os.environ["RATE_LIMIT"] = "0"


class TestServices(unittest.TestCase):
    def test_phone_and_search(self):
        fresh_env(token=None)
        import services as sv
        self.assertEqual(sv.norm_phone("92-601-20-02"), "992926012002")
        self.assertEqual(sv.norm_phone("+992 92 601 20 02"), "992926012002")
        self.assertEqual(sv.norm_phone("00992926012002"), "992926012002")
        self.assertEqual(sv.norm_phone("12"), "")
        self.assertEqual(sv.norm_phone(""), "")


if __name__ == "__main__":
    unittest.main(verbosity=1)


class TestAnalytics(Base):
    def track(self, vid, sid, typ, **kw):
        d = {"vid": vid, "sid": sid, "type": typ}
        d.update(kw)
        return self.j("post", "/api/track", d)[0]

    def test_tracking_validation_and_bots(self):
        self.assertEqual(self.track("visitor0001", "session0001", "visit", ref="https://t.me/x", device="mobile", lang="ru"), 200)
        self.assertEqual(self.track("short", "session0001", "visit"), 400)
        self.assertEqual(self.track("visitor0001", "session0001", "hack"), 400)
        n = self.db.connect().execute("SELECT COUNT(*) FROM events").fetchone()[0]
        r = self.c.post("/api/track", json={"vid": "visitor0002", "sid": "session0002", "type": "visit"},
                        headers=dict(H, **{"User-Agent": "Googlebot/2.1"}))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.db.connect().execute("SELECT COUNT(*) FROM events").fetchone()[0], n)  # бот не считается
        self.assertEqual(self.j("post", "/api/track", {"vid": "visitor0003", "sid": "session0003", "type": "visit"}, headers={})[0], 403)

    def test_week_comparison_sources_funnel(self):
        con = self.db.connect()
        t = self.db.now()
        day = 86400
        def ev(vid, sid, typ, ts, ref="", dev="mobile", pid=None):
            con.execute("INSERT INTO events(ts,vid,sid,type,product_id,ref,device,lang) VALUES(?,?,?,?,?,?,?,?)",
                        (ts, vid, sid, typ, pid, ref, dev, "ru"))
        # прошлая неделя: 2 посетителя; эта неделя: 4 посетителя (двое вернулись)
        for i in range(2):
            ev("vprev%04d" % i, "sprev%04d" % i, "visit", t - 10 * day, "google")
        for i in range(4):
            ev("vnow%05d" % i, "snow%05d" % i, "visit", t - 2 * day, "telegram" if i < 3 else "direct", "desktop" if i == 3 else "mobile")
        ev("vnow00000", "snow00000", "product", t - 2 * day, pid=1)
        ev("vnow00000", "snow00000", "cart", t - 2 * day)
        ev("vnow00000", "snow00000", "checkout", t - 2 * day)
        a = self.admin()
        self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "items": [{"id": 1, "qty": 1}]})
        s = self.j("get", "/admin/api/analytics?days=30", client=a)[1]
        self.assertEqual(s["compare"]["visitors"]["now"], 4)
        self.assertEqual(s["compare"]["visitors"]["before"], 2)
        self.assertEqual(s["compare"]["visitors"]["delta"], 100.0)
        self.assertEqual(s["verdict"], "better")
        self.assertEqual(len(s["weeks"]), 8)
        self.assertEqual(s["weeks"][-1]["visitors"], 4)
        self.assertEqual(s["weeks"][-2]["visitors"], 2)
        src = {x["name"]: x["n"] for x in s["sources"]}
        self.assertEqual((src["telegram"], src["direct"], src["google"]), (3, 1, 2))
        f = {x["key"]: x["value"] for x in s["funnel"]}
        self.assertEqual((f["sessions"], f["product"], f["cart"], f["checkout"], f["orders"]), (6, 1, 1, 1, 1))
        self.assertEqual({x["name"]: x["n"] for x in s["devices"]}["desktop"], 1)
        self.assertEqual(len(s["hours"]), 24)
        self.assertEqual(len(s["series"]), 30)
        self.assertEqual(s["new_vs_returning"]["new"], 6)

    def test_customers_segments_and_detail(self):
        a = self.admin()
        con = self.db.connect()
        t = self.db.now()
        for i, (created, last) in enumerate([(t - 2 * 86400, None), (t - 90 * 86400, t - 60 * 86400), (t - 40 * 86400, t - 3 * 86400), (t - 50 * 86400, None)]):
            uid = con.execute("INSERT INTO users(name,phone,password_hash,created_at) VALUES(?,?,?,?)",
                              ("U%d" % i, "99290000000%d" % i, "x", created)).lastrowid
            if last:
                con.execute("INSERT INTO orders(number,user_id,name,phone,subtotal,total,status,created_at,updated_at) "
                            "VALUES(?,?,?,?,10,10,'completed',?,?)", ("MS-X-%d" % i, uid, "U", "1", last, last))
        d = self.j("get", "/admin/api/customers", client=a)[1]
        self.assertEqual(d["segments"], {"new": 1, "sleeping": 1, "active": 1, "never": 1})
        uid = [c for c in d["customers"] if c["segment"] == "active"][0]["id"]
        det = self.j("get", "/admin/api/customers/%d" % uid, client=a)[1]
        self.assertEqual(len(det["orders"]), 1)
        self.assertEqual(self.j("get", "/admin/api/customers/9999", client=a)[0], 404)


class TestCatalog(Base):
    def cat(self, qs):
        st, d = self.j("get", "/api/catalog?" + qs)
        self.assertEqual(st, 200, d)
        return d

    def test_pages_sort_and_totals(self):
        d = self.cat("per=10&sort=cheap")
        self.assertEqual(len(d["products"]), 10)
        self.assertGreater(d["total"], 20)
        self.assertEqual(d["pages"], -(-d["total"] // 10))
        self.assertTrue(d["more"])
        prices = [p["price"] for p in d["products"]]
        self.assertEqual(prices, sorted(prices))
        d2 = self.cat("per=10&sort=cheap&page=2")
        self.assertIsNone(d2["total"])  # на следующих страницах общее число не пересчитывается
        self.assertEqual(self.cat("per=10&sort=cheap&page=2&count=1")["total"], d["total"])
        self.assertGreaterEqual(d2["products"][0]["price"], prices[-1])
        self.assertFalse({p["id"] for p in d["products"]} & {p["id"] for p in d2["products"]})
        self.assertEqual(self.cat("per=500")["per"], 100)  # потолок размера страницы

    def test_search_filters_stock_and_brands(self):
        d = self.cat("q=" + "автомат")
        self.assertTrue(d["products"])
        self.assertTrue(all("автомат" in (p["name"] + p["description"] + p["brand"]).lower() for p in d["products"]))
        self.assertEqual(self.cat("q=AВТОМАТ")["total"], d["total"])            # регистр и смешанные латиница/кириллица
        self.assertEqual(self.cat("q=zzzневозможно")["total"], 0)
        self.assertEqual(self.cat("q=_")["total"], 0)                            # «_» ищется как символ, а не как шаблон «любой символ»
        cid = d["products"][0]["category_id"]
        c = self.cat("cat=%d&brands=1" % cid)
        self.assertTrue(all(p["category_id"] == cid for p in c["products"]))
        self.assertIsInstance(c["brands"], list)
        lo = self.cat("min=100&max=300&per=100")
        self.assertTrue(all(100 <= p["price"] <= 300 for p in lo["products"]))
        self.assertTrue(all(p["stock"] > 0 for p in self.cat("stock=1&per=100")["products"]))
        self.assertEqual(self.j("get", "/api/catalog?min=abc")[0], 400)
        self.assertEqual(self.j("get", "/api/catalog?cat=x")[0], 400)

    def test_popular_sort_uses_orders(self):
        ps = self.products()
        target = [p for p in ps if p["stock"] > 3][-1]
        self.assertEqual(self.j("post", "/api/orders", {"name": "A", "phone": "926012002", "items": [{"id": target["id"], "qty": 3}]})[0], 201)
        self.assertEqual(self.cat("sort=pop&per=5")["products"][0]["id"], target["id"])
        self.assertEqual(self.j("get", "/api/bootstrap")[1]["home"]["popular"][0]["id"], target["id"])

    def test_by_ids_and_search_updates_after_edit(self):
        ps = self.products()
        ids = ",".join(str(p["id"]) for p in ps[:3])
        self.assertEqual(len(self.cat("ids=" + ids)["products"]), 3)
        a = self.admin()
        pid = ps[0]["id"]
        self.j("put", "/admin/api/products/%d" % pid, {"name": "Уникальныйтоварзет"}, a)
        self.assertEqual([p["id"] for p in self.cat("q=уникальныйтоварзет")["products"]], [pid])
        st, c = self.j("post", "/admin/api/products", {"name": "Новый тест", "price": 10, "stock": 1, "sku": "SKU-1"}, a)
        self.assertEqual(st, 201, c)
        self.assertEqual(self.j("post", "/admin/api/products", {"name": "Дубль", "price": 10, "stock": 1, "sku": "SKU-1"}, a)[0], 409)
        self.assertEqual(self.cat("q=sku-1")["total"], 1)  # артикул тоже ищется

    def test_admin_list_search_and_hidden(self):
        a = self.admin()
        ps = self.products()
        self.j("put", "/admin/api/products/%d" % ps[0]["id"], {"hidden": True}, a)
        d = self.j("get", "/admin/api/products?per=100", client=a)[1]
        self.assertEqual(d["total"], len(ps))  # админ видит и скрытый товар
        self.assertEqual(self.cat("per=1")["total"], len(ps) - 1)
        self.assertTrue(d["categories"])
        self.assertEqual(self.j("get", "/admin/api/products", client=self.app.test_client())[0], 401)
        low = self.j("get", "/admin/api/products?low=1&per=100", client=a)[1]
        self.assertTrue(all(p["stock"] <= 5 for p in low["products"]))

    def test_bulk_discount_and_reset(self):
        a = self.admin()
        allp = self.products()
        before = {p["id"]: p["price"] for p in allp}
        st, r = self.j("post", "/admin/api/products/discount", {"percent": 10}, a)
        self.assertEqual((st, r["changed"]), (200, len(before)))
        after = {p["id"]: p for p in self.products()}
        pid = next(p["id"] for p in allp if not p["old_price"])  # товар, который не был на скидке
        self.assertAlmostEqual(after[pid]["price"], round(before[pid] * 0.9, 2), places=2)
        self.assertEqual(after[pid]["old_price"], before[pid])
        self.j("post", "/admin/api/products/discount", {"percent": 10}, a)  # повторно считается от старой цены, а не от скидочной
        self.assertAlmostEqual({p["id"]: p for p in self.products()}[pid]["price"], round(before[pid] * 0.9, 2), places=2)
        self.j("post", "/admin/api/products/discount", {"reset": True}, a)
        again = {p["id"]: p for p in self.products()}
        self.assertEqual(again[pid]["price"], before[pid])
        self.assertIsNone(again[pid]["old_price"])
        self.assertEqual(self.j("post", "/admin/api/products/discount", {"percent": 99}, a)[0], 400)

    def test_csv_import_add_update_and_encodings(self):
        a = self.admin()
        csv1 = "Артикул;Название;Цена;Категория;Бренд;Остаток\nA-1;Розетка тест;12,5;Тест-розетки;IEK;7\nA-2;Лампа тест;5;Тест-розетки;Philips;нет\n;Без цены;0;;;\n"
        def up(raw):
            import io
            c = a
            r = c.post("/admin/api/import", data={"file": (io.BytesIO(raw), "p.csv")}, headers=H, content_type="multipart/form-data")
            return r.status_code, r.get_json()
        st, r = up(csv1.encode("cp1251"))  # русский Excel сохраняет в cp1251 с «;»
        self.assertEqual((st, r["added"], r["updated"], r["skipped"], r["categories_created"]), (200, 2, 0, 1, 1), r)
        found = self.cat("q=розетка+тест")["products"]
        self.assertEqual((len(found), found[0]["price"], found[0]["stock"], found[0]["brand"]), (1, 12.5, 7, "IEK"))
        st, r = up(("Артикул,Название,Цена,Остаток\nA-1,Розетка тест 2,20,3\n").encode("utf-8-sig"))
        self.assertEqual((st, r["added"], r["updated"]), (200, 0, 1), r)  # обновилось по артикулу, не задвоилось
        found = self.cat("q=розетка+тест")["products"]
        self.assertEqual((len(found), found[0]["name"], found[0]["price"]), (1, "Розетка тест 2", 20))
        self.assertEqual(up(b"foo,bar\n1,2\n")[0], 400)
        self.assertEqual(self.j("post", "/admin/api/import", {}, client=self.app.test_client())[0], 401)

    def test_old_database_is_migrated_and_backfilled(self):
        con = self.db.connect()
        con.execute("UPDATE products SET search=NULL")
        self.db.init_db()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM products WHERE search IS NULL").fetchone()[0], 0)
        self.assertTrue(self.cat("q=автомат")["products"])
