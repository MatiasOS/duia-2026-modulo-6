"""The admin page (src/ui/pages/admin.py) offers the catalog's vocabulary.

The page is an API client that imports nothing from ``src``, so its constants are read with
``ast`` instead of running Streamlit.
"""
import ast
import unittest

from src.infra.config import ROOT
from src.infra.validate import OCCASIONS

PAGE = ROOT / "src" / "ui" / "pages" / "admin.py"


def page_constant(name: str):
    tree = ast.parse(PAGE.read_text(encoding="utf-8"))
    assignment = next(node for node in tree.body if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == name for target in node.targets))
    return ast.literal_eval(assignment.value)


class AdminPageVocabularyTest(unittest.TestCase):
    def test_the_occasions_column_offers_exactly_the_occasions_the_validator_accepts(self):
        self.assertEqual(tuple(page_constant("OCCASION_LABEL")), OCCASIONS)


if __name__ == "__main__":
    unittest.main()
