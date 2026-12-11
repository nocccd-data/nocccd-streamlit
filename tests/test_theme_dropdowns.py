"""Sidebar popup lists must not inherit the sidebar's white text.

Streamlit portals a widget's open list to <body>, but the list keeps the
sidebar's text color, so in light mode its options are white on white.
The selectbox list (stSelectboxVirtualDropdown) was fixed in 28dce17; the
multiselect list (stMultiSelectDropdown) was missed: removing a year on a
BOT tab showed an empty white box (2026-12-11).
"""

import re

import pytest

from src.scripts.theme import THEME_CSS

DROPDOWNS = ["stSelectboxVirtualDropdown", "stMultiSelectDropdown"]


def _rules_for(testid: str) -> list[tuple[str, str]]:
    """Return (selector, body) pairs whose selector names this testid."""
    css = re.sub(r"/\*.*?\*/", "", THEME_CSS, flags=re.DOTALL)
    return [
        (sel, body)
        for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", css)
        if f'[data-testid="{testid}"]' in sel
    ]


@pytest.mark.parametrize("testid", DROPDOWNS)
def test_dropdown_option_text_follows_app_scheme(testid):
    assert any(
        "[role=\"option\"]" in sel
        and "color: light-dark(#000000, #FFFFFF) !important" in body
        for sel, body in _rules_for(testid)
    ), f"{testid}: option text must be black in light mode"


@pytest.mark.parametrize("testid", DROPDOWNS)
def test_dropdown_focused_option_highlight_is_visible(testid):
    assert any(
        "[data-focused]" in sel
        and "[data-item-hl]" in sel
        and "background-color: light-dark(" in body
        for sel, body in _rules_for(testid)
    ), f"{testid}: hovered option needs the main-area highlight"


def test_multiselect_no_results_message_is_visible():
    # "No results" sits in the listbox but outside any [role="option"].
    assert any(
        '[role="listbox"] *' in sel
        and "color: light-dark(#000000, #FFFFFF) !important" in body
        for sel, body in _rules_for("stMultiSelectDropdown")
    )
