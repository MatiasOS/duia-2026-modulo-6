"""ranking: hard constraints filter, the hybrid score orders, the blocking constraint is named."""
import unittest

from eval.contract import RequestContext
from src.agent.ranking import Item, Preferences, blocking_constraint, rank, violations


def jacket(sku, price, stock=2, color="azul", season="summer", fits=True, semantic=0.5):
    facts = {"id": sku, "type": "jacket", "name": sku, "color_name": color, "price": price,
             "fits_occasion": fits, "season": season}
    return Item(facts=facts, size=50, stock=stock, price=price, semantic=semantic)


def shirt(sku, price, stock=5, semantic=0.5):
    facts = {"id": sku, "type": "shirt", "name": sku, "color_name": "blanco", "price": price,
             "fits_occasion": True, "season": "summer"}
    return Item(facts=facts, size="M", stock=stock, price=price, semantic=semantic)


CTX = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50}, budget=250000)


class RankingTest(unittest.TestCase):
    def test_a_sold_out_first_candidate_gives_way_to_an_alternative(self):
        """A sold-out first candidate gives way to an alternative.

        This is the example of the assignment: the closest jacket is sold out in the user's size.
        """
        items = [jacket("A", 200000, stock=0, semantic=0.9), jacket("B", 190000, semantic=0.6)]
        result = rank(items, CTX, None, {"A": 10, "B": 1})
        self.assertEqual(result.rankings.semantic[0], "A")
        self.assertEqual(result.rankings.hybrid[0], "B")
        self.assertEqual([i.id for i in result.chosen], ["B"])

    def test_the_three_orders_rank_the_same_jackets(self):
        items = [jacket("A", 1, semantic=0.2), jacket("B", 2, semantic=0.9), shirt("S", 3)]
        rankings = rank(items, CTX, None, {}).rankings
        self.assertEqual(set(rankings.semantic), {"A", "B"})
        self.assertEqual(set(rankings.semantic), set(rankings.context))
        self.assertEqual(set(rankings.context), set(rankings.hybrid))

    def test_the_complement_must_fit_in_the_budget_with_the_jacket(self):
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50, "shirt": "M"}, budget=230000)
        items = [jacket("J", 189000), shirt("EXPENSIVE", 54900, semantic=0.9), shirt("CHEAP", 38900, semantic=0.4)]
        self.assertEqual([i.id for i in rank(items, ctx, None, {}).chosen], ["J", "CHEAP"])

    def test_the_profile_breaks_ties_between_viable_jackets(self):
        user = {"price_range": [90000, 210000], "colors": ["azul"]}
        items = [jacket("GREEN", 189000, color="verde", semantic=0.9), jacket("BLUE", 198500, color="azul", semantic=0.5)]
        self.assertEqual(rank(items, CTX, user, {}).chosen[0].id, "BLUE")

    def test_the_most_negotiable_blocking_constraint_is_named(self):
        """The most negotiable blocking constraint is named.

        Relaxing the season would also work, but the budget is more negotiable, so it is the one named.
        """
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 56}, budget=120000)
        items = [jacket("SUMMER", 134000), jacket("WINTER", 112000, season="winter")]
        blocked_by, options, partners = blocking_constraint(items, ["SUMMER", "WINTER"], ctx)
        self.assertEqual(partners, [])
        self.assertEqual(blocked_by, "budget")
        self.assertEqual([[i.id for i in combo] for combo in options], [["SUMMER"]])

    def test_without_a_single_relaxation_the_most_broken_constraint_is_named(self):
        items = [jacket("X", 999999, stock=0, color="verde")]
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50}, budget=1000, color="azul")
        result = rank(items, ctx, None, {})
        self.assertFalse(result.chosen)
        self.assertIn(result.blocked_by, violations(items[0], ctx))

    def test_a_requested_garment_without_candidates_names_no_constraint(self):
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"shoes": 42})
        result = rank([], ctx, None, {})
        self.assertEqual(result.unavailable, ["shoes"])
        self.assertIsNone(result.blocked_by)
        self.assertEqual(result.chosen, [])

    def test_a_missing_garment_is_the_reason_even_when_other_candidates_break_something(self):
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50, "shoes": 42})
        result = rank([jacket("WINTER", 150000, season="winter")], ctx, None, {})
        self.assertEqual(result.unavailable, ["shoes"])
        self.assertIsNone(result.blocked_by)

    def test_blocking_constraint_refuses_a_garment_without_candidates(self):
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"shoes": 42})
        with self.assertRaises(ValueError):
            blocking_constraint([], [], ctx)


class PreferencesTest(unittest.TestCase):
    """What Codex's version handled and the unified one keeps: rejected colors, optional shirt, another option."""

    def test_a_rejected_color_is_a_color_violation(self):
        items = [jacket("BLUE", 190000, color="azul", semantic=0.9), jacket("GREEN", 189000, color="verde")]
        result = rank(items, CTX, None, {}, Preferences(excluded_colors=("azul",)))
        self.assertEqual(result.chosen[0].id, "GREEN")
        blue = next(c for c in result.candidates if c.id == "BLUE")
        self.assertIn("color", blue.violations)

    def test_an_optional_shirt_is_dropped_to_fit_the_budget(self):
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50, "shirt": "M"}, budget=200000)
        items = [jacket("J", 189000), shirt("S", 38900)]
        self.assertFalse(rank(items, ctx, None, {}).chosen)
        result = rank(items, ctx, None, {}, Preferences(optional=("shirt",)))
        self.assertEqual([i.id for i in result.chosen], ["J"])
        self.assertEqual(result.dropped, ["shirt"])

    def test_another_option_skips_what_was_shown(self):
        items = [jacket("A", 190000, semantic=0.9), jacket("B", 180000, semantic=0.5)]
        first = rank(items, CTX, None, {}).chosen[0].id
        again = rank(items, CTX, None, {}, Preferences(shown=((first,),), alternative=True))
        self.assertNotEqual(again.chosen[0].id, first)
        self.assertFalse(again.repeated)
        both = rank(items, CTX, None, {}, Preferences(shown=(("A",), ("B",)), alternative=True))
        self.assertTrue(both.repeated)

    def test_another_option_prefers_another_jacket_over_another_shirt(self):
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50, "shirt": "M"}, budget=300000)
        items = [jacket("A", 190000, semantic=0.9), jacket("B", 180000, semantic=0.5),
                 shirt("S1", 40000, semantic=0.9), shirt("S2", 39000, semantic=0.5)]
        again = rank(items, ctx, None, {}, Preferences(shown=(("A", "S1"),), alternative=True))
        self.assertEqual(again.chosen[0].id, "B")

    def test_every_event_keeps_the_products_that_declare_its_occasion(self):
        for event in ("night_wedding", "other"):
            with self.subTest(event=event):
                ctx = RequestContext(event=event, season="summer", sizes={"jacket": 50}, budget=250000)
                fitting = jacket("FITS", 150000)
                other = jacket("OTHER", 150000, fits=False, semantic=0.9)
                result = rank([fitting, other], ctx, None, {})
                self.assertEqual([i.id for i in result.chosen], ["FITS"])
                self.assertIn("occasion", next(c for c in result.candidates if c.id == "OTHER").violations)

    def test_several_options_with_different_jackets_first(self):
        items = [jacket("A", 190000, semantic=0.9), jacket("B", 180000, semantic=0.5), jacket("C", 170000, semantic=0.4)]
        options = rank(items, CTX, None, {}).options
        self.assertEqual(len(options), 3)
        self.assertEqual(len({combo[0].id for combo in options}), 3)

    def test_a_pair_is_named_when_one_relaxation_is_not_enough(self):
        ctx = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50}, budget=100000, color="verde")
        items = [jacket("BLUE", 190000, color="azul")]
        result = rank(items, ctx, None, {})
        self.assertEqual((result.blocked_by, result.also_blocking), ("budget", ["color"]))


if __name__ == "__main__":
    unittest.main()
