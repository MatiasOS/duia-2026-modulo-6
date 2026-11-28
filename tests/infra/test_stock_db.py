"""Tests of src/infra/stock_db.py against the shared seed.

The expected values come from ``eval.seed`` (an independent loader of ``data/``),
so the base is compared with the seed and not with itself.
"""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from eval.seed import load
from src.infra import seed_data
from src.infra.config import ROOT
from src.infra.stock_db import StockDB, UnknownProductError, build_stock_db

DATA = ROOT / "data"


class StockDBTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls._tmp.name) / "outfit.db"
        cls.products = seed_data.load_products(DATA)
        build_stock_db(cls.db_path, cls.products)
        cls.seed = load()
        cls.stock_db = StockDB(cls.db_path)

    @classmethod
    def tearDownClass(cls):
        cls.stock_db.close()
        cls._tmp.cleanup()

    def test_row_counts_match_the_seed(self):
        expected = {
            "products": len(self.seed.products),
            "stock_rows": sum(len(p["stock"]) for p in self.seed.products.values()),
        }
        self.assertEqual(self.stock_db.describe(), expected)

    def test_every_sku_and_size_matches_the_seed(self):
        for sku, product in self.seed.products.items():
            for size in product["stock"]:
                with self.subTest(sku=sku, size=size):
                    self.assertEqual(
                        self.stock_db.check_stock(sku, size),
                        {"stock": self.seed.stock(sku, size), "price": product["price"]},
                    )

    def test_a_numeric_size_can_be_an_int_or_a_str(self):
        self.assertEqual(self.stock_db.check_stock("SAC-0388", 50), self.stock_db.check_stock("SAC-0388", "50"))
        self.assertEqual(self.stock_db.check_stock("SAC-0388", 50)["stock"], 3)

    def test_sold_out_size_reports_zero_stock(self):
        self.assertEqual(self.stock_db.check_stock("SAC-0417", 50), {"stock": 0, "price": 219900})

    def test_known_product_in_a_size_it_lacks_reports_zero_stock_and_its_price(self):
        self.assertEqual(self.stock_db.check_stock("SAC-0451", 56), {"stock": 0, "price": 189000})

    def test_unknown_sku_raises(self):
        with self.assertRaises(UnknownProductError):
            self.stock_db.check_stock("SAC-9999", 50)

    def test_the_connection_is_read_only(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.stock_db._connection.execute("UPDATE stock SET units = 99")

    def test_results_are_plain_ints(self):
        result = self.stock_db.check_stock("CAM-1102", "M")
        self.assertEqual(set(result), {"stock", "price"})
        self.assertTrue(all(type(value) is int for value in result.values()))


class BuildTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "nested" / "outfit.db"
        self.products = seed_data.load_products(DATA)

    def tearDown(self):
        self._tmp.cleanup()

    def test_building_twice_gives_the_same_base(self):
        build_stock_db(self.db_path, self.products)
        build_stock_db(self.db_path, self.products)
        with StockDB(self.db_path) as stock_db:
            self.assertEqual(stock_db.describe()["products"], len(self.products))

    def test_a_product_keeps_the_occasions_it_declares(self):
        jacket = {"id": "SAC-0999", "type": "jacket", "name": "Saco lino negro", "color": "#111111",
                  "color_name": "negro", "price": 199000, "stock": {"50": 2}, "season": "summer",
                  "occasions": ["night_wedding", "formal"]}
        build_stock_db(self.db_path, [jacket])
        with StockDB(self.db_path) as stock_db:
            self.assertEqual(stock_db.product("SAC-0999")["occasions"], ["night_wedding", "formal"])

    def test_opening_a_base_with_a_column_the_schema_dropped_says_how_to_rebuild_it(self):
        build_stock_db(self.db_path, self.products)
        connection = sqlite3.connect(self.db_path)
        connection.execute("ALTER TABLE products ADD COLUMN dropped_flag INTEGER NOT NULL DEFAULT 0")
        connection.commit()
        connection.close()
        with self.assertRaisesRegex(RuntimeError, "src.infra.build"):
            StockDB(self.db_path)

    def test_a_failed_build_keeps_the_previous_base(self):
        """A failed build keeps the previous base.

        The second build gets a product with missing fields.
        """
        build_stock_db(self.db_path, self.products)
        broken = [{"id": "SAC-0001"}]
        with self.assertRaises(KeyError):
            build_stock_db(self.db_path, broken)
        self.assertEqual([p.name for p in self.db_path.parent.iterdir()], ["outfit.db"])
        with StockDB(self.db_path) as stock_db:
            self.assertEqual(stock_db.check_stock("SAC-0388", 50)["stock"], 3)

    def test_opening_a_missing_base_says_how_to_build_it(self):
        with self.assertRaisesRegex(FileNotFoundError, "src.infra.build"):
            StockDB(self.db_path)


if __name__ == "__main__":
    unittest.main()
