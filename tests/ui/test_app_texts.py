"""What the chat page writes from the API's answers (issue #45): the evidence threshold a turn used,
a ranking title that names no garment, the catalog-rebuild notice and the message cap.

The page runs under ``AppTest`` against ``tests.ui.test_app_api_errors.FakeApi``.
"""
import unittest
from dataclasses import asdict
from unittest import mock

import streamlit as st
from streamlit.testing.v1 import AppTest

from eval.contract import Rankings, Turn
from tests.ui.test_app_api_errors import PAGE, FakeApi, shown

TROUSERS = Rankings(semantic=["PAN-1", "PAN-2"], context=["PAN-2", "PAN-1"], hybrid=["PAN-1", "PAN-2"])


class ChatPageTextsTest(unittest.TestCase):
    def setUp(self):
        st.cache_data.clear()
        self.api = FakeApi()
        self.enterContext(mock.patch("requests.request", side_effect=self.api.request))

    def open_saved(self, details: dict, rankings=None) -> AppTest:
        """The page restoring conversation ``s1`` (``?chat=s1``), whose one turn has ``details``."""
        turn = Turn(turn_id=1, user_input="Necesito un pantalón", response="Opciones",
                    decision="recommend", rankings=rankings)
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
