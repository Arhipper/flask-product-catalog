import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import db
from app import app
from catalog import get_filters, get_products
from import_catalog import import_catalog


def product(sku, **changes):
    return {
        "external_id": sku, "name": sku, "category": "Посуда",
        "price": 100, "stock": 5, "active": True,
        "attributes": {"material": "Стекло"},
        **changes,
    }


class AppTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "test.db"
        self.conn = self.enterContext(closing(db.get_connection(self.path)))
        db.init_db(self.conn)
        self.enterContext(patch("app.get_connection", lambda: db.get_connection(self.path)))
        self.enterContext(patch.dict(app.config, TESTING=True))
        self.client = app.test_client()
        self.customer = {"name": "Анна", "email": "anna@example.org"}

    def load(self, *products):
        path = self.path.with_suffix(".json")
        path.write_text(json.dumps(products), encoding="utf-8")
        return import_catalog(path, self.path)

    def rows(self, sql):
        return [tuple(row) for row in self.conn.execute(sql)]

    def product_id(self, sku):
        return self.conn.execute(
            "SELECT id FROM products WHERE external_id = ?", (sku,)
        ).fetchone()["id"]

    def add(self, sku):
        data = {"product_id": self.product_id(sku)}
        response = self.client.post("/api/cart/add", json=data)
        self.assertEqual(response.status_code, 200)
        return response.json

    def cart(self):
        response = self.client.get("/api/cart")
        self.assertEqual(response.status_code, 200)
        return response.json

    def assert_no_orders(self):
        self.assertEqual(self.rows("SELECT id FROM orders"), [])
        self.assertEqual(self.rows("SELECT id FROM order_items"), [])

    def test_import_updates_existing_product(self):
        self.load(product("A"))
        original_id = self.product_id("A")
        self.load(product("A", name="Ваза", price=999.90, stock=7))
        self.assertEqual(self.rows("SELECT id, name, price, stock FROM products"),
                         [(original_id, "Ваза", 99990, 7)])

    def test_import_deactivates_missing_and_inactive_products(self):
        self.load(product("A"), product("B"), product("C"))
        self.load(product("A"), product("C", active=False))
        self.assertEqual(self.rows("SELECT external_id, active FROM products ORDER BY external_id"),
                         [("A", 1), ("B", 0), ("C", 0)])

    def test_import_skips_invalid_record(self):
        with self.assertLogs(level="WARNING") as logs:
            stats = self.load(product("A"), product("B", stock=-1), product("C"))
        self.assertEqual(stats["skipped"], 1)
        self.assertIn("отрицательный остаток", "\n".join(logs.output))
        self.assertEqual(self.rows("SELECT external_id FROM products ORDER BY external_id"),
                         [("A",), ("C",)])

    def test_import_rejects_null_characters(self):
        for key in ("external_id", "name", "category"):
            with self.subTest(key=key), self.assertLogs(level="WARNING") as logs:
                stats = self.load(product("A"), product("B", **{key: "x\x00y"}))
                self.assertEqual(stats["skipped"], 1)
                self.assertIn("нулевой символ", logs.output[0])

    def test_import_skips_extreme_prices(self):
        path = self.path.with_suffix(".json")
        for number in ("1e999999999999999999999", "9" * 4301):
            records = [product("A"), product("B", price="PRICE"), product("C")]
            path.write_text(json.dumps(records).replace('"PRICE"', number), encoding="utf-8")
            with self.assertLogs(level="WARNING"):
                stats = import_catalog(path, self.path)
            self.assertEqual(stats["skipped"], 1)
            self.assertEqual(self.rows("SELECT external_id FROM products ORDER BY external_id"),
                             [("A",), ("C",)])

    def test_invalid_snapshot_preserves_catalog(self):
        self.load(product("A"), product("B"))
        query = "SELECT * FROM products ORDER BY id"
        before = self.rows(query)
        with self.assertLogs(level="WARNING"), self.assertRaises(ValueError):
            self.load(product("A", stock=-1), product("C", price=-1))
        self.assertEqual(self.rows(query), before)

    def test_material_filter_handles_spaces(self):
        for space in (" ", "\u202f", "\u2003", "\u00a0"):
            with self.subTest(space=space):
                self.load(product("A", attributes={"material": space + "Сталь" + space}))
                _, materials = get_filters(self.conn)
                self.assertEqual(materials, ["Сталь"])
                response = self.client.get("/", query_string={"material": materials[0]})
                self.assertIn("<h2>A</h2>", response.text)

    def test_catalog_filters_active_products(self):
        self.load(
            product("low", stock=0), product("high", price=200),
            product("cheap", price=99), product("expensive", price=201),
            product("inactive", active=False), product("other", category="Хранение"),
            product("wood", attributes={"material": "Дерево"}),
        )
        result = get_products(self.conn, category="Посуда", material="Стекло",
                              min_price=10000, max_price=20000)
        self.assertCountEqual([p["name"] for p in result["products"]], ["low", "high"])

    def test_catalog_sorting_and_pagination(self):
        prices = [60, 10, 60, 40, 30, 50, 20, 70]
        self.load(*(product(str(i), price=price) for i, price in enumerate(prices)))
        for sort, expected in [
            ("price_asc", [10, 20, 30, 40, 50, 60, 60, 70]),
            ("price_desc", [70, 60, 60, 50, 40, 30, 20, 10]),
        ]:
            with self.subTest(sort=sort):
                first = get_products(self.conn, sort=sort)["products"]
                second = get_products(self.conn, sort=sort, page="2")["products"]
                self.assertEqual((len(first), len(second)), (6, 2))
                items = first + second
                self.assertEqual([p["price"] for p in items], [v * 100 for v in expected])
                self.assertCountEqual([p["name"] for p in items], list("01234567"))

    def test_cart_add_update_and_remove(self):
        self.load(product("A"))
        self.assertEqual(self.add("A")["cart_count"], 1)
        self.assertEqual(self.add("A")["cart_count"], 2)
        cart = self.cart()
        self.assertEqual([i["quantity"] for i in cart["items"]], [2])
        self.assertEqual(cart["total_price"], 20000)
        for quantity in (3, 0):
            data = {"product_id": self.product_id("A"), "quantity": quantity}
            response = self.client.post("/api/cart/update", json=data)
            self.assertEqual(response.status_code, 200)
            cart = self.cart()
            self.assertEqual(cart["cart_count"], quantity)
            self.assertEqual(cart["total_price"], quantity * 10000)
            quantities = [i["quantity"] for i in cart["items"]]
            self.assertEqual(quantities, [quantity] if quantity else [])

    def test_cart_rejects_unavailable_products(self):
        self.load(product("A", stock=1), product("B", stock=0), product("C", active=False))
        before = self.add("A")
        missing = self.rows("SELECT MAX(id) + 1 FROM products")[0][0]
        for sku, status in [("B", 409), ("C", 409), ("A", 409), (None, 404)]:
            with self.subTest(sku=sku):
                data = {"product_id": self.product_id(sku) if sku else missing}
                response = self.client.post("/api/cart/add", json=data)
                self.assertEqual(response.status_code, status)
                self.assertEqual(self.cart(), before)
        data = {"product_id": self.product_id("A"), "quantity": 2}
        response = self.client.post("/api/cart/update", json=data)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.cart(), before)

    def test_checkout_validates_customer_and_cart(self):
        self.load(product("A"))
        response = self.client.post("/api/orders", json=self.customer)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["code"], "empty_cart")
        self.assert_no_orders()
        before = self.add("A")
        for data in [
            {"name": " ", "phone": "1234567"}, {"name": "Анна"},
            {"name": "Анна", "phone": "abc"}, {"name": "Анна", "email": "abc"},
            {"name": "Анна", "email": "a@---.---"}, {"name": "Анна", "email": "a@b.c/d"},
        ]:
            with self.subTest(data=data):
                response = self.client.post("/api/orders", json=data)
                self.assertEqual(response.status_code, 400)
                self.assertNotEqual(response.json.get("code"), "empty_cart")
                self.assert_no_orders()
                self.assertEqual(self.rows("SELECT stock FROM products"), [(5,)])
                self.assertEqual(self.cart(), before)

    def test_checkout_creates_order_and_reduces_stock(self):
        self.load(product("A", name="Чайник", price=1850),
                  product("B", name="Кружка", price=450, stock=12))
        self.add("A")
        self.add("A")
        self.add("B")
        response = self.client.post("/api/orders", json={**self.customer, "total_price": 1})
        self.assertEqual(response.status_code, 201)
        order_id = response.json["order_id"]
        self.assertEqual(response.json["total_price"], 415000)
        self.assertEqual(self.rows("SELECT id, customer_name, email, total_price FROM orders"),
                         [(order_id, "Анна", "anna@example.org", 415000)])
        self.assertCountEqual(
            self.rows("SELECT order_id, product_id, quantity, unit_price FROM order_items"),
            [(order_id, self.product_id("A"), 2, 185000),
             (order_id, self.product_id("B"), 1, 45000)],
        )
        self.assertEqual(self.rows("SELECT stock FROM products ORDER BY external_id"), [(3,), (11,)])
        self.assertEqual(self.cart()["items"], [])

    def test_order_preserves_original_price(self):
        self.load(product("A", name="Чашка"))
        self.add("A")
        self.assertEqual(self.client.post("/api/orders", json=self.customer).status_code, 201)
        query = """
            SELECT product_name, unit_price, total_price
            FROM order_items JOIN orders ON orders.id = order_items.order_id
        """
        original = self.rows(query)
        self.assertEqual(original, [("Чашка", 10000, 10000)])
        self.load(product("A", name="Кружка", price=250))
        self.assertEqual(self.rows("SELECT name, price FROM products"), [("Кружка", 25000)])
        self.assertEqual(self.rows(query), original)

    def test_checkout_rejects_insufficient_stock(self):
        self.load(product("A"), product("B"))
        self.add("A")
        self.add("B")
        self.add("B")
        self.conn.execute("UPDATE products SET stock = 1 WHERE external_id = 'B'")
        before = self.cart()
        response = self.client.post("/api/orders", json=self.customer)
        self.assertEqual(response.status_code, 409)
        self.assert_no_orders()
        self.assertEqual(self.rows("SELECT stock FROM products ORDER BY external_id"), [(5,), (1,)])
        self.assertEqual(self.cart(), before)

    def test_checkout_rolls_back_on_database_error(self):
        self.load(product("A"), product("B"))
        self.add("A")
        before = self.add("B")
        self.conn.execute("""
            CREATE TRIGGER fail_second BEFORE UPDATE OF stock ON products
            WHEN NEW.stock = 4
              AND (SELECT stock FROM products WHERE id <> OLD.id) = 4
              AND (SELECT COUNT(*) FROM orders) = 1
              AND (SELECT COUNT(*) FROM order_items) = 2
            BEGIN
                SELECT RAISE(ABORT, 'second stock update');
            END
        """)
        response = self.client.post("/api/orders", json=self.customer)
        self.assertEqual(response.status_code, 500)
        self.assert_no_orders()
        self.assertEqual(self.rows("SELECT stock FROM products ORDER BY external_id"), [(5,), (5,)])
        self.assertEqual(self.cart(), before)
