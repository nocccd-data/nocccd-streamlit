import io
import textwrap
from decimal import ROUND_HALF_UP, Decimal

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter
from matplotlib.transforms import Bbox

from src.pipeline.config import DATASETS
from src.pipeline.publish import is_transient_download_error
from src.scripts.data_provider import (
    TABLEAU_RETRY_MESSAGE,
    fetch_kpi_persistence,
    fetch_kpi_persistence_noce,
    fetch_term_calendar,
)
from src.scripts.pdf_cache import (
    cached_excel_bytes,
    cached_pdf_bytes,
    clear_excel_cache,
    clear_pdf_cache,
)
# Generic Excel writer shared with the BOT tabs (ExcelSection /
# sections_to_excel_bytes are not BOT-specific).
from src.scripts.tabs.bot_excel_helpers import (
    EXCEL_MIME,
    ExcelSection,
    sections_to_excel_bytes,
)

_CFG = DATASETS["kpi_persistence"]
_DEFAULT_TERMS = _CFG[_CFG["param_name"]]

CAMP_MAP = {"1": "Cypress", "2": "Fullerton", "3": "NOCE"}

# The NOCE cohort again, without students who enroll at Cypress or Fullerton in
# the follow-up term (`dwh.mv_noce_persistence_excl_credit`). It gets its own
# chart right after NOCE and is carried through every step as one more campus.
NOCE_EXCL_CREDIT = "NOCE (excl. Credit Students)"
CAMPUSES = (*CAMP_MAP.values(), NOCE_EXCL_CREDIT)

# The credit exclusion moves NOCE by -0.1 to +0.3 points (live, Fall 2020-2025),
# so at whole percents the two NOCE charts would print identical labels.
_ONE_DECIMAL_CAMPUSES = frozenset({CAMP_MAP["3"], NOCE_EXCL_CREDIT})

# Display labels for student types, ordered as they should appear in legends.
STYP_MAP = {
    "first_time": "First-Time",
    "first_time_trans": "First-Time Transfer",
    "returning": "Returning",
    "continuing": "Continuing",
    "adult": "Adult",
    "concurrent": "Concurrent",
    "dual_enroll": "Dual Enrollment",
}

OVERALL_LABEL = "Overall"

# The two rates do NOT share a denominator. Fall → Spring divides by the fall
# cohort minus that fall's completers (``curr_fall_p_count``); Fall → Next Fall
# divides by the fall cohort minus anyone who completed in the fall *or the
# following spring* (``next_fall_p_denominator``), since a student who already
# earned a credential would not be expected to re-enroll. Using
# ``curr_fall_p_count`` for both — as this tab did before the MV was rebuilt —
# understates Fall → Next Fall by several points and makes the chart disagree
# with the MV's own rate columns.
RATE_OPTIONS = {
    "Fall → Spring": {
        "rate_col": "spring_persistence_rate",
        "p_count_col": "curr_fall_p_count",
        "p_count_label": "Fall P-Count",
        "headcount_col": "spring_total_headcount",
        "term_code_col": "spring_term_code",
        "follow_up": "the following spring",
    },
    "Fall → Next Fall": {
        "rate_col": "next_fall_persistence_rate",
        "p_count_col": "next_fall_p_denominator",
        "p_count_label": "Fall P-Count (less spring completers)",
        "headcount_col": "next_fall_total_headcount",
        "term_code_col": "next_fall_term_code",
        "follow_up": "the next fall",
    },
}

# Term codes carried per row so the follow-up term's calendar can be looked up.
# They are grouped, never aggregated — see `_build_overall`.
_TERM_CODE_COLS = ("spring_term_code", "next_fall_term_code")

# Columns `_prepare_data` / `_build_overall` cannot work without. An extract
# built before an MV rebuild lacks `next_fall_p_denominator` or the follow-up
# term codes, which would otherwise surface as a bare KeyError traceback.
_REQUIRED_COLS = frozenset({
    "mis_term_id",
    "camp_code",
    "styp_code",
    "curr_fall_p_count",
    "next_fall_p_denominator",
    "spring_total_headcount",
    "next_fall_total_headcount",
    *_TERM_CODE_COLS,
})

# The NOCE extract's credit-excluded counts, renamed onto the columns the rest
# of the tab reads. Its unchanged-rule columns repeat the main extract's NOCE
# rows; the charts ignore them and only the difference table reads them.
_EXCL_CREDIT_COLS = {
    "spring_p_count_excl_credit": "curr_fall_p_count",
    "spring_headcount_excl_credit": "spring_total_headcount",
    "next_fall_p_denominator_excl_credit": "next_fall_p_denominator",
    "next_fall_headcount_excl_credit": "next_fall_total_headcount",
}
_NOCE_BASE_COLS = (
    "mis_term_id",
    "camp_code",
    "styp_code",
    *_TERM_CODE_COLS,
    *_EXCL_CREDIT_COLS.values(),
)
_NOCE_EXCL_REQUIRED_COLS = frozenset({*_NOCE_BASE_COLS, *_EXCL_CREDIT_COLS})


# ---------------------------------------------------------------------------
# Data preparation
# ---------------------------------------------------------------------------

def _term_label(term_id: int) -> str:
    """``247`` -> ``Fall 2024`` — the fall term the cohort *starts* in.

    The MV labels this ``2024-25 Fall`` and the tab used to strip the
    ``" Fall"`` suffix, leaving a bare ``2024-25`` that reads as though it
    might mean the spring. It is the fall cohort: ``Fall 2024`` persists into
    Spring 2025 (Fall → Spring) or Fall 2025 (Fall → Next Fall). Naming it the
    same way as the Applied-to-Enrolled tab keeps one MIS term reading
    identically across both.
    """
    return f"Fall {2000 + int(term_id) // 10}"


def _prepare_data(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["campus"] = out["camp_code"].astype(str).map(CAMP_MAP)
    out["term_sort"] = out["mis_term_id"].astype(int)
    out["term_short"] = out["term_sort"].map(_term_label)
    out["styp_label"] = out["styp_code"].astype(str).map(STYP_MAP).fillna(
        out["styp_code"].astype(str)
    )
    for col in ("curr_fall_p_count", "next_fall_p_denominator",
                "spring_total_headcount", "next_fall_total_headcount"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    # Recompute per-type rates from the raw counts. The MV's own rate columns
    # are rounded to 2 dp, and the Overall line divides summed counts, so
    # recomputing keeps every line on one unrounded methodology. Each rate uses
    # its own denominator — see RATE_OPTIONS.
    spring_denom = out["curr_fall_p_count"].where(out["curr_fall_p_count"] > 0)
    next_fall_denom = out["next_fall_p_denominator"].where(
        out["next_fall_p_denominator"] > 0
    )
    out["spring_persistence_rate"] = (
        out["spring_total_headcount"] / spring_denom
    )
    out["next_fall_persistence_rate"] = (
        out["next_fall_total_headcount"] / next_fall_denom
    )
    return out.sort_values(["term_sort", "campus", "styp_label"])


def _prepare_noce_excl_credit(df: pd.DataFrame) -> pd.DataFrame:
    """The NOCE-excluding-credit extract, shaped like `_prepare_data` output.

    Only the ``*_excl_credit`` counts are kept, under the standard names, so
    the Overall line, incomplete cohorts, provisional flags, projections, the
    PDF and the Excel all handle it as one more campus.
    """
    keep = [
        "mis_term_id", "camp_code", "styp_code", *_TERM_CODE_COLS,
        *_EXCL_CREDIT_COLS,
    ]
    out = _prepare_data(df[keep].rename(columns=_EXCL_CREDIT_COLS))
    out["campus"] = NOCE_EXCL_CREDIT
    return out


def _prepare_noce_pair(df: pd.DataFrame) -> pd.DataFrame:
    """Both NOCE series from the NOCE extract alone: its unchanged-rule
    columns as ``NOCE`` and its credit-excluded ones as `NOCE_EXCL_CREDIT`.

    The difference table reads this rather than the main extract's NOCE rows.
    One refresh, so its Change is the credit exclusion and nothing else: on
    2026-09-30 the main extract was a day behind and its Fall 2024 cohort one
    student bigger, which printed -215 where the exclusion is -214.
    """
    return pd.concat(
        [_prepare_data(df[list(_NOCE_BASE_COLS)]), _prepare_noce_excl_credit(df)],
        ignore_index=True,
    )


def _load_noce_extract(
    terms: tuple[str, ...],
) -> tuple[pd.DataFrame | None, str | None]:
    """``(pair, error)`` — never raises. ``pair`` is `_prepare_noce_pair`.

    The extra chart and table must not take the Cypress, Fullerton and NOCE
    charts down with them. An extract that was never published, predates a
    column, or has no rows for the selection leaves those three as they are,
    and the tab shows the reason where the new chart would be.
    """
    run = "`python -m src.pipeline.run kpi_persistence_noce`"
    try:
        df = fetch_kpi_persistence_noce(terms)
    except Exception as exc:  # noqa: BLE001 - surfaced to the user verbatim
        if is_transient_download_error(exc):
            # The extract exists; only Tableau's download failed. Re-running
            # the pipeline would not help, so don't tell the user to.
            return None, TABLEAU_RETRY_MESSAGE
        return None, f"{type(exc).__name__}: {exc}. Run {run}."
    if df.empty:
        return None, f"The extract has no rows for the selected terms. Run {run}."
    missing = _NOCE_EXCL_REQUIRED_COLS.difference(df.columns)
    if missing:
        return None, (
            f"The extract is missing `{'`, `'.join(sorted(missing))}`. Refresh "
            f"`dwh.mv_noce_persistence_excl_credit`, then run {run}."
        )
    return _prepare_noce_pair(df), None


def _build_overall(df: pd.DataFrame) -> pd.DataFrame:
    """Compute overall persistence per campus/term (weighted average).

    The follow-up term codes are grouping keys, not aggregates: they are
    constant within a campus/term (one track per campus), so grouping by them
    carries them through without adding rows — the same reason the MV repeats
    these expressions in its own GROUP BY.
    """
    agg = (
        df.groupby(
            ["campus", "term_short", "term_sort", *_TERM_CODE_COLS],
            as_index=False,
            # pandas drops rows whose grouping key is NaN by default. The MV's
            # CASE/ELSE makes a null term code unlikely, but TO_CHAR(NULL + 10)
            # is NULL, so it is reachable — and a dropped row would delete a
            # whole campus/term from the Overall line, counts and all, silently
            # and in BOTH modes at once. Keep it: `_attach_completeness` then
            # sees no calendar match and flags it provisional, which surfaces
            # the anomaly instead of hiding it.
            dropna=False,
        )
        .agg(
            curr_fall_p_count=("curr_fall_p_count", "sum"),
            next_fall_p_denominator=("next_fall_p_denominator", "sum"),
            spring_total_headcount=("spring_total_headcount", "sum"),
            next_fall_total_headcount=("next_fall_total_headcount", "sum"),
        )
    )
    spring_denom = agg["curr_fall_p_count"].where(agg["curr_fall_p_count"] > 0)
    next_fall_denom = agg["next_fall_p_denominator"].where(
        agg["next_fall_p_denominator"] > 0
    )
    agg["spring_persistence_rate"] = (
        agg["spring_total_headcount"] / spring_denom
    )
    agg["next_fall_persistence_rate"] = (
        agg["next_fall_total_headcount"] / next_fall_denom
    )
    agg["styp_label"] = OVERALL_LABEL
    return agg.sort_values("term_sort")


def _styp_order(df: pd.DataFrame) -> list[str]:
    present = set(df["styp_label"].unique())
    return [label for label in STYP_MAP.values() if label in present]


def _drop_incomplete(
    df_types: pd.DataFrame, df_overall: pd.DataFrame, headcount_col: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Drop campus/term points whose follow-up term has not happened yet.

    The newest fall cohort has no spring (or next-fall) registrations yet, so
    its rate computes to a flat 0% and plots as a cliff. Completeness is
    decided per campus/term from the *summed* follow-up headcount, so a single
    student type that genuinely fell to zero still shows as 0%.
    """
    keep = df_overall.loc[df_overall[headcount_col] > 0, ["campus", "term_sort"]]
    return (
        df_types.merge(keep, on=["campus", "term_sort"], how="inner"),
        df_overall.merge(keep, on=["campus", "term_sort"], how="inner"),
    )


def _attach_completeness(
    df: pd.DataFrame,
    calendar: pd.DataFrame,
    term_code_col: str,
    today: pd.Timestamp,
) -> pd.DataFrame:
    """Flag rows whose follow-up term has not finished yet.

    Adds ``is_provisional`` (the follow-up term is still running, so the count
    is partial) and ``has_calendar`` (False when the term code has no
    ``stvterm`` row).

    A term is provisional through its own end date *inclusive* — complete iff
    ``end_date < today``.

    The join is on ``stvterm_code`` and never on ``mis_term_id``: one MIS term
    maps to both a credit term (suffix ``0``) and a NOCE term (suffix ``5``),
    so joining on it would fan every row 2:1 and attach the wrong track's
    calendar to half of them. The MV resolves the track per campus and hands
    us the resolved code.

    A missing calendar row yields ``NaT``, and every comparison against ``NaT``
    is False, so an unmatched term lands on *provisional* — the safe
    direction, since claiming a term is final is the costlier error. That is
    deliberate rather than incidental, and ``has_calendar`` exists so a gap can
    be surfaced instead of passing as a silent caveat. This is not theoretical:
    Banner may define a credit term before its NOCE counterpart.
    """
    end_by_code = _end_dates(calendar)
    out = df.copy()
    end = out[term_code_col].astype(str).str.strip().map(end_by_code)
    out["has_calendar"] = end.notna()
    out["is_provisional"] = ~(end < today)
    return out


def _end_dates(calendar: pd.DataFrame) -> pd.Series:
    """``stvterm_code`` -> end date, the lookup every completeness check uses."""
    cal = calendar[["stvterm_code", "stvterm_end_date"]].copy()
    cal["stvterm_code"] = cal["stvterm_code"].astype(str).str.strip()
    if not cal["stvterm_code"].is_unique:
        dupes = cal.loc[cal["stvterm_code"].duplicated(), "stvterm_code"].unique()
        raise ValueError(
            f"term_calendar has duplicate stvterm_code values: {', '.join(dupes)}. "
            "It must be one row per term to be a safe lookup."
        )
    # `errors="coerce"` is load-bearing: stvterm carries a `999999` sentinel
    # term ending 2999-05-15, which is outside pandas' nanosecond datetime64
    # range and would otherwise raise OutOfBoundsDatetime for the whole lookup.
    # Coercing it to NaT is also semantically right — an end date we cannot
    # represent is certainly not in the past, so it lands on provisional.
    return pd.to_datetime(
        cal.set_index("stvterm_code")["stvterm_end_date"], errors="coerce"
    )


def _attach_credit_completeness(
    df: pd.DataFrame,
    calendar: pd.DataFrame,
    persistence_type: str,
    today: pd.Timestamp,
) -> pd.DataFrame:
    """Keep an excluded-series point provisional until its credit terms end.

    Its exclusion reads credit enrollment, and credit terms end on their own
    dates: NOCE Spring 2026 ended May 21, credit Spring 2026 May 30. In
    between, the NOCE-only flag called Fall 2025 → Spring 2026 final while a
    late credit registration could still move a student out of that cohort.

    Only rows of `NOCE_EXCL_CREDIT` change, and only toward provisional. A
    credit term missing from the calendar has not verifiably ended, so it
    also counts as provisional; the NOCE term's own gap handling
    (``has_calendar``, "unverified") is left as `_attach_completeness` set it.
    """
    mask = df["campus"] == NOCE_EXCL_CREDIT
    if not mask.any():
        return df
    end_by_code = _end_dates(calendar)
    terms = df.loc[mask, "term_sort"]
    running = pd.Series(
        [
            any(
                not (end_by_code.get(code, pd.NaT) < today)
                for code in _credit_exclusion_terms(term, persistence_type)
            )
            for term in terms
        ],
        index=terms.index,
        dtype=bool,
    )
    out = df.copy()
    out.loc[mask, "is_provisional"] = out.loc[mask, "is_provisional"] | running
    return out


def _credit_exclusion_terms(term_sort: int, persistence_type: str) -> list[str]:
    """Credit terms whose enrollment decides who the excluded series drops.

    Mirrors the MV's ``credit_spring_term`` / ``credit_next_fall_term``: the
    cohort's credit fall + 10 and + 100. Fall 2025 (mis 257, credit fall
    202510) -> 202520 for Fall → Spring, plus 202610 for Fall → Next Fall,
    which excludes credit enrollment in either term.
    """
    credit_fall = (2000 + int(term_sort) // 10) * 100 + 10
    spring = str(credit_fall + 10)
    if persistence_type == "Fall → Spring":
        return [spring]
    return [spring, str(credit_fall + 100)]


# Banner term dates are California academic-calendar dates, but the app runs on
# Streamlit Cloud, whose containers are UTC. Reading the ambient clock would
# roll `today` over around 5pm Pacific and drop a term's provisional flag hours
# before its own end date is over locally — contradicting the rule the flag
# implements ("provisional through its end date inclusive").
_APP_TZ = "America/Los_Angeles"


def _today_pacific() -> pd.Timestamp:
    """Today's date in NOCCCD's timezone, as a naive midnight Timestamp.

    Naive so it compares directly against `stvterm`'s naive DATE values.
    """
    return pd.Timestamp.now(tz=_APP_TZ).normalize().tz_localize(None)


def _load_term_calendar() -> tuple[pd.DataFrame | None, str | None]:
    """``(calendar, error)`` — never raises.

    The calendar is a *caveat* source, not a data source: the persistence rates
    do not depend on it. If its extract has never been published — a deploy
    that lands before `python -m src.pipeline.run term_calendar` — the tab
    should still render its numbers rather than die on a raw traceback, which
    is what an uncaught FileNotFoundError from `download_hyper` would do.
    """
    try:
        return fetch_term_calendar(), None
    except Exception as exc:  # noqa: BLE001 - surfaced to the user verbatim
        if is_transient_download_error(exc):
            return None, TABLEAU_RETRY_MESSAGE
        return None, f"{type(exc).__name__}: {exc}"


def _views_for_mode(
    df_types: pd.DataFrame,
    df_overall: pd.DataFrame,
    persistence_type: str,
    calendar: pd.DataFrame | None,
    today: pd.Timestamp,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Drop incomplete cohorts and flag provisional ones, for one mode.

    Shared by the on-screen charts and the sidebar PDF so the two exported
    views of the same cohort cannot disagree — they previously ran this
    sequence separately, ~80 lines apart under different local names.

    ``calendar=None`` (the extract is unavailable) yields no flags rather than
    an error: the rates are still correct and worth showing, only the caveat is
    missing, and the caller reports why.
    """
    opts = RATE_OPTIONS[persistence_type]
    types, overall = _drop_incomplete(df_types, df_overall, opts["headcount_col"])
    if calendar is not None and not overall.empty:
        overall = _attach_completeness(
            overall, calendar, opts["term_code_col"], today,
        )
        overall = _attach_credit_completeness(
            overall, calendar, persistence_type, today,
        )
    return types, overall


def _calendar_gaps(df_overall: pd.DataFrame, term_code_col: str) -> list[str]:
    """Follow-up term codes with no calendar row, for the caveat text.

    A null code (the MV emitted NULL) is reported as ``"(missing)"`` rather
    than the bare ``"nan"`` a raw cast would produce.
    """
    if "has_calendar" not in df_overall.columns:
        return []
    codes = df_overall.loc[~df_overall["has_calendar"], term_code_col]
    return sorted({
        "(missing)" if pd.isna(c) else str(c) for c in codes
    })


# A point can be held out of the fit for two different reasons, and saying
# "provisional" for both overclaims. A term we checked and know is still
# enrolling WILL rise; a term with no calendar row was never checked at all and
# may already be final. Since `is_provisional` became load-bearing for the
# regression, that difference decides whether a dropped point is a partial
# count or a real observation we could not confirm.
_FLAG_RUNNING = "provisional"
_FLAG_UNVERIFIED = "unverified"


def _flag_text(row) -> str:
    """Chart annotation for a held-out point, by *why* it is held out."""
    has_cal = getattr(row, "has_calendar", True)
    return _FLAG_RUNNING if has_cal is not False else _FLAG_UNVERIFIED


def _last_completed(dfo: pd.DataFrame) -> pd.Series:
    """The newest non-provisional row, or the newest row if all are flagged.

    Used to anchor the projection segment. Falls back to the last row rather
    than returning nothing: with no completed cohort there is no projection to
    anchor anyway, and a caller that still draws one gets the old behaviour
    instead of an exception.
    """
    if "is_provisional" in dfo.columns:
        # `.eq(False)` rather than `~flag`: the matplotlib caller's frame is
        # reindexed onto the full term axis and can carry all-NaN rows for a
        # term this campus has no data in. Only an explicit False counts as
        # completed, so an unknown row can never become the anchor.
        completed = dfo[dfo["is_provisional"].eq(False)]
        if not completed.empty:
            return completed.iloc[-1]
    return dfo.iloc[-1]


def _provisional_by_campus(df_overall: pd.DataFrame) -> dict[str, list[str]]:
    """``{campus: [term_short, ...]}`` for points still mid-flight."""
    if "is_provisional" not in df_overall.columns:
        return {}
    prov = df_overall[df_overall["is_provisional"]]
    return {
        str(campus): grp.sort_values("term_sort")["term_short"].tolist()
        for campus, grp in prov.groupby("campus")
    }


# ---------------------------------------------------------------------------
# Projection helpers
# ---------------------------------------------------------------------------

def _compute_next_term(df: pd.DataFrame) -> tuple[str, int]:
    """Return (term_short, term_sort) for the next projected fall term."""
    next_sort = int(df["term_sort"].max()) + 10
    return _term_label(next_sort), next_sort


def _project_rate(
    terms: list[int], rates: list[float], method: str, target_term: int,
) -> tuple[float | None, float | None]:
    """Project ``target_term``'s rate. Returns (projected_rate, r_squared|None).

    ``terms`` are ``term_sort`` values — MIS term ids, +10 per academic year —
    and they, not list position, carry the x axis. The distinction only shows
    up when the sidebar selection has gaps, which it may: the multiselect
    permits any subset.

    Fitting on position makes the slope per *selection step* instead of per
    year, and extrapolating at ``len(rates)`` aims one selection step past the
    last point while the label from `_compute_next_term` says one year.
    Measured on the even-year selection (NOCE Fall → Spring, fitting Fall
    2020/2022/2024 at 79.11/65.80/64.66 — the live rates, quoted to enough
    precision to reproduce): the trend is -3.6 pp/yr, so Fall 2025 is 59.0%
    — but the chart read **55.4% under a "Fall 2025" label**, which is that
    same line's *Fall 2026* value, one 2-year step out. Dividing by 10
    is cosmetic to the fit (any affine x gives the same prediction) but keeps
    the slope readable as points per year.
    """
    if len(terms) != len(rates):
        raise ValueError(
            f"terms and rates must align: {len(terms)} vs {len(rates)}")

    # Sorted here rather than relying on the caller so "the last 3" below
    # means the 3 most recent terms no matter how the frame arrived.
    valid = sorted(
        ((t, r) for t, r in zip(terms, rates) if pd.notna(r)),
        key=lambda pair: pair[0],
    )

    if method == "Linear Regression":
        if len({t for t, _ in valid}) < 2:
            # Fewer than 2 *distinct* terms: no line to fit. Counting rows
            # instead would let a degenerate x through to polyfit, which
            # returns garbage rather than raising.
            return None, None
        base = valid[0][0]
        x = np.array([(t - base) / 10 for t, _ in valid], dtype=float)
        y = np.array([r for _, r in valid])
        coeffs = np.polyfit(x, y, 1)
        projected = float(np.polyval(coeffs, (target_term - base) / 10))
        # R² through two points is 1.0 by construction — a line always fits
        # two points perfectly, so the number would say nothing about the
        # trend while looking like strong evidence. Report it only where it
        # can discriminate. (Measured at n=5: Fullerton 0.89 vs NOCE 0.02.)
        r_sq = None
        if len(valid) >= 3:
            y_pred = np.polyval(coeffs, x)
            ss_res = float(np.sum((y - y_pred) ** 2))
            ss_tot = float(np.sum((y - np.mean(y)) ** 2))
            r_sq = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
        return float(np.clip(projected, 0, 1)), r_sq

    # Weighted Moving Average. Term spacing does not enter here — the method
    # is defined as the last 3 completed cohorts, whatever years those are —
    # so a gapped selection changes which points are averaged but never how.
    if len(valid) < 3:
        return None, None
    last3 = [r for _, r in valid[-3:]]
    projected = float(np.average(last3, weights=[1, 2, 3]))
    return float(np.clip(projected, 0, 1)), None


def _fmt_r_squared(value) -> str:
    """R² for display. ``None`` when fewer than 3 completed cohorts were fit."""
    return "n/a (<3 terms)" if value is None or pd.isna(value) else f"{value:.3f}"


def _compute_projections(
    df: pd.DataFrame,
    rate_col: str,
    group_cols: list[str],
    method: str,
) -> pd.DataFrame:
    """Compute one projected row per group, fitting only completed cohorts.

    A provisional cohort's rate is a partial count — its follow-up term is
    still enrolling — so feeding it to the fit projects a decline that is an
    artifact of the calendar, not the students. Measured on the 2020–2025
    history: including the one provisional point moved Fullerton's forecast
    from 53.9% to 47.1% and collapsed its R² from 0.89 to 0.20, turning a
    genuine trend into noise.

    Provisional rates are masked to NaN rather than dropped so the rate list
    stays aligned with the term list row for row; `_project_rate` skips them.
    Which points are excluded can no longer move the line or the horizon —
    the x axis comes from ``term_sort`` and the target term is passed in
    explicitly. Both used to be positional (x from ``enumerate``, target from
    ``len(rates)``), and masking was load-bearing for that reason.

    **No ``is_provisional`` column means no projection at all.** That column is
    absent only when the term calendar could not be loaded, i.e. when we cannot
    tell which cohorts are partial — and fitting through possibly-partial data
    is the exact defect this function exists to avoid. Treating its absence as
    "nothing is provisional" would silently restore the old behaviour while the
    methodology text on screen and in the PDF still claimed completed cohorts
    only. The refusal lives here rather than at the two call sites so it cannot
    be applied to one and missed by the other.
    """
    if "is_provisional" not in df.columns:
        return pd.DataFrame()

    next_label, next_sort = _compute_next_term(df)
    rows: list[dict] = []
    for keys, grp in df.groupby(group_cols, observed=True):
        grp_sorted = grp.sort_values("term_sort")
        rate_series = grp_sorted[rate_col].where(~grp_sorted["is_provisional"])
        proj_val, r_sq = _project_rate(
            grp_sorted["term_sort"].astype(int).tolist(),
            rate_series.tolist(),
            method,
            next_sort,
        )
        if proj_val is None:
            continue
        if not isinstance(keys, tuple):
            keys = (keys,)
        row = dict(zip(group_cols, keys))
        row["term_short"] = next_label
        row["term_sort"] = next_sort
        row[rate_col] = proj_val
        row["_r_squared"] = r_sq
        rows.append(row)
    return pd.DataFrame(rows) if rows else pd.DataFrame()


# ---------------------------------------------------------------------------
# Plotly figures
# ---------------------------------------------------------------------------

def _hover_template(persistence_type: str) -> str:
    """Hover text for one persistence mode.

    The denominator label is per-mode: the two rates divide by different
    counts, so a single hard-coded "Fall P-Count" would print a number that
    does not reproduce the rate shown above it.
    """
    return (
        "<b>%{x}</b><br>"
        "Rate: %{y:.1%}<br>"
        "Persisted: %{customdata[0]:,}<br>"
        f"{RATE_OPTIONS[persistence_type]['p_count_label']}: "
        "%{customdata[1]:,}"
        "<extra>%{fullData.name}</extra>"
    )


def _rate_label(value: float, campus: str) -> str:
    """Point label: one decimal on the two NOCE charts, whole elsewhere."""
    return f"{value:.1%}" if campus in _ONE_DECIMAL_CAMPUSES else f"{value:.0%}"


def _noce_excl_credit_note(persistence_type: str) -> str:
    """What the NOCE-excluding-credit chart leaves out, for one mode.

    Fall → Next Fall also drops spring credit enrollees: the MV widens that
    exclusion the same way it widens the completer rule.
    """
    terms = (
        "the following spring" if persistence_type == "Fall → Spring"
        else "the following spring or the next fall"
    )
    return (
        f"{NOCE_EXCL_CREDIT}: the same NOCE fall cohorts, without students "
        f"enrolled at Cypress or Fullerton in {terms}. They are taken out of "
        "both the cohort and the persisted count."
    )


def _is_dark_theme() -> bool:
    """True when Streamlit reports a dark theme.

    Plotly traces don't honor the app's CSS ``light-dark()``, so the Overall
    line's color is chosen at render time. ``type`` is None until the frontend
    reports it; treat that as light — it corrects on the next rerun.
    """
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def _overall_line_color(dark: bool) -> str:
    return "white" if dark else "black"


def _term_order(df: pd.DataFrame) -> list[str]:
    return (
        df[["term_short", "term_sort"]]
        .drop_duplicates()
        .sort_values("term_sort")["term_short"]
        .tolist()
    )


def _axis_tick(term_id: int, persistence_type: str, sep: str) -> str:
    """Two-line tick: the fall cohort, then the term it persists into.

    ``247`` + ``Fall → Spring`` -> ``Fall 2024`` / ``→Spr 2025``. Both
    follow-ups land in the next calendar year (Fall 2024 → Spring 2025, and
    Fall 2024 → Fall 2025), so only the season differs. The cohort stays on
    the first line and drives the data identity; the second line exists purely
    so a chart pasted into a deck still says which term the rate measures.
    """
    year = 2000 + int(term_id) // 10
    dest = "Spr" if persistence_type == "Fall → Spring" else "Fall"
    return f"Fall {year}{sep}→{dest} {year + 1}"


def _axis_ticks(
    df: pd.DataFrame, persistence_type: str, sep: str,
    extra: tuple[str, int] | None = None,
) -> tuple[list[str], list[str]]:
    """``(tickvals, ticktext)`` for the cohort axis, ``extra`` = projected term."""
    pairs = (
        df[["term_short", "term_sort"]]
        .drop_duplicates()
        .sort_values("term_sort")
    )
    vals = pairs["term_short"].tolist()
    sorts = pairs["term_sort"].tolist()
    if extra is not None and extra[0] not in vals:
        vals.append(extra[0])
        sorts.append(extra[1])
    return vals, [_axis_tick(s, persistence_type, sep) for s in sorts]


def _build_campus_fig(
    df_types: pd.DataFrame, df_overall: pd.DataFrame, campus: str,
    persistence_type: str, projection: pd.DataFrame | None = None,
    overall_color: str = "black",
):
    """One campus chart: a line per student type plus a bold Overall line."""
    opts = RATE_OPTIONS[persistence_type]
    rate_col = opts["rate_col"]
    hover = _hover_template(persistence_type)
    dfc = df_types[df_types["campus"] == campus].copy()
    dfo = df_overall[df_overall["campus"] == campus].sort_values("term_sort")

    fig = px.line(
        dfc,
        x="term_short",
        y=rate_col,
        color="styp_label",
        markers=True,
        title=f"{campus} — {persistence_type}",
        custom_data=[opts["headcount_col"], opts["p_count_col"]],
        category_orders={
            "term_short": _term_order(df_types),
            "styp_label": _styp_order(df_types),
        },
    )
    fig.update_traces(hovertemplate=hover, mode="lines+markers")

    if not dfo.empty:
        # Only the Overall line prints its values — with eight series on one
        # chart, per-point labels on every line collide into noise.
        fig.add_trace(go.Scatter(
            x=dfo["term_short"],
            y=dfo[rate_col],
            mode="lines+markers+text",
            name=OVERALL_LABEL,
            line={"color": overall_color, "width": 3, "dash": "dash"},
            marker={"symbol": "diamond", "size": 9, "color": overall_color},
            text=[
                _rate_label(v, campus) if pd.notna(v) else ""
                for v in dfo[rate_col]
            ],
            textposition="top center",
            customdata=dfo[[opts["headcount_col"], opts["p_count_col"]]].to_numpy(),
            hovertemplate=hover,
        ))

    fig.update_yaxes(range=[0, 1], tickformat=".0%")
    fig.update_layout(
        height=450,
        xaxis_title=None,
        yaxis_title="Persistence Rate",
        legend_title_text="Student Type",
    )

    # Provisional markers come off this campus's own rows, so NOCE can be
    # flagged while the credit colleges are not (their springs end on
    # different calendars). Sits below the marker; the value label is above.
    if "is_provisional" in dfo.columns:
        for row in dfo[dfo["is_provisional"]].itertuples():
            if pd.notna(getattr(row, rate_col)):
                fig.add_annotation(
                    x=row.term_short, y=getattr(row, rate_col),
                    yanchor="top", yshift=-14,
                    text=_flag_text(row), showarrow=False,
                    font={"size": 10, "color": "grey"},
                )

    proj_term: tuple[str, int] | None = None
    if projection is not None and not projection.empty and not dfo.empty:
        proj_row = projection[projection["campus"] == campus]
        if not proj_row.empty:
            # Anchor on the last COMPLETED point, not the last plotted one.
            # The fit excludes provisional cohorts, so drawing the segment from
            # a provisional marker would imply the forecast was projected out
            # of it. The line spans the provisional point instead.
            last = _last_completed(dfo)
            proj_term = (
                proj_row.iloc[0]["term_short"], int(proj_row.iloc[0]["term_sort"])
            )
            fig.add_trace(go.Scatter(
                x=[last["term_short"], proj_row.iloc[0]["term_short"]],
                y=[last[rate_col], proj_row.iloc[0][rate_col]],
                mode="lines+markers+text",
                line={"dash": "dash", "color": "grey"},
                marker={"symbol": "diamond", "size": 10},
                text=["", _rate_label(proj_row.iloc[0][rate_col], campus)],
                textposition="top center",
                showlegend=False,
                hovertemplate="<b>%{x}</b><br>Projected: %{y:.1%}<extra></extra>",
            ))

    # Set ticks last so the projected term gets a label too.
    tickvals, ticktext = _axis_ticks(
        df_overall, persistence_type, "<br>", extra=proj_term,
    )
    fig.update_xaxes(
        tickangle=-45, tickmode="array", tickvals=tickvals, ticktext=ticktext,
    )
    return fig


# ---------------------------------------------------------------------------
# NOCE vs NOCE excluding credit: the difference table
# ---------------------------------------------------------------------------

_NOCE_DIFF_NOTE = (
    "Change = Excl. − NOCE: the students the credit exclusion removes, and "
    "what that does to the rate. The rate change is in percentage points, "
    "taken from the rates as printed, so each row adds up. Both sides come "
    "from the same extract, so the change is the exclusion alone; its NOCE "
    "counts can differ from the NOCE chart by a student or two when the two "
    "extracts were refreshed at different times."
)


def _noce_diff_heading(persistence_type: str) -> str:
    return f"NOCE vs {NOCE_EXCL_CREDIT} — {persistence_type}"


def _pct_shown(rate: float) -> Decimal:
    """*rate* as the difference table prints it: percent to 2 decimals, ties
    rounding half away from zero like Excel's ``0.00%`` (Python's format
    rounds half to even). ``round(…, 9)`` first so float noise cannot move a
    tie."""
    return Decimal(str(round(rate * 100, 9))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP,
    )


def _noce_diff_table(
    df_overall: pd.DataFrame, persistence_type: str,
) -> pd.DataFrame | None:
    """NOCE against NOCE excl. credit, one row per cohort both series have.

    Counts (``p_*`` the mode's P-Count, ``hc_*`` the persisted headcount) and
    rates (``rate_*``) for each side, and each ``*_change`` = excl − NOCE.
    ``rate_change`` is in points and is the *printed* difference, so a row
    always adds up: Fall 2022 → Spring 2023 prints 65.80% and 65.91%, a
    +0.11 change, where the true +0.104 would print +0.10.

    Rows are whatever ``df_overall`` holds — the charts' view on screen and in
    the PDF, every cohort (rates blanked) in Excel. None when either series is
    missing, e.g. the second extract failed to load.
    """
    opts = RATE_OPTIONS[persistence_type]
    source = {
        "p": opts["p_count_col"],
        "hc": opts["headcount_col"],
        "rate": opts["rate_col"],
    }
    keys = ["term_sort", "term_short"]

    def side(campus: str, suffix: str) -> pd.DataFrame:
        rows = df_overall[df_overall["campus"] == campus]
        return rows[keys + list(source.values())].rename(
            columns={col: f"{name}_{suffix}" for name, col in source.items()}
        )

    table = side(CAMP_MAP["3"], "noce").merge(
        side(NOCE_EXCL_CREDIT, "excl"), on=keys, how="inner",
    )
    if table.empty:
        return None
    table["p_change"] = table["p_excl"] - table["p_noce"]
    table["hc_change"] = table["hc_excl"] - table["hc_noce"]
    table["rate_change"] = [
        float(_pct_shown(excl) - _pct_shown(noce))
        if pd.notna(noce) and pd.notna(excl) else float("nan")
        for noce, excl in zip(table["rate_noce"], table["rate_excl"])
    ]

    # Both series point at the same NOCE follow-up terms, so their flags
    # agree; a cohort is flagged if either side is. No columns (the calendar
    # did not load) means no flags, as on the charts.
    both = df_overall[df_overall["campus"].isin([CAMP_MAP["3"], NOCE_EXCL_CREDIT])]
    by_term = both.groupby("term_sort")
    table["is_provisional"] = (
        table["term_sort"].map(by_term["is_provisional"].any()).astype(bool)
        if "is_provisional" in both.columns else False
    )
    table["has_calendar"] = (
        table["term_sort"].map(by_term["has_calendar"].all()).astype(bool)
        if "has_calendar" in both.columns else True
    )
    return table.sort_values("term_sort").reset_index(drop=True)


def _noce_diff_for_mode(
    noce_pair: pd.DataFrame,
    persistence_type: str,
    calendar: pd.DataFrame | None,
    today: pd.Timestamp,
) -> pd.DataFrame | None:
    """The on-screen / PDF difference table: the charts' cohorts and flags,
    applied to the NOCE extract's own pair (`_prepare_noce_pair`)."""
    _, view = _views_for_mode(
        noce_pair, _build_overall(noce_pair), persistence_type, calendar, today,
    )
    return _noce_diff_table(view, persistence_type)


def _fmt_count(value) -> str:
    return "—" if pd.isna(value) else f"{int(value):,}"


def _fmt_pct(value) -> str:
    return "—" if pd.isna(value) else f"{_pct_shown(value):.2f}%"


def _fmt_change(value, decimals: int) -> str:
    """Signed (``-214``, ``+0.24``); a change that prints as zero is ``0``."""
    if pd.isna(value):
        return "—"
    if round(value, decimals) == 0:
        return "0"
    return f"{value:+,.{decimals}f}"


def _noce_diff_cells(table: pd.DataFrame, persistence_type: str) -> list[list[str]]:
    """Cell text per row, shared by the HTML table and the PDF page."""
    rows = []
    terms = table["term_sort"].astype(int).tolist()
    for term, row in zip(terms, table.itertuples()):
        cohort = _axis_tick(term, persistence_type, " ")
        if row.is_provisional:
            cohort += f" ({_flag_text(row)})"
        rows.append([
            cohort,
            _fmt_count(row.p_noce), _fmt_count(row.p_excl),
            _fmt_change(row.p_change, 0),
            _fmt_count(row.hc_noce), _fmt_count(row.hc_excl),
            _fmt_change(row.hc_change, 0),
            _fmt_pct(row.rate_noce), _fmt_pct(row.rate_excl),
            _fmt_change(row.rate_change, 2),
        ])
    return rows


def _noce_diff_groups(persistence_type: str) -> list[str]:
    """The three column groups: the mode's P-Count, persisted, rate."""
    return [RATE_OPTIONS[persistence_type]["p_count_label"], "Persisted", "Rate"]


_NOCE_DIFF_SUBHEADS = ("NOCE", "Excl.", "Change")

_DIFF_TH = "padding:6px 10px; border-bottom:2px solid #555; text-align:{align};"
_DIFF_TD = "padding:4px 10px; border-bottom:1px solid #888; text-align:{align};"
# Each group's first column carries a rule so the three groups read apart.
_DIFF_GROUP_EDGE = " border-left:1px solid #888;"


def _noce_diff_html(table: pd.DataFrame, persistence_type: str) -> str:
    """The difference table as HTML for ``st.markdown``: a grouped header
    (P-Count / Persisted / Rate, each NOCE · Excl. · Change) that
    ``st.dataframe`` cannot draw."""
    out = [
        '<table style="border-collapse:collapse; font-size:13px;">',
        "<thead><tr>",
        f"<th rowspan='2' style='{_DIFF_TH.format(align='left')}'>Fall Cohort</th>",
    ]
    for group in _noce_diff_groups(persistence_type):
        style = _DIFF_TH.format(align="center").replace("2px", "1px")
        out.append(
            f"<th colspan='3' style='{style}{_DIFF_GROUP_EDGE}'>{group}</th>"
        )
    out.append("</tr><tr>")
    for g in range(3):
        for i, sub in enumerate(_NOCE_DIFF_SUBHEADS):
            label = "Change (pts)" if g == 2 and sub == "Change" else sub
            edge = _DIFF_GROUP_EDGE if i == 0 else ""
            out.append(
                f"<th style='{_DIFF_TH.format(align='right')}{edge}'>{label}</th>"
            )
    out.append("</tr></thead><tbody>")
    for cells in _noce_diff_cells(table, persistence_type):
        tds = [f"<td style='{_DIFF_TD.format(align='left')}'>{cells[0]}</td>"]
        for i, text in enumerate(cells[1:]):
            edge = _DIFF_GROUP_EDGE if i % 3 == 0 else ""
            tds.append(
                f"<td style='{_DIFF_TD.format(align='right')}{edge}'>{text}</td>"
            )
        out.append("<tr>" + "".join(tds) + "</tr>")
    out.append("</tbody></table>")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Excel export (underlying chart data)
# ---------------------------------------------------------------------------

# Each rate sits next to the P-Count it actually divides by. The two counts are
# both fall-cohort counts but are not interchangeable — the next-fall one also
# removes the following spring's completers — so neither is labelled with a bare
# "Fall P-Count" that would invite reconciling a rate against the wrong column.
_EXCEL_COLS = {
    "campus": "Campus",
    "term_short": "Term",
    "styp_label": "Student Type",
    "curr_fall_p_count": "Fall P-Count (→Spring)",
    "next_fall_p_denominator": "Fall P-Count (→Next Fall)",
    "spring_total_headcount": "Spring Headcount",
    "next_fall_total_headcount": "Next Fall Headcount",
    "spring_persistence_rate": "Fall → Spring Rate",
    "next_fall_persistence_rate": "Fall → Next Fall Rate",
}
_EXCEL_ORDER = [
    "Campus", "Term", "Student Type",
    "Fall P-Count (→Spring)", "Spring Headcount", "Fall → Spring Rate",
    "Fall P-Count (→Next Fall)", "Next Fall Headcount", "Fall → Next Fall Rate",
]
_EXCEL_PERCENTS = ("Fall → Spring Rate", "Fall → Next Fall Rate")
_EXCEL_INTEGERS = (
    "Fall P-Count (→Spring)", "Fall P-Count (→Next Fall)",
    "Spring Headcount", "Next Fall Headcount",
)


def _blank_incomplete_rates(
    df: pd.DataFrame, df_overall: pd.DataFrame,
) -> pd.DataFrame:
    """Blank rates whose follow-up term hasn't happened yet.

    The charts drop those cohorts outright, but the workbook holds both rate
    columns side by side and its fall counts are real, so the row stays and
    only the meaningless rate is emptied — a blank cell rather than a 0% that
    reads as "nobody persisted". Emptiness is judged per campus/term from the
    summed headcount, so a student type that genuinely hit zero keeps its 0%.
    """
    out = df.copy()
    for rate_col, hc_col in (
        ("spring_persistence_rate", "spring_total_headcount"),
        ("next_fall_persistence_rate", "next_fall_total_headcount"),
    ):
        empty = df_overall.loc[df_overall[hc_col] == 0, ["campus", "term_sort"]]
        if empty.empty:
            continue
        keys = set(zip(empty["campus"], empty["term_sort"]))
        mask = [
            (campus, term) in keys
            for campus, term in zip(out["campus"], out["term_sort"])
        ]
        out.loc[mask, rate_col] = float("nan")
    return out


def _build_excel_sections(
    df_types: pd.DataFrame, df_overall: pd.DataFrame,
    noce_pair: pd.DataFrame | None = None,
) -> list[ExcelSection]:
    """Overall rates, the same by student type, then NOCE vs NOCE excl.
    credit per rate (from ``noce_pair``, when the NOCE extract loaded)."""
    overall = _blank_incomplete_rates(df_overall, df_overall).sort_values(
        ["campus", "term_sort"]
    ).rename(columns=_EXCEL_COLS)[
        [col for col in _EXCEL_ORDER if col != "Student Type"]
    ]

    by_type = _blank_incomplete_rates(df_types, df_overall).sort_values(
        ["campus", "term_sort", "styp_label"]
    ).rename(columns=_EXCEL_COLS)[_EXCEL_ORDER]

    sections = [
        ExcelSection(
            "Persistence Rates (All Students)",
            overall,
            percent_cols=_EXCEL_PERCENTS,
            integer_cols=_EXCEL_INTEGERS,
        ),
        ExcelSection(
            "Persistence Rates by Student Type",
            by_type,
            percent_cols=_EXCEL_PERCENTS,
            integer_cols=_EXCEL_INTEGERS,
        ),
    ]
    # Both rates, whatever the tab's radio says — like the sections above.
    if noce_pair is not None:
        pair_overall = _build_overall(noce_pair)
        for persistence_type in RATE_OPTIONS:
            diff = _noce_diff_excel_section(pair_overall, persistence_type)
            if diff is not None:
                sections.append(diff)
    return sections


def _noce_diff_excel_section(
    df_overall: pd.DataFrame, persistence_type: str,
) -> ExcelSection | None:
    """The difference table for one rate, every cohort in the selection.

    As in the sections above, a cohort with no follow-up yet keeps its counts
    and leaves its rates blank. Rates are stored unrounded and shown to two
    decimals; the rate change holds the printed difference, like the tab.
    """
    table = _noce_diff_table(
        _blank_incomplete_rates(df_overall, df_overall), persistence_type,
    )
    if table is None:
        return None
    opts = RATE_OPTIONS[persistence_type]
    names = {
        "p": _EXCEL_COLS[opts["p_count_col"]],
        "hc": _EXCEL_COLS[opts["headcount_col"]],
        "rate": _EXCEL_COLS[opts["rate_col"]],
    }
    cols = {"term_short": "Fall Cohort"}
    for key, name in names.items():
        cols[f"{key}_noce"] = f"{name}: NOCE"
        cols[f"{key}_excl"] = f"{name}: Excl. Credit"
        cols[f"{key}_change"] = f"{name}: Change" + (" (pts)" if key == "rate" else "")
    formats = {
        cols["rate_noce"]: "0.00%",
        cols["rate_excl"]: "0.00%",
        cols["rate_change"]: "+0.00;-0.00;0",
        cols["p_change"]: "+#,##0;-#,##0;0",
        cols["hc_change"]: "+#,##0;-#,##0;0",
    }
    return ExcelSection(
        f"NOCE vs {NOCE_EXCL_CREDIT}: {persistence_type}",
        table.rename(columns=cols)[list(cols.values())],
        integer_cols=tuple(cols[k] for k in ("p_noce", "p_excl", "hc_noce", "hc_excl")),
        num_formats=formats,
    )


def _generate_excel(
    df_types: pd.DataFrame, df_overall: pd.DataFrame,
    noce_pair: pd.DataFrame | None = None,
) -> bytes:
    return sections_to_excel_bytes(
        _build_excel_sections(df_types, df_overall, noce_pair),
        title="KPI - Persistence - Chart Table Data",
    )


# ---------------------------------------------------------------------------
# PDF export (matplotlib)
# ---------------------------------------------------------------------------

# Lowest y the methodology page's body text may reach. Below this sit the
# caveat block (~0.02) and, for Linear Regression, the R² table (~0.21 with
# four charts) — which must still clear the footer at 0.02.
_METHOD_TEXT_FLOOR = 0.30

_PDF_FOOTER_LEFT = "https://nocccd.streamlit.app/"
_PDF_FOOTER_RIGHT = "Author: Jihoon Ahn  jahn@nocccd.edu"


def _add_pdf_footer(fig):
    fig.text(0.06, 0.02, _PDF_FOOTER_LEFT, fontsize=7, color="grey", ha="left")
    fig.text(0.94, 0.02, _PDF_FOOTER_RIGHT, fontsize=7, color="grey", ha="right")


def _mpl_line_chart(
    ax, df_types: pd.DataFrame, df_overall: pd.DataFrame, rate_col: str,
    campus: str, title: str, persistence_type: str,
    proj_rate: float | None = None, proj_label: str | None = None,
    proj_sort: int | None = None,
):
    """Draw the multi-line persistence chart for one campus on an Axes."""
    terms = _term_order(df_overall)
    dfc = df_types[df_types["campus"] == campus]

    for styp in _styp_order(df_types):
        sub = (
            dfc[dfc["styp_label"] == styp]
            .set_index("term_short")
            .reindex(terms)
        )
        ax.plot(terms, sub[rate_col], marker="o", linewidth=1.5, label=styp)

    dfo = (
        df_overall[df_overall["campus"] == campus]
        .set_index("term_short")
        .reindex(terms)
    )
    rates = dfo[rate_col].tolist()
    ax.plot(terms, rates, marker="D", markersize=7, linewidth=2.5,
            linestyle="--", color="black", label=OVERALL_LABEL)
    # Values are printed for the Overall line only — eight sets of point
    # labels would overlap into noise.
    for i, r in enumerate(rates):
        if pd.notna(r):
            ax.annotate(_rate_label(r, campus), (i, r),
                        textcoords="offset points",
                        xytext=(0, 10), ha="center", fontsize=8,
                        fontweight="bold")

    # `dfo` is already reindexed onto `terms`, so the flag lines up positionally
    # with `rates`. Per campus, matching the Plotly chart.
    if "is_provisional" in dfo.columns:
        for i, (row, r) in enumerate(zip(dfo.itertuples(), rates)):
            if getattr(row, "is_provisional", None) is True and pd.notna(r):
                ax.annotate(
                    _flag_text(row), (i, r), textcoords="offset points",
                    xytext=(0, -16), ha="center", fontsize=7, color="grey",
                )

    proj_term: tuple[str, int] | None = None
    if proj_rate is not None and proj_label is not None and terms:
        # Anchor on the last COMPLETED point, matching the Plotly chart: the
        # fit excludes provisional cohorts, so starting the segment at one
        # would imply the forecast came out of it. Shares `_last_completed`
        # rather than restating the rule — two hand-rolled copies would be
        # free to drift, and the screen and the PDF would then anchor the same
        # data on different terms. `dfo` is indexed by term_short here.
        anchor_label = str(_last_completed(dfo).name)
        anchor = (
            terms.index(anchor_label) if anchor_label in terms else len(terms) - 1
        )
        ax.plot(
            [terms[anchor], proj_label],
            [rates[anchor], proj_rate],
            marker="D", markersize=8, linewidth=2,
            linestyle="--", color="grey",
        )
        ax.annotate(
            _rate_label(proj_rate, campus), (len(terms), proj_rate),
            textcoords="offset points", xytext=(0, 10),
            ha="center", fontsize=8, color="grey",
        )
        if proj_sort is not None:
            proj_term = (proj_label, proj_sort)

    tickvals, ticktext = _axis_ticks(
        df_overall, persistence_type, "\n", extra=proj_term,
    )
    ax.set_xticks(range(len(tickvals)))
    ax.set_xticklabels(ticktext)

    ax.set_ylim(0, 1)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0%}"))
    ax.set_ylabel("Persistence Rate")
    ax.set_title(title, fontsize=10, fontweight="bold")
    ax.legend(fontsize=8, loc="best", title="Student Type", ncol=2)
    ax.tick_params(axis="x", rotation=45)
    ax.grid(axis="y", alpha=0.3)


def _noce_diff_page(
    table: pd.DataFrame, persistence_type: str, page_w: float, page_h: float,
):
    """The difference table on its own page, cells shared with the tab.

    ``ax.table`` has no merged cells, so the group labels (P-Count /
    Persisted / Rate) are drawn above it, each over its three columns.
    """
    fig = plt.figure(figsize=(page_w, page_h))
    fig.text(0.50, 0.97, "KPI - Persistence",
             fontsize=16, fontweight="bold", ha="center")
    fig.suptitle(_noce_diff_heading(persistence_type),
                 fontsize=14, fontweight="bold", y=0.93)

    cells = _noce_diff_cells(table, persistence_type)
    headers = ["Fall Cohort"] + [
        "Change\n(pts)" if g == 2 and sub == "Change" else sub
        for g in range(3) for sub in _NOCE_DIFF_SUBHEADS
    ]
    widths = [0.28] + [0.72 / 9] * 9
    left, width, top, row_h = 0.06, 0.88, 0.80, 0.045
    height = row_h * (len(cells) + 1)
    ax = fig.add_axes((left, top - height, width, height))
    ax.axis("off")
    tbl = ax.table(cellText=cells, colLabels=headers, colWidths=widths,
                   cellLoc="right", bbox=Bbox.from_bounds(0, 0, 1, 1))
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(9)
    for (r, c), cell in tbl.get_celld().items():
        cell.set_edgecolor("#888888")
        if c == 0:
            cell.get_text().set_horizontalalignment("left")
            cell.PAD = 0.02
        if r == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor("#D9EAF7")

    # Group labels over columns 1-3, 4-6, 7-9.
    edges = np.cumsum([0.0, *widths])
    for g, label in enumerate(_noce_diff_groups(persistence_type)):
        x0 = left + width * edges[1 + 3 * g]
        x1 = left + width * edges[4 + 3 * g]
        fig.text((x0 + x1) / 2, top + 0.012, label, fontsize=9,
                 fontweight="bold", ha="center", va="bottom")
        fig.add_artist(Line2D([x0 + 0.004, x1 - 0.004], [top + 0.008] * 2,
                              color="#555555", linewidth=0.8))

    note_y = top - height - 0.04
    for text in (_NOCE_DIFF_NOTE, _noce_excl_credit_note(persistence_type)):
        fig.text(left, note_y, textwrap.fill(text, width=150),
                 fontsize=8, color="grey", va="top")
        note_y -= 0.045
    _add_pdf_footer(fig)
    return fig


def _generate_pdf(
    df_types: pd.DataFrame,
    df_overall: pd.DataFrame,
    persistence_type: str,
    proj_overall: pd.DataFrame | None = None,
    proj_method: str | None = None,
    noce_diff: pd.DataFrame | None = None,
) -> bytes:
    matplotlib.rcParams.update({
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "text.color": "black",
        "savefig.facecolor": "white",
    })

    opts = RATE_OPTIONS[persistence_type]
    rate_col = opts["rate_col"]
    PAGE_W, PAGE_H = 11.0, 8.5

    # Extract projection value for a campus
    def _get_proj(proj_df, campus_val):
        if proj_df is None or proj_df.empty:
            return None, None, None
        row = proj_df[proj_df["campus"] == campus_val]
        if row.empty:
            return None, None, None
        return (
            row.iloc[0][rate_col],
            row.iloc[0]["term_short"],
            int(row.iloc[0]["term_sort"]),
        )

    buf = io.BytesIO()
    with PdfPages(buf) as pdf:
        # One page per campus: a line per student type plus Overall
        for campus in CAMPUSES:
            dfc_overall = df_overall[df_overall["campus"] == campus]
            if dfc_overall.empty:
                continue

            p_rate, p_label, p_sort = _get_proj(proj_overall, campus)

            fig, ax = plt.subplots(figsize=(PAGE_W, PAGE_H))
            fig.text(0.50, 0.97, "KPI - Persistence",
                     fontsize=16, fontweight="bold", ha="center")
            fig.suptitle(f"{campus} — {persistence_type}",
                         fontsize=14, fontweight="bold", y=0.93)
            fig.subplots_adjust(left=0.10, right=0.92, top=0.88, bottom=0.22)
            _mpl_line_chart(ax, df_types, dfc_overall, rate_col, campus, "",
                            persistence_type,
                            proj_rate=p_rate, proj_label=p_label,
                            proj_sort=p_sort)
            # Footnote names this campus's own provisional cohorts — a PDF page
            # is per campus, and the tracks can differ. Gap rows get their own
            # wording: for those we only know the term is *untested*, not that
            # it is still running, and the PDF has no caption to correct an
            # over-confident claim the way the on-screen view does.
            prov_terms = _provisional_by_campus(dfc_overall).get(campus, [])
            if prov_terms:
                gaps = _calendar_gaps(dfc_overall, opts["term_code_col"])
                label = _FLAG_UNVERIFIED if gaps else _FLAG_RUNNING
                note = (
                    f"{', '.join(prov_terms)} "
                    f"{'is' if len(prov_terms) == 1 else 'are'} {label} — "
                )
                note += (
                    f"term {', '.join(gaps)} is not in the term calendar, so "
                    "this rate could not be checked and may already be final. "
                    "It is held out of the projection for that reason."
                    if gaps else
                    f"{RATE_OPTIONS[persistence_type]['follow_up']} has not "
                    "ended, so the rate will rise. It is held out of the "
                    "projection."
                )
                fig.text(0.10, 0.06, note, fontsize=8, color="grey")
            if campus == NOCE_EXCL_CREDIT:
                # The page has no tab caption beside it, so it says itself
                # who is left out. Wrapped: one line runs off the page.
                fig.text(0.10, 0.112,
                         textwrap.fill(_noce_excl_credit_note(persistence_type),
                                       width=140),
                         fontsize=8, color="grey", va="top")
            _add_pdf_footer(fig)
            pdf.savefig(fig)
            plt.close(fig)

        # NOCE vs NOCE excl. credit, after the two NOCE pages
        if noce_diff is not None:
            fig = _noce_diff_page(noce_diff, persistence_type, PAGE_W, PAGE_H)
            pdf.savefig(fig)
            plt.close(fig)

        # Methodology page (only when projections are active)
        if proj_method and proj_overall is not None:
            fig = plt.figure(figsize=(PAGE_W, PAGE_H))
            fig.text(0.50, 0.95, "Projection Methodology",
                     fontsize=16, fontweight="bold", ha="center")

            y = 0.85
            if proj_method == "Linear Regression":
                lines = [
                    "Method: Linear Regression",
                    "",
                    "A straight line (y = mx + b) is fit through the",
                    "COMPLETED historical points using least-squares",
                    "regression. The projected value is the extrapolated",
                    "point for the next fall term.",
                    "",
                    "Cohorts marked provisional or unverified are EXCLUDED",
                    "from the fit. A provisional cohort's follow-up term is",
                    "still enrolling, so its rate is a partial count and",
                    "including one projects a decline that reflects the",
                    "calendar rather than the students. An unverified",
                    "cohort's follow-up term is missing from the term",
                    "calendar, so it could not be checked at all and may",
                    "already be final.",
                    "",
                    "R² (goodness of fit) indicates how well the linear",
                    "model fits the historical data. Values closer to 1.0",
                    "mean a stronger linear trend; values near 0 suggest no",
                    "clear trend and the projection should be treated with",
                    "caution. It is reported only when at least 3 completed",
                    "terms were fit — a line matches 2 points perfectly, so",
                    "R² below that says nothing.",
                ]
            else:
                lines = [
                    "Method: Weighted Moving Average",
                    "",
                    "The last 3 COMPLETED data points are averaged with",
                    "increasing weights (1×, 2×, 3×), giving the most recent",
                    "year triple the influence of the oldest year in the",
                    "window. This method responds quickly to recent changes",
                    "without assuming a long-term trend.",
                    "",
                    "Cohorts marked provisional or unverified are excluded.",
                    "A provisional cohort's follow-up term is still",
                    "enrolling, so its rate is a partial count that will",
                    "rise. An unverified cohort's follow-up term is missing",
                    "from the term calendar, so it could not be checked at",
                    "all and may already be final.",
                ]

            # The advance is derived from the line count rather than fixed, so
            # the block always lands at `_METHOD_TEXT_FLOOR` and leaves room
            # for the caveat and the R² table below it. With a fixed 0.03 a
            # copy edit silently pushed content off the page bottom — adding
            # four lines to the Linear Regression text put the R² table at
            # y=0.000, under the footer. Capped at 0.03 so short text keeps
            # its original spacing rather than stretching to fill.
            span = 0.85 - _METHOD_TEXT_FLOOR
            weighted = sum(0.5 if line == "" else 1.0 for line in lines)
            step = min(0.03, span / weighted) if weighted else 0.03
            for line in lines:
                if line == "":
                    y -= step / 2
                    continue
                weight = "bold" if line.startswith("Method:") else "normal"
                fig.text(0.10, y, line, fontsize=11, fontweight=weight,
                         va="top")
                y -= step

            y -= 0.02
            fig.text(0.10, y,
                     "Projections are estimates based on historical patterns "
                     "and should be interpreted with caution.\n"
                     "Projected values are clipped to the 0–100% range.",
                     fontsize=9, color="grey", va="top")

            # R² table for linear regression
            if proj_method == "Linear Regression":
                r_sq_data: list[tuple[str, str]] = []
                if "_r_squared" in proj_overall.columns:
                    for campus in CAMPUSES:
                        row = proj_overall[proj_overall["campus"] == campus]
                        if not row.empty:
                            r_sq_data.append(
                                (campus, _fmt_r_squared(row.iloc[0]["_r_squared"])))

                if r_sq_data:
                    y -= 0.05
                    fig.text(0.10, y, "R² by Campus", fontsize=12,
                             fontweight="bold", va="top")
                    y -= 0.035
                    col_w = [0.30, 0.10]
                    # Header
                    fig.text(0.10, y, "Campus", fontsize=10,
                             fontweight="bold", va="top")
                    fig.text(0.10 + col_w[0], y, "R²", fontsize=10,
                             fontweight="bold", va="top")
                    y -= 0.025
                    for grp, rsq in r_sq_data:
                        fig.text(0.10, y, grp, fontsize=10, va="top")
                        fig.text(0.10 + col_w[0], y, rsq, fontsize=10,
                                 va="top")
                        y -= 0.025

            _add_pdf_footer(fig)
            pdf.savefig(fig)
            plt.close(fig)

    return buf.getvalue()


# ---------------------------------------------------------------------------
# Streamlit render
# ---------------------------------------------------------------------------

def render():
    st.header("KPI - Persistence")

    # Bound unconditionally, before any branch that uses them. They were
    # previously assigned inside the sidebar-PDF block and read ~90 lines later
    # in the chart block; the two guards happened to be complementary, so it
    # worked, but nothing enforced that and pyright cannot catch it here
    # (`typeCheckingMode: "basic"` leaves reportPossiblyUnbound off).
    today = _today_pacific()
    calendar, calendar_error = _load_term_calendar()

    # --- Sidebar controls ---
    selected_terms = st.sidebar.multiselect(
        "MIS Term IDs",
        options=_DEFAULT_TERMS,
        default=_DEFAULT_TERMS,
        key="pbs_term_ids",
    )
    query_btn = st.sidebar.button("Query", key="pbs_query_btn")

    show_projection = st.sidebar.checkbox(
        "Show Projection", value=False, key="pbs_show_proj",
    )
    proj_method = None
    if show_projection:
        proj_method = st.sidebar.radio(
            "Projection Method",
            ["Linear Regression", "Weighted Moving Average"],
            key="pbs_proj_method",
        )

    if query_btn:
        if not selected_terms:
            st.warning("Select at least one term.")
            return
        terms = tuple(sorted(selected_terms))
        fetch_kpi_persistence.clear()
        df = fetch_kpi_persistence(terms)
        if df.empty:
            st.warning("No data returned for the selected terms.")
            return
        missing = _REQUIRED_COLS.difference(df.columns)
        if missing:
            st.error(
                "The persistence extract is missing "
                f"`{'`, `'.join(sorted(missing))}` — it predates the "
                "`dwh.mv_persistence_by_styp` rebuild. Refresh the MV, then "
                "run `python -m src.pipeline.run kpi_persistence`."
            )
            return
        df_prepared = _prepare_data(df)
        # Same Query, same terms: the NOCE-excluding-credit series joins the
        # frame as a fourth campus, and the pair (both NOCE series from that
        # one extract) feeds the difference table. If it fails, the other
        # charts still show.
        fetch_kpi_persistence_noce.clear()
        noce_pair, excl_error = _load_noce_extract(terms)
        if noce_pair is not None:
            excl = noce_pair[noce_pair["campus"] == NOCE_EXCL_CREDIT]
            df_prepared = pd.concat([df_prepared, excl], ignore_index=True)
        st.session_state["pbs_noce_pair"] = noce_pair
        st.session_state["pbs_noce_excl_error"] = excl_error
        st.session_state["pbs_df_types"] = df_prepared
        st.session_state["pbs_df_overall"] = _build_overall(df_prepared)
        clear_pdf_cache("pbs")
        clear_excel_cache("pbs")

    # --- PDF download in sidebar (after query block) ---
    if "pbs_df_overall" in st.session_state:
        ptype_val = st.session_state.get("pbs_ptype", "Fall → Spring")
        noce_pair = st.session_state.get("pbs_noce_pair")

        pdf_types, pdf_overall = _views_for_mode(
            st.session_state["pbs_df_types"],
            st.session_state["pbs_df_overall"],
            ptype_val, calendar, today,
        )

        # Compute projections for PDF (uses current sidebar selections)
        pdf_proj_overall = None
        if show_projection and proj_method and not pdf_overall.empty:
            pdf_proj_overall = _compute_projections(
                pdf_overall, RATE_OPTIONS[ptype_val]["rate_col"],
                ["campus"], proj_method,
            )

        pdf_bytes = cached_pdf_bytes(
            "pbs",
            (
                id(st.session_state["pbs_df_overall"]),
                ptype_val,
                show_projection,
                proj_method,
                # Without the date, a PDF cached before a term ended would keep
                # its stale "provisional" footnote after the flag flipped.
                today,
            ),
            lambda: _generate_pdf(
                pdf_types,
                pdf_overall,
                ptype_val,
                proj_overall=pdf_proj_overall,
                proj_method=proj_method if show_projection else None,
                noce_diff=(
                    None if noce_pair is None else
                    _noce_diff_for_mode(noce_pair, ptype_val, calendar, today)
                ),
            ),
        )
        st.sidebar.download_button(
            "Download PDF",
            data=pdf_bytes,
            file_name="kpi_persistence.pdf",
            mime="application/pdf",
            key="pbs_pdf_btn",
        )
        excel_bytes = cached_excel_bytes(
            "pbs",
            (id(st.session_state["pbs_df_overall"]),),
            lambda: _generate_excel(
                st.session_state["pbs_df_types"],
                st.session_state["pbs_df_overall"],
                noce_pair,
            ),
        )
        st.sidebar.download_button(
            "Download Excel",
            data=excel_bytes,
            file_name="kpi_persistence.xlsx",
            mime=EXCEL_MIME,
            key="pbs_excel_btn",
        )

    if "pbs_df_overall" not in st.session_state:
        st.info("Select Term IDs and press **Query** to load data.")
        return

    # --- Filter: persistence type ---
    persistence_type = st.radio(
        "Persistence Type",
        list(RATE_OPTIONS.keys()),
        key="pbs_ptype",
        horizontal=True,
    )
    opts = RATE_OPTIONS[persistence_type]

    # Cohorts whose follow-up term hasn't happened yet would plot as 0%.
    df_types, df_overall = _views_for_mode(
        st.session_state["pbs_df_types"],
        st.session_state["pbs_df_overall"],
        persistence_type, calendar, today,
    )
    if df_overall.empty:
        st.warning(
            f"No cohort in the selected terms has reached "
            f"{opts['follow_up']} yet."
        )
        return

    denominator_note = (
        "that fall's headcount **minus students who completed a degree that "
        "fall**"
        if persistence_type == "Fall → Spring" else
        "that fall's headcount **minus students who completed a degree that "
        "fall or the following spring** (a completer would not be expected to "
        "re-enroll)"
    )
    st.caption(
        "Each point is a **fall cohort**: *Fall 2024* means students enrolled "
        "in Fall 2024, persisting into Spring 2025 (Fall → Spring) or Fall "
        f"2025 (Fall → Next Fall). The denominator is {denominator_note}; the "
        "numerator is the follow-up term's headcount. Lines show each student "
        "type, with a count-weighted **Overall** line across all types. "
        "Special admits who are neither CCAP nor early-college — concurrent "
        "enrollment — are excluded, since they are not expected to persist "
        "past one term."
    )

    if calendar_error is not None:
        # The rates are unaffected — only the caveat is missing. Projections
        # are not: a fit through possibly-partial cohorts is the defect the
        # completed-only rule exists to prevent, so they are suppressed rather
        # than silently reverting while the methodology text claims otherwise.
        next_step = (
            calendar_error
            if calendar_error == TABLEAU_RETRY_MESSAGE
            else "Run `python -m src.pipeline.run term_calendar` "
            f"if this persists. ({calendar_error})"
        )
        st.warning(
            "Could not load the term calendar, so no point can be checked for "
            "whether its follow-up term has ended. The rates below are still "
            "correct, but **projections are unavailable** — a forecast fitted "
            "through a cohort that may be incomplete would read as a decline "
            f"that is not real. {next_step}"
        )
    else:
        # Provisional points, named per campus — the two tracks end on
        # different calendars, so NOCE can be settled while credit is not.
        prov = _provisional_by_campus(df_overall)
        if prov:
            st.caption(
                ":grey["
                + "; ".join(
                    f"**{campus}: {', '.join(terms)}** provisional"
                    for campus, terms in sorted(prov.items())
                )
                + f" — {opts['follow_up']} has not ended, so those points are "
                "partial counts and will rise.]"
            )

        # A term with no calendar row cannot be tested, so it stays flagged.
        # Surfaced rather than left silent: Banner may define a credit term
        # before its NOCE counterpart, and a quiet gap reads as a real caveat
        # when the term may in fact already be over.
        gaps = _calendar_gaps(df_overall, opts["term_code_col"])
        if gaps:
            st.caption(
                f":grey[Term {', '.join(gaps)} is not in the term calendar, so "
                "cohorts pointing at it are marked **unverified** rather than "
                "provisional — their follow-up term may in fact already be "
                "over. They are held out of any projection for the same "
                "reason, so the forecast is fitted on fewer points than are "
                "plotted. Refresh with "
                "`python -m src.pipeline.run term_calendar`.]"
            )

    # --- Compute projections for charts ---
    proj_overall = None
    if show_projection and proj_method:
        proj_overall = _compute_projections(
            df_overall, opts["rate_col"], ["campus"], proj_method)

    # --- Persistence by campus (all three) ---
    dark = _is_dark_theme()
    overall_color = _overall_line_color(dark)
    for campus in CAMPUSES:
        if campus not in set(df_overall["campus"].unique()):
            continue
        if campus == NOCE_EXCL_CREDIT:
            st.caption(_noce_excl_credit_note(persistence_type))
        st.plotly_chart(
            _build_campus_fig(
                df_types, df_overall, campus, persistence_type,
                projection=proj_overall, overall_color=overall_color,
            ),
            width="stretch",
        )

    excl_error = st.session_state.get("pbs_noce_excl_error")
    if excl_error:
        st.warning(
            f"The {NOCE_EXCL_CREDIT} chart could not be loaded; the charts "
            f"above are unaffected. ({excl_error})"
        )

    # --- NOCE vs NOCE excl. credit, same cohorts as the charts ---
    noce_pair = st.session_state.get("pbs_noce_pair")
    diff = (
        None if noce_pair is None else
        _noce_diff_for_mode(noce_pair, persistence_type, calendar, today)
    )
    if diff is not None:
        st.markdown(f"**{_noce_diff_heading(persistence_type)}**")
        st.markdown(_noce_diff_html(diff, persistence_type),
                    unsafe_allow_html=True)
        st.caption(_NOCE_DIFF_NOTE)

    # --- Projection methodology expander ---
    if show_projection and proj_method:
        with st.expander("Projection Methodology"):
            if proj_method == "Linear Regression":
                st.markdown(
                    "**Linear Regression** fits a straight line through the "
                    "**completed** historical points using least-squares "
                    "regression. The projected value is the extrapolated point "
                    "for the next fall term.\n\n"
                    "**Provisional and unverified cohorts are excluded from "
                    "the fit.** A *provisional* cohort's follow-up term is "
                    "still enrolling, so its rate is a partial count — "
                    "including one projects a decline that reflects the "
                    "calendar rather than the students. An *unverified* "
                    "cohort's follow-up term is missing from the term "
                    "calendar, so it could not be checked at all and may "
                    "already be final.\n\n"
                    "**R²** indicates how well the linear model fits the "
                    "historical data. Values closer to 1.0 mean a stronger "
                    "linear trend; values near 0 suggest no clear trend and "
                    "the projection should be treated with caution. It is "
                    "reported only when at least 3 completed terms were fit — "
                    "a line matches 2 points perfectly, so R² below that "
                    "carries no information."
                )
            else:
                st.markdown(
                    "**Weighted Moving Average** uses the last 3 **completed** "
                    "data points with increasing weights (1×, 2×, 3×), "
                    "giving the most recent year triple the influence of the "
                    "oldest year in the window. This method responds quickly "
                    "to recent changes without assuming a long-term trend.\n\n"
                    "**Provisional and unverified cohorts are excluded.** A "
                    "*provisional* cohort's follow-up term is still enrolling, "
                    "so its rate is a partial count that will rise. An "
                    "*unverified* cohort's follow-up term is missing from the "
                    "term calendar, so it could not be checked at all and may "
                    "already be final."
                )

            st.caption(
                "Projections are estimates based on historical patterns "
                "and should be interpreted with caution. Projected values "
                "are clipped to the 0–100% range."
            )

            # R² table for linear regression
            if proj_method == "Linear Regression":
                r_sq_rows: list[dict] = []
                if proj_overall is not None and "_r_squared" in proj_overall.columns:
                    for campus in CAMPUSES:
                        row = proj_overall[proj_overall["campus"] == campus]
                        if not row.empty:
                            r_sq_rows.append({
                                "Campus": campus,
                                "R²": _fmt_r_squared(row.iloc[0]["_r_squared"]),
                            })
                if r_sq_rows:
                    st.dataframe(
                        pd.DataFrame(r_sq_rows),
                        hide_index=True,
                        width="content",
                    )
