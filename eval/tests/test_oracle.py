import unittest

from eval import oracle
from eval.tests.doubles import seed

WEDDING_SIZE_50 = {
    "event": "night_wedding", "season": "summer", "sizes": {"jacket": 50},
    "budget": 280000, "color": None, "own_garments": [],
}


class ViolatedConstraints(unittest.TestCase):
    def violated(self, product_id, **changes):
        return oracle.violated_constraints(seed().products[product_id], {**WEDDING_SIZE_50, **changes})

    def test_a_viable_product_violates_nothing(self):
        self.assertEqual(self.violated("SAC-0388"), [])

    def test_sold_out_in_the_size(self):
        self.assertEqual(self.violated("SAC-0417"), ["size"])

    def test_each_constraint_is_detected(self):
        self.assertEqual(self.violated("SAC-0388", budget=100000), ["budget"])
        self.assertEqual(self.violated("SAC-0388", color="verde"), ["color"])
        self.assertEqual(self.violated("SAC-0390"), ["occasion"])
        self.assertEqual(self.violated("SAC-0602"), ["season"])

    def test_the_requested_color_does_not_apply_to_the_complement(self):
        ctx = {**WEDDING_SIZE_50, "sizes": {"jacket": 50, "shirt": "M"}, "color": "verde"}
        self.assertEqual(oracle.violated_constraints(seed().products["CAM-1150"], ctx), [])

    def test_an_event_the_catalog_does_not_model_cannot_be_vouched_for(self):
        self.assertEqual(self.violated("SAC-0388", event="other"), ["occasion"])

    def test_a_product_fits_the_event_its_occasions_list(self):
        jacket = {"id": "SAC-0999", "type": "jacket", "color_name": "negro", "price": 199000,
                  "stock": {"50": 2}, "season": "summer"}
        for occasions, violated in ((["night_wedding", "formal"], []), (["day_wedding"], ["occasion"]), ([], ["occasion"])):
            with self.subTest(occasions=occasions):
                product = {**jacket, "occasions": occasions}
                self.assertEqual(oracle.violated_constraints(product, WEDDING_SIZE_50), violated)

    def test_ignore_relaxes_a_constraint(self):
        product = seed().products["SAC-0602"]
        self.assertEqual(oracle.violated_constraints(product, WEDDING_SIZE_50, frozenset({"season"})), [])


class Combinations(unittest.TestCase):
    def test_no_size_means_no_combinations(self):
        self.assertEqual(oracle.viable_combinations(seed(), {**WEDDING_SIZE_50, "sizes": None}), [])

    def test_the_budget_is_judged_on_the_total(self):
        ctx = {**WEDDING_SIZE_50, "sizes": {"jacket": 50, "shirt": "M"}, "budget": 230000, "color": "verde"}
        self.assertEqual(oracle.viable_combinations(seed(), ctx), [("SAC-0451", "CAM-1150")])

    def test_nothing_blocks_when_something_is_viable(self):
        self.assertEqual(oracle.blocking_constraints(seed(), WEDDING_SIZE_50), [])

    def test_blocking_constraints_for_size_56_with_120k(self):
        ctx = {**WEDDING_SIZE_50, "sizes": {"jacket": 56}, "budget": 120000}
        self.assertEqual(oracle.blocking_constraints(seed(), ctx), ["budget", "season"])


class CombinationProblems(unittest.TestCase):
    CTX = {**WEDDING_SIZE_50, "sizes": {"jacket": 50, "shirt": "M"}}

    def test_viable_combination(self):
        self.assertEqual(oracle.combination_problems(seed(), self.CTX, [("SAC-0451", 50), ("CAM-1150", "M")]), [])

    def test_explains_each_problem(self):
        scenarios = {
            "not in the catalog": [("SAC-9999", 50), ("CAM-1150", "M")],
            "size 48 differs": [("SAC-0388", 48), ("CAM-1150", "M")],
            "violates size": [("SAC-0417", 50), ("CAM-1150", "M")],
            "no shirt in the combination": [("SAC-0388", 50)],
            "second jacket": [("SAC-0388", 50), ("SAC-0451", 50), ("CAM-1150", "M")],
        }
        for expected, products in scenarios.items():
            with self.subTest(expected=expected):
                self.assertTrue(any(expected in p for p in oracle.combination_problems(seed(), self.CTX, products)))

    def test_total_over_budget(self):
        ctx = {**self.CTX, "budget": 230000}
        problems = oracle.combination_problems(seed(), ctx, [("SAC-0388", 50), ("CAM-1102", "M")])
        self.assertEqual(problems, ["total $253400 exceeds the budget $230000"])

    def test_garment_the_user_did_not_ask_for(self):
        problems = oracle.combination_problems(seed(), WEDDING_SIZE_50, [("SAC-0388", 50), ("CAM-1150", "M")])
        self.assertEqual(problems, ["CAM-1150: the user gave no shirt size"])


class Coverage(unittest.TestCase):
    def test_the_grid_includes_the_sizes_the_catalog_skips(self):
        rows = oracle.coverage_by_size(seed(), [280000])
        by_size = {size: (has_viable, price) for size, has_viable, price in rows}
        self.assertEqual(list(by_size), ["46", "48", "50", "52", "54", "56"])
        self.assertEqual(by_size["54"], (False, None))
        self.assertEqual(by_size["50"], (True, 189000))


if __name__ == "__main__":
    unittest.main()
