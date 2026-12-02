import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base  # noqa: E402

O = "/office/api"


class Erp(Base):
    def setUp(self):
        super().setUp()
        self.owner = self.app.test_client()
        st, d = self.j("post", O + "/login", {"username": "owner", "password": "strongpass1"}, self.owner)
        self.assertEqual(st, 200)
        self.assertEqual(d["user"]["role"], "owner")

    def staff(self, role, name):
        self.assertEqual(self.j("post", O + "/staff", {"username": name, "password": "password123", "role": role, "name": name}, self.owner)[0], 201)
        c = self.app.test_client()
        self.assertEqual(self.j("post", O + "/login", {"username": name, "password": "password123"}, c)[0], 200)
        return c

    def product(self, name="Тест-товар", price=100, cost=60, stock=10, sku=None):
        st, d = self.j("post", O + "/products", {"name": name, "price": price, "cost": cost, "stock": stock, "sku": sku}, self.owner)
        self.assertEqual(st, 201, d)
        return d["product"]

    def stock_of(self, pid):
        return self.db.connect().execute("SELECT stock FROM products WHERE id=?", (pid,)).fetchone()[0]


class TestAccess(Erp):
    def test_login_required_and_wrong_password(self):
        c = self.app.test_client()
        self.assertEqual(self.j("get", O + "/reports/summary", None, c)[0], 401)
        self.assertEqual(self.j("post", O + "/login", {"username": "owner", "password": "bad"}, c)[0], 401)
        self.assertEqual(self.j("post", O + "/sales", {"items": []}, c, headers={})[0], 403)  # нет заголовка fetch

    def test_roles(self):
        seller, keeper = self.staff("seller", "anvar"), self.staff("storekeeper", "kamol")
        self.assertEqual(self.j("get", O + "/reports/summary", None, seller)[0], 403)
        self.assertEqual(self.j("get", O + "/staff", None, keeper)[0], 403)
        self.assertEqual(self.j("post", O + "/products", {"name": "X", "price": 1}, seller)[0], 403)
        self.assertEqual(self.j("post", O + "/receipts", {"items": []}, seller)[0], 403)
        self.assertEqual(self.j("post", O + "/sales", {"items": []}, keeper)[0], 403)
        self.assertEqual(self.j("get", O + "/partners?kind=supplier", None, seller)[0], 403)
        self.assertEqual(self.j("get", O + "/partners?kind=customer", None, keeper)[0], 403)

    def test_seller_does_not_see_cost(self):
        p = self.product(sku="A1")
        seller, keeper = self.staff("seller", "anvar"), self.staff("storekeeper", "kamol")
        s = self.j("get", O + "/pos/search?q=A1", None, seller)[1]["products"][0]
        self.assertNotIn("cost", s)
        k = self.j("get", O + "/pos/search?q=A1", None, keeper)[1]["products"][0]
        self.assertEqual(k["cost"], 60)

    def test_public_api_never_leaks_cost(self):
        self.product(name="Секретный", cost=55)
        d = self.j("get", "/api/catalog?q=секретный")[1]
        self.assertTrue(d["products"])
        self.assertNotIn("cost", d["products"][0])

    def test_staff_cannot_disable_self_and_inactive_cannot_login(self):
        self.staff("seller", "anvar")
        sid = [s for s in self.j("get", O + "/staff", None, self.owner)[1]["staff"] if s["username"] == "anvar"][0]["id"]
        self.j("put", O + "/staff/%d" % sid, {"active": False}, self.owner)
        self.assertEqual(self.j("post", O + "/login", {"username": "anvar", "password": "password123"}, self.app.test_client())[0], 401)
        me = self.j("get", O + "/staff", None, self.owner)[1]["staff"][0]
        self.assertEqual(self.j("put", O + "/staff/%d" % me["id"], {"active": False}, self.owner)[0], 400)


class TestSales(Erp):
    def test_barcode_exact_search(self):
        p = self.product(sku="4600001")
        d = self.j("get", O + "/pos/search?q=4600001", None, self.owner)[1]
        self.assertTrue(d["exact"])
        self.assertEqual(d["products"][0]["id"], p["id"])

    def test_sale_reduces_stock_and_profit(self):
        p = self.product(price=100, cost=60, stock=10)
        seller = self.staff("seller", "anvar")
        st, d = self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 3}]}, seller)
        self.assertEqual(st, 201, d)
        s = d["sale"]
        self.assertEqual((s["total"], s["paid"], s["debt"]), (300, 300, 0))
        self.assertEqual(self.stock_of(p["id"]), 7)
        r = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual((r["pos"]["revenue"], r["pos"]["cost"], r["pos"]["profit"]), (300, 180, 120))
        self.assertEqual(r["cash"]["cash"], 300)

    def test_no_oversell_and_atomic(self):
        a, b = self.product("A", stock=5), self.product("B", stock=1)
        st, d = self.j("post", O + "/sales", {"items": [{"product_id": a["id"], "qty": 2}, {"product_id": b["id"], "qty": 2}]}, self.owner)
        self.assertEqual(st, 409)
        self.assertEqual(self.stock_of(a["id"]), 5)  # первая позиция тоже откатилась
        self.assertEqual(self.j("get", O + "/sales", None, self.owner)[1]["total"], 0)

    def test_bad_quantities(self):
        p = self.product()
        for q in (0, -1, 1.5, "abc", None):
            self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": q}]}, self.owner)[0], 400, q)

    def test_seller_below_cost_blocked_owner_allowed(self):
        p = self.product(price=100, cost=60)
        seller = self.staff("seller", "anvar")
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1, "price": 50}]}, seller)[0], 403)
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1, "price": 50}]}, self.owner)[0], 201)
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1, "price": 80}]}, seller)[0], 201)  # скидка выше себестоимости — можно

    def test_discount(self):
        p = self.product(price=100, cost=60)
        st, d = self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 2}], "discount": 20}, self.owner)
        self.assertEqual((d["sale"]["total"], d["sale"]["discount"]), (180, 20))
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1}], "discount": 500}, self.owner)[0], 400)

    def test_debt_needs_customer_and_is_tracked(self):
        p = self.product(price=100, cost=60, stock=10)
        seller = self.staff("seller", "anvar")
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 2}], "paid": 50}, seller)[0], 400)
        cid = self.j("post", O + "/partners", {"kind": "customer", "name": "Рустам", "phone": "921112233"}, seller)[1]["id"]
        st, d = self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 2}], "paid": 50, "partner_id": cid}, seller)
        self.assertEqual((st, d["sale"]["debt"]), (201, 150))
        card = self.j("get", O + "/partners/%d" % cid, None, seller)[1]
        self.assertEqual(card["partner"]["balance"], 150)
        self.assertEqual(self.j("post", O + "/partners/%d/payment" % cid, {"amount": 100, "method": "card"}, seller)[0], 201)
        self.assertEqual(self.j("get", O + "/partners/%d" % cid, None, seller)[1]["partner"]["balance"], 50)
        self.assertEqual(self.j("post", O + "/partners/%d/payment" % cid, {"amount": 0}, seller)[0], 400)
        self.assertEqual(self.j("post", O + "/partners/%d/payment" % cid, {"amount": -5}, seller)[0], 400)
        debts = self.j("get", O + "/partners?kind=customer&debt=1", None, seller)[1]
        self.assertEqual([x["name"] for x in debts["partners"]], ["Рустам"])
        r = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual(r["debts"]["customers_owe"], 50)
        self.assertEqual(r["cash"]["cash"], 50)
        self.assertEqual(r["cash"]["card"], 100)

    def test_overpay_rejected(self):
        p = self.product()
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1}], "paid": 999}, self.owner)[0], 400)

    def test_void_restores_stock_and_money(self):
        p = self.product(price=100, cost=60, stock=10)
        seller = self.staff("seller", "anvar")
        sid = self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 4}]}, seller)[1]["sale"]["id"]
        self.assertEqual(self.j("post", O + "/sales/%d/void" % sid, None, seller)[0], 403)
        self.assertEqual(self.j("post", O + "/sales/%d/void" % sid, None, self.owner)[0], 200)
        self.assertEqual(self.stock_of(p["id"]), 10)
        self.assertEqual(self.j("post", O + "/sales/%d/void" % sid, None, self.owner)[0], 409)
        r = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual((r["pos"]["revenue"], r["cash"]["cash"]), (0, 0))

    def test_void_debt_sale_clears_customer_debt(self):
        p = self.product(price=100, cost=60, stock=10)
        cid = self.j("post", O + "/partners", {"kind": "customer", "name": "К"}, self.owner)[1]["id"]
        sid = self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 2}], "paid": 80, "partner_id": cid}, self.owner)[1]["sale"]["id"]
        self.j("post", O + "/sales/%d/void" % sid, None, self.owner)
        self.assertEqual(self.j("get", O + "/partners/%d" % cid, None, self.owner)[1]["partner"]["balance"], 0)

    def test_seller_sees_only_own_sales(self):
        p = self.product(stock=20)
        s1, s2 = self.staff("seller", "anvar"), self.staff("seller", "bahrom")
        a = self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1}]}, s1)[1]["sale"]["id"]
        self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1}]}, s2)
        self.assertEqual(self.j("get", O + "/sales", None, s1)[1]["total"], 1)
        self.assertEqual(self.j("get", O + "/sales", None, self.owner)[1]["total"], 2)
        self.assertEqual(self.j("get", O + "/sales/%d" % a, None, s2)[0], 403)


class TestStock(Erp):
    def test_receipt_updates_stock_and_weighted_cost(self):
        p = self.product(price=100, cost=60, stock=10)
        keeper = self.staff("storekeeper", "kamol")
        sup = self.j("post", O + "/partners", {"kind": "supplier", "name": "Поставщик 1"}, keeper)[1]["id"]
        st, d = self.j("post", O + "/receipts", {"partner_id": sup, "paid": 200, "items": [{"product_id": p["id"], "qty": 10, "cost": 80}]}, keeper)
        self.assertEqual((st, d["total"]), (201, 800))
        self.assertEqual(self.stock_of(p["id"]), 20)
        cost = self.db.connect().execute("SELECT cost FROM products WHERE id=?", (p["id"],)).fetchone()[0]
        self.assertEqual(cost, 70)  # (10*60 + 10*80) / 20
        self.assertEqual(self.j("get", O + "/partners/%d" % sup, None, keeper)[1]["partner"]["balance"], 600)
        self.assertEqual(self.j("post", O + "/partners/%d/payment" % sup, {"amount": 600}, keeper)[0], 201)
        self.assertEqual(self.j("get", O + "/partners/%d" % sup, None, keeper)[1]["partner"]["balance"], 0)
        r = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual(r["purchases"], 800)
        self.assertEqual(r["cash"]["cash"], -800)

    def test_receipt_partial_payment_needs_supplier(self):
        p = self.product()
        self.assertEqual(self.j("post", O + "/receipts", {"items": [{"product_id": p["id"], "qty": 1, "cost": 10}], "paid": 0}, self.owner)[0], 400)

    def test_inventory_and_writeoff_leave_audit_trail(self):
        p = self.product(stock=10)
        keeper = self.staff("storekeeper", "kamol")
        self.assertEqual(self.j("post", O + "/stock/inventory", {"items": [{"product_id": p["id"], "actual": 7}]}, keeper)[1]["changed"], 1)
        self.assertEqual(self.stock_of(p["id"]), 7)
        self.assertEqual(self.j("post", O + "/stock/writeoff", {"product_id": p["id"], "qty": 2, "note": "брак"}, keeper)[0], 200)
        self.assertEqual(self.j("post", O + "/stock/writeoff", {"product_id": p["id"], "qty": 50}, keeper)[0], 409)
        self.assertEqual(self.stock_of(p["id"]), 5)
        moves = self.j("get", O + "/stock/moves?product_id=%d" % p["id"], None, keeper)[1]["moves"]
        self.assertEqual([m["reason"] for m in moves], ["Списание", "Инвентаризация", "Начальный остаток"])
        self.assertEqual([m["after"] for m in moves], [5, 7, 10])

    def test_duplicate_sku(self):
        self.product(sku="DUP")
        self.assertEqual(self.j("post", O + "/products", {"name": "Другой", "price": 1, "sku": "DUP"}, self.owner)[0], 409)

    def test_online_order_stock_is_shared(self):
        p = self.product(price=100, stock=5)
        st, d = self.j("post", "/api/orders", {"name": "Али", "phone": "921234567", "delivery": "pickup", "items": [{"id": p["id"], "qty": 2}]})
        self.assertEqual(st, 201, d)
        self.assertEqual(self.stock_of(p["id"]), 3)
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 4}]}, self.owner)[0], 409)


class TestReports(Erp):
    def test_expenses_and_net_profit(self):
        p = self.product(price=100, cost=60, stock=10)
        self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 5}]}, self.owner)
        self.assertEqual(self.j("post", O + "/expenses", {"amount": 50, "category": "Аренда"}, self.owner)[0], 201)
        self.assertEqual(self.j("post", O + "/expenses", {"amount": 5, "category": ""}, self.owner)[0], 400)
        r = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual((r["pos"]["profit"], r["expenses"], r["net_profit"]), (200, 50, 150))
        self.assertEqual(r["top"][0]["qty"], 5)
        self.assertEqual(r["stock"]["cost_value"] > 0, True)

    def test_csv_export(self):
        p = self.product(stock=3)
        self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1}]}, self.owner)
        c = self.owner.get(O + "/reports/sales.csv")
        self.assertEqual(c.status_code, 200)
        self.assertIn("Чек;Дата", c.data.decode("utf-8-sig"))
        seller = self.staff("seller", "anvar")
        self.assertEqual(seller.get(O + "/reports/sales.csv").status_code, 403)

    def test_bad_period(self):
        self.assertEqual(self.j("get", O + "/reports/summary?from=2020-01-01&to=2026-01-01", None, self.owner)[0], 400)

    def test_old_db_gets_new_tables(self):
        con = self.db.connect()
        self.assertIn("cost", [r[1] for r in con.execute("PRAGMA table_info(products)")])
        self.assertTrue(con.execute("SELECT name FROM sqlite_master WHERE name='stock_moves'").fetchone())


if __name__ == "__main__":
    unittest.main()


class TestBranches(Erp):
    def setUp(self):
        super().setUp()
        self.a = 1  # «Основной магазин» создаётся сам
        st, d = self.j("post", O + "/branches", {"name": "Склад Душанбе", "kind": "warehouse"}, self.owner)
        self.assertEqual(st, 201)
        self.b = d["id"]

    def staff_at(self, role, name, branch):
        self.assertEqual(self.j("post", O + "/staff", {"username": name, "password": "password123", "role": role, "name": name, "branch_id": branch}, self.owner)[0], 201)
        c = self.app.test_client()
        self.assertEqual(self.j("post", O + "/login", {"username": name, "password": "password123"}, c)[0], 200)
        return c

    def qty(self, branch, pid):
        r = self.db.connect().execute("SELECT qty FROM branch_stock WHERE branch_id=? AND product_id=?", (branch, pid)).fetchone()
        return r[0] if r else 0

    def invariant(self):
        bad = self.db.connect().execute(
            "SELECT p.id FROM products p WHERE p.stock != COALESCE((SELECT SUM(qty) FROM branch_stock WHERE product_id=p.id),0)").fetchall()
        self.assertEqual(bad, [], "общий остаток разошёлся с суммой по точкам")

    def switch(self, bid):
        self.assertEqual(self.j("post", O + "/branch", {"branch_id": bid}, self.owner)[0], 200)

    def test_points_have_separate_stock_sales_and_reports(self):
        p = self.product(price=100, cost=60, stock=10)  # на точке A (владелец работает на ней)
        self.switch(self.b)
        self.j("post", O + "/receipts", {"paid": 300, "items": [{"product_id": p["id"], "qty": 5, "cost": 60}]}, self.owner)
        self.assertEqual((self.qty(self.a, p["id"]), self.qty(self.b, p["id"])), (10, 5))
        sa, sb = self.staff_at("seller", "anvar", self.a), self.staff_at("seller", "bahrom", self.b)
        self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 3}]}, sa)
        self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 5}]}, sb)
        self.assertEqual((self.qty(self.a, p["id"]), self.qty(self.b, p["id"])), (7, 0))
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1}]}, sb)[0], 409)  # у B товара больше нет
        self.invariant()
        # продавец видит остаток только своей точки
        self.assertEqual(self.j("get", O + "/pos/search?q=Тест", None, sa)[1]["products"][0]["stock"], 7)
        self.assertEqual(self.j("get", O + "/pos/search?q=Тест", None, sb)[1]["products"][0]["stock"], 0)
        self.assertEqual(self.j("get", O + "/sales", None, sa)[1]["total"], 1)
        # отчёты по точкам
        self.switch(self.a)
        ra = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual((ra["pos"]["revenue"], ra["branch"], ra["stock"]["cost_value"]), (300, self.a, 7 * 60))
        self.switch(self.b)
        rb = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual((rb["pos"]["revenue"], rb["stock"]["cost_value"]), (500, 0))
        self.switch(0)
        rall = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual(rall["pos"]["revenue"], 800)
        self.assertEqual({x["name"]: x["revenue"] for x in rall["by_branch"]}, {"Основной магазин": 300, "Склад Душанбе": 500})

    def test_owner_must_pick_branch_for_operations(self):
        p = self.product(stock=5)
        self.switch(0)
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1}]}, self.owner)[0], 400)
        self.assertEqual(self.j("get", O + "/sales", None, self.owner)[0], 200)  # смотреть по всем можно

    def test_transfer_moves_stock_between_points(self):
        p = self.product(stock=10)
        keeper = self.staff_at("storekeeper", "kamol", self.a)
        st, d = self.j("post", O + "/transfers", {"to_branch": self.b, "items": [{"product_id": p["id"], "qty": 4}], "note": "на склад"}, keeper)
        self.assertEqual(st, 201, d)
        tid = d["id"]
        self.assertEqual((self.qty(self.a, p["id"]), self.qty(self.b, p["id"])), (6, 0))  # товар в пути
        self.invariant()
        wrong = self.staff_at("storekeeper", "wrongone", self.a)
        self.assertEqual(self.j("post", O + "/transfers/%d/receive" % tid, {}, wrong)[0], 403)  # получает только точка-получатель
        recv = self.staff_at("storekeeper", "receiver", self.b)
        self.assertEqual(self.j("post", O + "/transfers/%d/receive" % tid, {}, recv)[0], 200)
        self.assertEqual(self.j("post", O + "/transfers/%d/receive" % tid, {}, recv)[0], 409)  # повторно нельзя
        self.assertEqual((self.qty(self.a, p["id"]), self.qty(self.b, p["id"])), (6, 4))
        self.assertEqual(self.stock_of(p["id"]), 10)  # общий остаток для сайта не изменился
        self.invariant()
        t2 = self.j("post", O + "/transfers", {"to_branch": self.b, "items": [{"product_id": p["id"], "qty": 2}]}, keeper)[1]["id"]
        self.assertEqual(self.j("post", O + "/transfers/%d/cancel" % t2, {}, keeper)[0], 200)  # отмена возвращает товар
        self.assertEqual(self.qty(self.a, p["id"]), 6)
        self.assertEqual(self.j("post", O + "/transfers", {"to_branch": self.b, "items": [{"product_id": p["id"], "qty": 7}]}, keeper)[0], 409)
        self.assertEqual(self.qty(self.a, p["id"]), 6)
        self.assertEqual(self.j("post", O + "/transfers", {"to_branch": self.a, "items": [{"product_id": p["id"], "qty": 1}]}, keeper)[0], 400)
        self.assertEqual(self.j("post", O + "/transfers", {"to_branch": self.b, "items": [{"product_id": p["id"], "qty": 1}, {"product_id": p["id"], "qty": 1}]}, keeper)[0], 400)
        seller = self.staff_at("seller", "anvar", self.a)
        self.assertEqual(self.j("post", O + "/transfers", {"to_branch": self.b, "items": [{"product_id": p["id"], "qty": 1}]}, seller)[0], 403)
        moves = self.j("get", O + "/stock/moves?product_id=%d" % p["id"], None, keeper)[1]["moves"]
        self.assertIn("Отправлено на другую точку", [m["reason"] for m in moves])
        self.assertEqual(self.j("get", O + "/transfers", None, keeper)[1]["transfers"][0]["to_name"], "Склад Душанбе")

    def test_storekeeper_does_not_see_other_points_moves(self):
        p = self.product(stock=10)
        kb = self.staff_at("storekeeper", "bkeeper", self.b)
        self.assertEqual(self.j("get", O + "/stock/moves?product_id=%d" % p["id"], None, kb)[1]["moves"], [])
        self.assertEqual(self.j("get", O + "/products?q=Тест", None, kb)[1]["products"][0]["stock"], 0)

    def test_online_order_takes_from_all_points_and_cancel_restores_exactly(self):
        p = self.product(price=100, stock=3)
        self.switch(self.b)
        self.j("post", O + "/receipts", {"paid": 200, "items": [{"product_id": p["id"], "qty": 4, "cost": 50}]}, self.owner)
        self.invariant()
        st, d = self.j("post", "/api/orders", {"name": "Али", "phone": "921234567", "delivery": "pickup", "items": [{"id": p["id"], "qty": 6}]})
        self.assertEqual(st, 201, d)
        self.assertEqual(self.stock_of(p["id"]), 1)
        self.assertEqual(self.qty(self.a, p["id"]) + self.qty(self.b, p["id"]), 1)
        self.invariant()
        # продать больше, чем есть всего, нельзя
        self.assertEqual(self.j("post", "/api/orders", {"name": "Али", "phone": "921234567", "delivery": "pickup", "items": [{"id": p["id"], "qty": 2}]})[0], 409)
        adm = self.admin()
        self.assertEqual(self.j("put", "/admin/api/orders/%d/status" % d["order"]["id"], {"status": "cancelled"}, adm)[0], 200)
        self.assertEqual((self.qty(self.a, p["id"]), self.qty(self.b, p["id"])), (3, 4))  # вернулось туда, откуда взято
        self.assertEqual(self.stock_of(p["id"]), 7)
        self.invariant()

    def test_admin_panel_stock_edit_goes_to_main_point(self):
        p = self.product(stock=10)
        self.switch(self.b)
        self.j("post", O + "/receipts", {"paid": 250, "items": [{"product_id": p["id"], "qty": 5, "cost": 50}]}, self.owner)
        adm = self.admin()
        self.assertEqual(self.j("put", "/admin/api/products/%d" % p["id"], {"stock": 20}, adm)[0], 200)  # 15 → 20: +5 на главную
        self.assertEqual((self.qty(self.a, p["id"]), self.qty(self.b, p["id"])), (15, 5))
        self.invariant()
        st, d = self.j("put", "/admin/api/products/%d" % p["id"], {"stock": 2}, adm)  # 20 → 2: главная не может отдать 18
        self.assertEqual(st, 409)
        self.assertEqual((self.qty(self.a, p["id"]), self.stock_of(p["id"])), (15, 20))
        self.invariant()

    def test_csv_import_stock_applies_to_main_point_only_and_keeps_stock_without_column(self):
        p = self.product(name="Болт М8", sku="B8", stock=10)
        self.switch(self.b)
        self.j("post", O + "/receipts", {"paid": 25, "items": [{"product_id": p["id"], "qty": 5, "cost": 5}]}, self.owner)
        con = self.db.connect()
        r = self.sv.import_products_csv(con, "артикул;название;цена;остаток;закупка\nB8;Болт М8;9;4;3\nN1;Новый;20;7;12\n".encode("utf-8"))
        self.assertEqual((r["added"], r["updated"]), (1, 1))
        self.assertEqual((self.qty(self.a, p["id"]), self.qty(self.b, p["id"])), (4, 5))
        self.assertEqual(self.stock_of(p["id"]), 9)
        self.assertEqual(con.execute("SELECT cost FROM products WHERE sku='B8'").fetchone()[0], 3)
        self.sv.import_products_csv(con, "артикул;название;цена\nB8;Болт М8;11\n".encode("utf-8"))  # цену обновили, остаток не трогаем
        self.assertEqual((self.qty(self.a, p["id"]), self.qty(self.b, p["id"])), (4, 5))
        self.invariant()

    def test_branch_management_rules(self):
        p = self.product(stock=3)
        self.assertEqual(self.j("put", O + "/branches/%d" % self.a, {"active": False}, self.owner)[0], 409)  # на точке есть товар
        c = self.j("post", O + "/branches", {"name": "Пустая точка"}, self.owner)[1]["id"]
        self.assertEqual(self.j("put", O + "/branches/%d" % c, {"active": False}, self.owner)[0], 200)
        self.assertEqual(self.j("post", O + "/transfers", {"to_branch": c, "items": [{"product_id": p["id"], "qty": 1}]}, self.owner)[0], 400)  # на отключённую точку нельзя

    def test_seller_without_valid_point_cannot_work(self):
        seller = self.staff_at("seller", "anvar", self.b)
        self.j("put", O + "/branches/%d" % self.b, {"active": False}, self.owner)
        p = self.product(stock=2)
        self.assertEqual(self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1}]}, seller)[0], 403)

    def test_expenses_and_cash_per_point(self):
        self.j("post", O + "/expenses", {"amount": 100, "category": "Аренда"}, self.owner)
        self.switch(self.b)
        self.j("post", O + "/expenses", {"amount": 30, "category": "Транспорт"}, self.owner)
        self.assertEqual(self.j("get", O + "/expenses", None, self.owner)[1]["sum"], 30)
        self.switch(0)
        self.assertEqual(self.j("get", O + "/expenses", None, self.owner)[1]["sum"], 130)

    def test_migration_moves_existing_stock_to_main_point(self):
        con = self.db.connect()
        con.execute("DROP TRIGGER trg_stock_insert"); con.execute("DROP TRIGGER trg_stock_sync")
        con.execute("DELETE FROM branch_stock")
        con.execute("DELETE FROM branches")
        con.execute("INSERT INTO products(name,price,stock,created_at,updated_at) VALUES('Старый товар',10,8,1,1)")
        self.db.init_db()
        con = self.db.connect()
        self.assertEqual(con.execute("SELECT name FROM branches").fetchall()[0][0], "Основной магазин")
        pid = con.execute("SELECT id FROM products WHERE name='Старый товар'").fetchone()[0]
        self.assertEqual(con.execute("SELECT qty FROM branch_stock WHERE product_id=?", (pid,)).fetchone()[0], 8)
        self.invariant()


class TestSpec(Erp):
    """Возвраты, справочники, валюты, журнал, права, копии, Excel."""

    def sale(self, client, p, qty=3, **kw):
        st, d = self.j("post", O + "/sales", dict({"items": [{"product_id": p["id"], "qty": qty}]}, **kw), client)
        self.assertEqual(st, 201, d)
        return d["sale"]

    def test_return_cash_and_credit_and_limits(self):
        p = self.product(price=100, cost=60, stock=10)
        s = self.sale(self.owner, p, 4)
        sid = s["id"]
        st, d = self.j("post", O + "/sales/%d/return" % sid, {"items": [{"product_id": p["id"], "qty": 5}]}, self.owner)
        self.assertEqual(st, 409)  # больше, чем продано
        st, d = self.j("post", O + "/sales/%d/return" % sid, {"items": [{"product_id": p["id"], "qty": 1}]}, self.owner)
        self.assertEqual(st, 201, d)
        self.assertEqual(d["total"], 100)
        self.assertEqual(self.stock_of(p["id"]), 7)
        r = self.j("get", O + "/reports/summary", None, self.owner)[1]
        self.assertEqual((r["kpi"]["returns"], r["kpi"]["revenue"], r["kpi"]["profit"]), (100, 300, 120))
        self.assertEqual(r["cash"]["cash"], 300)  # 400 принято − 100 возвращено
        self.assertEqual(self.j("post", O + "/sales/%d/return" % sid, {"items": [{"product_id": p["id"], "qty": 4}]}, self.owner)[0], 409)  # уже вернули 1
        self.assertEqual(self.j("post", O + "/sales/%d/void" % sid, {}, self.owner)[0], 409)  # после возврата отмена закрыта
        one = self.j("get", O + "/sales/%d" % sid, None, self.owner)[1]
        self.assertEqual(one["sale"]["items"][0]["returned"], 1) if "sale" in one else self.assertEqual(one["items"][0]["returned"], 1)
        self.assertEqual(self.j("post", O + "/sales/%d/return" % sid, {"items": [{"product_id": p["id"], "qty": 1}], "refund": "credit"}, self.owner)[0], 400)  # нет клиента

    def test_categories_brands_delete_rules(self):
        c = self.j("post", O + "/categories", {"name": "Кабели"}, self.owner)[1]["id"]
        self.assertEqual(self.j("post", O + "/categories", {"name": "кабели"}, self.owner)[0], 409)
        p = self.product()
        self.j("put", O + "/products/%d" % p["id"], {"category_id": c}, self.owner)
        self.assertEqual(self.j("delete", O + "/categories/%d" % c, None, self.owner)[0], 409)
        self.assertEqual(self.j("delete", O + "/categories/%d?force=1" % c, None, self.owner)[0], 200)
        b = self.j("post", O + "/brands", {"name": "Philips"}, self.owner)[1]["id"]
        self.assertEqual(self.j("post", O + "/brands", {"name": "philips"}, self.owner)[0], 409)
        self.assertEqual(self.j("put", O + "/brands/%d" % b, {"name": "Osram"}, self.owner)[0], 200)
        self.assertEqual(self.j("delete", O + "/brands/%d" % b, None, self.owner)[0], 200)

    def test_product_delete_needs_perm_and_confirm(self):
        p = self.product(stock=5)
        seller = self.staff("seller", "anvar")
        self.assertEqual(self.j("delete", O + "/products/%d" % p["id"], None, seller)[0], 403)
        self.assertEqual(self.j("delete", O + "/products/%d" % p["id"], None, self.owner)[0], 409)
        self.assertEqual(self.j("delete", O + "/products/%d?force=1" % p["id"], None, self.owner)[0], 200)

    def test_currency_rates_and_audit(self):
        cur = self.j("get", O + "/currencies", None, self.owner)[1]["currencies"]
        self.assertEqual([c["code"] for c in cur][:2], ["TJS", "CNY"])
        self.assertIsNone([c for c in cur if c["code"] == "USD"][0]["rate"])  # курс не придуман
        self.assertEqual(self.j("post", O + "/currencies/rate", {"code": "USD", "rate": 0}, self.owner)[0], 400)
        self.assertEqual(self.j("post", O + "/currencies/rate", {"code": "USD", "rate": 10.9}, self.owner)[0], 201)
        self.assertEqual(self.j("post", O + "/currencies/rate", {"code": "USD", "rate": 11}, self.owner)[0], 201)
        usd = [c for c in self.j("get", O + "/currencies", None, self.owner)[1]["currencies"] if c["code"] == "USD"][0]
        self.assertEqual((usd["rate"], len(usd["history"])), (11, 2))
        seller = self.staff("seller", "anvar")
        self.assertEqual(self.j("post", O + "/currencies/rate", {"code": "USD", "rate": 12}, seller)[0], 403)
        self.assertEqual(self.j("get", O + "/audit", None, seller)[0], 403)
        au = self.j("get", O + "/audit", None, self.owner)
        self.assertEqual(au[0], 200)
        self.assertTrue(any("курс" in x["action"].lower() for x in au[1]["items"]))

    def test_permissions_per_employee(self):
        p = self.product(price=100, cost=60, stock=10)
        self.assertEqual(self.j("post", O + "/staff", {"username": "ivan", "password": "password123", "role": "seller", "name": "Иван", "perms": ["sell", "reports"]}, self.owner)[0], 201)
        c = self.app.test_client()
        self.j("post", O + "/login", {"username": "ivan", "password": "password123"}, c)
        self.assertEqual(self.j("get", O + "/reports/summary", None, c)[0], 200)  # выдали право на отчёты
        self.assertEqual(self.j("post", O + "/products", {"name": "Y", "price": 1}, c)[0], 403)
        self.sale(c, p, 1)

    def test_stock_report_and_exports(self):
        p = self.product(price=100, cost=60, stock=10)
        self.sale(self.owner, p, 3)
        rep = self.j("get", O + "/stock/report", None, self.owner)[1]["items"][0]
        self.assertEqual((rep["initial"], rep["sold"], rep["remaining"]), (10, 3, 7))
        for kind in ("sales", "stock", "debts", "finance", "purchases", "returns", "movements"):
            r = self.owner.get(O + "/reports/export.xlsx?kind=" + kind)
            self.assertEqual(r.status_code, 200, kind)
            self.assertEqual(r.data[:2], b"PK")
        self.assertEqual(self.owner.get(O + "/reports/export.xlsx?kind=zzz").status_code, 400)

    def test_backup_restore_roundtrip(self):
        import io
        import os
        import tempfile
        os.environ["BACKUP_DIR"] = tempfile.mkdtemp()
        p = self.product(name="До копии", stock=4)
        d = self.owner.get(O + "/backup/download")
        self.assertEqual(d.status_code, 200)
        data = d.data
        self.product(name="После копии", stock=1)
        hdr = {"X-Requested-With": "fetch"}
        bad = self.owner.post(O + "/restore", data={"file": (io.BytesIO(b"not a db"), "x.db"), "confirm": "ВОССТАНОВИТЬ"}, headers=hdr)
        self.assertEqual(bad.status_code, 400)
        nocf = self.owner.post(O + "/restore", data={"file": (io.BytesIO(data), "x.db")}, headers=hdr)
        self.assertEqual(nocf.status_code, 400)
        ok = self.owner.post(O + "/restore", data={"file": (io.BytesIO(data), "x.db"), "confirm": "ВОССТАНОВИТЬ"}, headers=hdr)
        self.assertEqual(ok.status_code, 200, ok.data)
        names = [r[0] for r in self.db.connect().execute("SELECT name FROM products")]
        self.assertIn("До копии", names)
        self.assertNotIn("После копии", names)
        os.environ.pop("BACKUP_DIR", None)

    def test_login_with_branch_selection(self):
        b = self.j("post", O + "/branches", {"name": "Магазин 2"}, self.owner)[1]["id"]
        self.assertEqual(self.j("post", O + "/staff", {"username": "rustam", "password": "password123", "role": "seller", "name": "Р", "branch_id": b}, self.owner)[0], 201)
        c = self.app.test_client()
        self.assertEqual(self.j("post", O + "/login", {"username": "rustam", "password": "password123", "branch_id": 1}, c)[0], 401)
        self.assertEqual(self.j("post", O + "/login", {"username": "rustam", "password": "password123", "branch_id": b}, c)[0], 200)
        self.assertGreaterEqual(len(self.j("get", O + "/public/branches", None, self.app.test_client())[1]["branches"]), 2)


class TestPricing(Erp):
    def test_auto_price_rules_receipt_and_loss_guard(self):
        self.assertEqual(self.j("put", O + "/pricing", {"markup": 30, "min_margin": 10, "round": 0.5}, self.owner)[0], 200)
        self.assertEqual(self.j("put", O + "/pricing", {"markup": 5, "min_margin": 10, "round": 1}, self.owner)[0], 400)
        p = self.product(price=0.01, cost=0, stock=0)
        r = self.j("post", O + "/receipts", {"items": [{"product_id": p["id"], "qty": 5, "cost": 100}], "paid": 500}, self.owner)
        self.assertEqual(r[0], 201, r)
        self.assertEqual(len(r[1]["repriced"]), 1)
        row = self.db.connect().execute("SELECT price,price_min,cost FROM products WHERE id=?", (p["id"],)).fetchone()
        self.assertEqual((row["cost"], row["price"]), (100, 130))  # 100 + 30%
        # подорожание закупки: цена догоняет
        self.j("post", O + "/receipts", {"items": [{"product_id": p["id"], "qty": 5, "cost": 200}], "paid": 1000}, self.owner)
        row = self.db.connect().execute("SELECT price,cost FROM products WHERE id=?", (p["id"],)).fetchone()
        self.assertGreaterEqual(row["price"], row["cost"] * 1.1)
        # продавец не может продать ниже закупки
        seller = self.staff("seller", "anvar")
        st, d = self.j("post", O + "/sales", {"items": [{"product_id": p["id"], "qty": 1, "price": 50}]}, seller)
        self.assertEqual(st, 403)
        self.assertEqual(self.j("get", O + "/products/minus", None, self.owner)[0], 200)
        self.assertEqual(self.j("post", O + "/pricing/apply", {"only": "minus"}, self.owner)[0], 200)

    def test_staff_activity(self):
        self.staff("seller", "anvar")
        d = self.j("get", O + "/staff/activity", None, self.owner)
        self.assertEqual(d[0], 200)
        self.assertTrue(any(s["name"] for s in d[1]["staff"]))


class TestErpHost(Erp):
    def test_separate_erp_address(self):
        import os
        os.environ["ERP_HOST"] = "erp.example.tj"
        try:
            shop = self.app.test_client().get("/", headers={"Host": "shop.example.tj"})
            erp = self.app.test_client().get("/", headers={"Host": "erp.example.tj"})
            self.assertIn("MIRON ERP", erp.get_data(as_text=True))
            self.assertNotIn("MIRON ERP", shop.get_data(as_text=True))
        finally:
            os.environ.pop("ERP_HOST", None)


class TestReceiptPrice(Erp):
    def test_price_chosen_in_receipt(self):
        p = self.product(price=100, cost=60, stock=5)
        r = self.j("post", O + "/receipts", {"items": [{"product_id": p["id"], "qty": 5, "cost": 80, "price": 130, "price_min": 110}], "paid": 400}, self.owner)
        self.assertEqual(r[0], 201, r)
        row = self.db.connect().execute("SELECT price,price_min FROM products WHERE id=?", (p["id"],)).fetchone()
        self.assertEqual((row["price"], row["price_min"]), (130, 110))
        bad = self.j("post", O + "/receipts", {"items": [{"product_id": p["id"], "qty": 1, "cost": 80, "price": 70}], "paid": 80}, self.owner)
        self.assertEqual(bad[0], 400)  # цена продажи ниже закупки
        bad = self.j("post", O + "/receipts", {"items": [{"product_id": p["id"], "qty": 1, "cost": 80, "price": 100, "price_min": 120}], "paid": 80}, self.owner)
        self.assertEqual(bad[0], 400)  # минимум выше цены
