"""The Home cards and the sidebar dropdown list the same tabs, in the same order.

The dropdown is built from ``tabs.TABS`` minus admin-protected tabs
(``streamlit_app.py``); the Home cards come from ``home_config.PROJECTS``.
Each card's Open button sets the dropdown to its ``tab_label``, so a label
missing from ``TABS`` breaks that button, and the user wants both lists in
one order (2026-12-06). Hiding or restoring a tab means editing both files;
this fails if only one was changed.
"""

from src.scripts.admin_config import PROTECTED_TABS
from src.scripts.home_config import PROJECTS
from src.scripts.tabs import TABS


def test_home_cards_match_dropdown_order():
    dropdown = [label for label, _ in TABS if label not in PROTECTED_TABS]
    cards = [p["tab_label"] for p in PROJECTS]
    assert cards == dropdown
