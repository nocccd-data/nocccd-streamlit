"""COI tab: a selected term that returns no rows is named on screen.

The tab used to warn only when *every* selected term came back empty, so a
term missing from the published extract (e.g. right after the term list rolls
forward, before the next refresh) silently dropped out of the totals.
"""

import pandas as pd

from src.scripts.tabs.coi_nhrdist_val import _missing_terms


def test_names_selected_terms_with_no_rows():
    df = pd.DataFrame({"mis_term_id": ["247", "253", "253", "255", "257"]})
    selected = ["247", "253", "255", "257", "263", "265"]
    assert _missing_terms(selected, df) == ["263", "265"]


def test_none_missing():
    df = pd.DataFrame({"mis_term_id": ["263", "265"]})
    assert _missing_terms(["265", "263"], df) == []


def test_numeric_term_column_still_matches():
    # The Hyper column may come back numeric; the selection is always strings.
    df = pd.DataFrame({"mis_term_id": [247, 253]})
    assert _missing_terms(["247", "253", "263"], df) == ["263"]
