"""What the chat page writes from the API's answers: the evidence threshold a turn used, a ranking
title that names no garment, the catalog-rebuild notice and the message cap (issue #45), and a
turn drawn without icons or em dashes, its decision as a text badge and no assistant avatar.

The page runs under ``AppTest`` against ``tests.ui.test_app_api_errors.FakeApi``.
"""
import re
import unittest
from dataclasses import asdict
from unittest import mock

import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

from eval.contract import Candidate, Context, Product, Rankings, Recommendation, ToolCall, Turn
from tests.ui.test_app_api_errors import PAGE, FakeApi, shown

TROUSERS = Rankings(semantic=["PAN-1", "PAN-2"], context=["PAN-2", "PAN-1"], hybrid=["PAN-1", "PAN-2"])
ICON = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")
"""Emoji and pictographic symbols, ✔ and ✘ among them."""

TROUSER_A = {"id": "PAN-1", "name": "Pantalón gris carbón", "size": 42, "price": 100000, "image": "https://x/a.jpg"}
TROUSER_B = {"id": "PAN-2", "name": "Pantalón gris medio", "size": 42, "price": 104000, "image": ""}


def recommended(*items: dict) -> Recommendation:
    """The recommendation of ``items``, three units in stock each, with no garments of the user's."""
    return Recommendation(products=[Product(id=i["id"], size=i["size"], stock=3, price=i["price"]) for i in items],
                          own_garments=[], total=sum(i["price"] for i in items))


def page_texts(at: AppTest) -> str:
    """Every text on the page, titles, button labels and dataframe cells included."""
    cells = [str(value) for frame in at.dataframe for value in frame.value.values.flatten()]
    return "\n".join([shown(at), *(title.value for title in at.title), *(b.label for b in at.button), *cells])


class ChatPageTextsTest(unittest.TestCase):
    def setUp(self):
        st.cache_data.clear()
        self.api = FakeApi()
        self.enterContext(mock.patch("requests.request", side_effect=self.api.request))

    def open_saved(self, details: dict, rankings=None, **turn) -> AppTest:
        """The page restoring conversation ``s1`` (``?chat=s1``), whose one turn has ``details``.

        ``turn`` overrides fields of the saved ``Turn``.
        """
        turn = Turn(turn_id=1, user_input="Necesito un pantalón", response="Opciones",
                    decision="recommend", rankings=rankings, **turn)
        self.api.saved["s1"] = [{"turn": asdict(turn), "details": details}]
        at = AppTest.from_file(str(PAGE), default_timeout=10)
        at.query_params["chat"] = "s1"
        at.run()
        self.assertFalse(at.exception)
        return at

    def test_the_sources_tab_shows_the_threshold_the_turn_used(self):
        at = self.open_saved({"event_score": 0.61, "evidence_threshold": 0.3})
        self.assertIn("**0.61** (umbral 0,30)", shown(at))

    def test_a_saved_turn_without_a_threshold_shows_the_score_alone(self):
        at = self.open_saved({"event_score": 0.61})
        self.assertIn("**0.61**", shown(at))
        self.assertNotIn("umbral", shown(at))

    def test_the_ranking_tab_names_no_garment(self):
        at = self.open_saved({}, rankings=TROUSERS)
        self.assertIn("Tres órdenes del mismo conjunto de candidatos:", shown(at))
        self.assertNotIn("conjunto de sacos", shown(at))

    def test_a_catalog_rebuild_is_announced_and_the_chat_stays_open(self):
        for rebuilding in (False, True):
            with self.subTest(rebuilding=rebuilding):
                st.cache_data.clear()
                self.api.health["rebuilding"] = rebuilding
                at = AppTest.from_file(str(PAGE), default_timeout=10).run()
                self.assertFalse(at.exception)
                self.assertEqual(len(at.chat_input), 1)
                self.assertEqual(any("se está actualizando" in info.value for info in at.info), rebuilding)

    def test_the_chat_input_caps_messages_at_the_api_limit(self):
        at = AppTest.from_file(str(PAGE), default_timeout=10).run()
        self.assertEqual(at.chat_input[0].proto.max_chars, 2000)

    def test_a_turn_shows_no_icon_and_no_em_dash(self):
        at = self.open_saved(
            {}, rankings=TROUSERS, retrieved_contexts=[Context(id="GUIA-01", kind="guide", text="t", score=0.5)],
            citations=["GUIA-01"],
            tool_calls=[ToolCall(name="check_stock", arguments={"sku": "PAN-1", "size": 42},
                                 result={"stock": 0, "price": None})],
            candidates=[Candidate(id="PAN-1", viable=False, violations=["budget"])],
            recommendation=Recommendation(products=[], own_garments=[], total=0))
        text = page_texts(at)
        self.assertNotRegex(text, ICON)
        self.assertNotIn("\u2014", text)
        self.assertEqual([b.label for b in at.button if b.proto.icon], [])
        cited = next(frame.value for frame in at.dataframe if "Citada" in frame.value.columns)
        self.assertEqual(cited["Citada"].tolist(), ["Sí"])
        viable = next(frame.value for frame in at.dataframe if "Viable" in frame.value.columns)
        self.assertEqual(viable["Viable"].tolist(), ["No"])

    def test_the_decision_badge_is_text_only(self):
        at = self.open_saved({})
        self.assertIn(":green-badge[Recomendación] :gray[turno 1 ·", shown(at))

    def test_the_assistant_answers_without_an_avatar(self):
        at = self.open_saved({})
        self.assertEqual([message.name for message in at.chat_message], ["user"])
        self.assertIn("Opciones", shown(at))

    def test_a_missing_context_value_reads_as_no_data(self):
        at = self.open_saved({})
        self.assertIn("sin dato", at.table[0].value["Valor"].tolist())

    def test_each_option_is_a_card_with_its_title_and_total(self):
        at = self.open_saved({"products": {"PAN-1": TROUSER_A}, "options": [[TROUSER_A], [TROUSER_B]]},
                             recommendation=recommended(TROUSER_A))
        text = shown(at)
        for expected in ("Opción 1 · recomendada", "$100.000", "Otras opciones", "Opción 2", "$104.000",
                         "Prendas propias: ninguna"):
            self.assertIn(expected, text)
        self.assertNotIn("<br>", text)

    def test_a_garment_without_image_keeps_its_tile(self):
        at = self.open_saved({"products": {"PAN-1": TROUSER_A}, "options": [[TROUSER_A], [TROUSER_B]]},
                             recommendation=recommended(TROUSER_A))
        self.assertIn("Pantalón gris medio", shown(at))
        self.assertIn("Sin imagen", shown(at))

    def test_a_product_missing_from_the_details_still_shows_its_id(self):
        at = self.open_saved({}, recommendation=recommended(TROUSER_A))
        self.assertIn("PAN-1", shown(at))
        self.assertIn("Sin imagen", shown(at))

    def test_prices_sort_as_numbers(self):
        at = self.open_saved({"products": {"PAN-1": TROUSER_A}}, recommendation=recommended(TROUSER_A),
                             tool_calls=[ToolCall(name="check_stock", arguments={"sku": "PAN-1", "size": 42},
                                                  result={"stock": 3, "price": 100000}),
                                         ToolCall(name="check_stock", arguments={"sku": "PAN-9", "size": 42},
                                                  result={"stock": 0, "price": None})])
        priced_tables = [frame.value for frame in at.dataframe if "Precio" in frame.value.columns]
        self.assertEqual(len(priced_tables), 2)
        for table in priced_tables:
            self.assertTrue(pd.api.types.is_numeric_dtype(table["Precio"]), table["Precio"].tolist())
        self.assertNotIn("\u2014", page_texts(at))
