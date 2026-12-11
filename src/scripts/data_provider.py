"""Cloud-only data access: reads pre-extracted Hyper files from Tableau Cloud.

Each public ``fetch_*()`` function downloads the dataset's Hyper extract from
Tableau Cloud (published by ``src.pipeline.run``) and returns a Pandas
DataFrame filtered to the requested year/term values.  Results are cached via
``@st.cache_data`` for the lifetime of the Streamlit session.

Oracle access lives only in the pipeline (``src.pipeline.extract``); the app
never queries Oracle directly.
"""

import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pandas as pd
import streamlit as st

TABLEAU_RETRY_MESSAGE = (
    "Tableau Cloud, where this dashboard's data is stored, is having a "
    "temporary problem and didn't send the data. This is a Tableau Cloud "
    "service issue, not an error in the dashboard. "
    "Please try again: click **Query** (or the button you just used) "
    "again, or reload the page."
)


def render_with_tableau_fallback(render_fn: Callable[[], object]) -> None:
    """Run a tab's render function; show a short message, not a traceback,
    when Tableau Cloud's transient download error survives the retries.

    Only that one error is caught. Anything else (a bad token, a missing
    column) still raises, so real bugs keep their traceback.
    """
    from src.pipeline.publish import is_transient_download_error

    try:
        render_fn()
    except Exception as exc:
        if not is_transient_download_error(exc):
            raise
        st.warning(TABLEAU_RETRY_MESSAGE)


def _download_and_read(
    dataset_name: str,
    filter_col: str | None = None,
    values: tuple[str, ...] | None = None,
) -> pd.DataFrame:
    """Download a dataset's Hyper from Tableau Cloud and filter to ``values``.

    ``filter_col=None`` returns the whole extract — for small dimensions
    (``term_calendar``) that are pulled whole and joined, not filtered.
    """
    import pantab
    from src.pipeline.publish import download_hyper

    secrets = st.secrets
    with tempfile.TemporaryDirectory() as tmp:
        hyper_path = download_hyper(
            dataset_name,
            Path(tmp),
            server_url=secrets["SERVER"],
            site_name=secrets["SITE_NAME"],
            pat_name=secrets["PAT_NAME"],
            pat_value=secrets["PAT_VALUE"],
        )
        # pantab types this as `DataFrame | PantabStream`; only the reader API
        # is used here, and `table=` always yields a frame.
        df = cast(pd.DataFrame, pantab.frame_from_hyper(hyper_path, table="Extract"))

    # Both or neither. Checked symmetrically and *before* the unfiltered
    # return: `values` supplied without `filter_col` — a fetcher that lost its
    # column name in a refactor — would otherwise ship the entire extract to
    # the calling tab with no error and no visible sign anything was wrong.
    if (filter_col is None) != (values is None):
        raise ValueError(
            f"{dataset_name!r}: filter_col={filter_col!r} and values must be "
            "given together, or both omitted to read the extract whole."
        )

    if filter_col is None or values is None:
        return df

    if filter_col not in df.columns:
        available = ", ".join(map(str, df.columns))
        raise KeyError(
            f"Expected filter column {filter_col!r} in {dataset_name!r} Hyper extract. "
            f"Available columns: {available}"
        )
    # Reference-only values (the BOT datasets' `ref_acyr_code`, see config.py)
    # ride along ONLY when the tab asked for its full configured window.
    # extract.py pulls them with the same `ref_<col>` convention; adding them
    # here rather than in each tab keeps the in-app charts and the bulk
    # PDF/Excel exporters — which read the extract whole — showing the same
    # years. A reference column against a *partial* window is meaningless,
    # and the frame it produces — the reference year plus a sliver — is the
    # shape that let 2018-19 leak into the "5-Yr" metrics and past small-n
    # suppression. Narrowed selections therefore behave exactly as before
    # the reference year existed.
    from src.pipeline.config import DATASETS
    cfg = DATASETS.get(dataset_name, {})
    wanted = set(map(str, values))
    if wanted == set(map(str, cfg.get(filter_col, []))):
        wanted |= set(map(str, cfg.get(f"ref_{filter_col}", [])))
    return df[df[filter_col].astype(str).isin(wanted)]


def _read_target_frame(dataset_name: str) -> pd.DataFrame:
    """Vision 2030 plan rows (baseline -> latest) for a target dataset.

    Independent of the sidebar selection: the Actual vs Benchmark chart always
    shows the whole plan. Filtered to >= baseline afterwards because
    _download_and_read adds the reference year whenever the requested years
    equal the configured window (the 2027 run).
    """
    from src.pipeline.config import BOT_TARGET_BASELINE_ACYR, target_acyrs

    years = tuple(target_acyrs(dataset_name))
    df = _download_and_read(dataset_name, "acyr_code", years)
    return df[df["acyr_code"].astype(int) >= int(BOT_TARGET_BASELINE_ACYR)]


# ---------------------------------------------------------------------------
# Public fetch functions — Streamlit-cached, one per dataset
# ---------------------------------------------------------------------------

@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_coi_nhrdist(acyrs: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("coi_nhrdist_val", "mis_term_id", acyrs)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_deg_scff(acyrs: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("deg_scff", "mis_acyr_id", acyrs)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_deg_sp_submitted(acyrs: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("deg_sp_submitted", "acyr_id", acyrs)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_deg_fa_scff(acyrs: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("deg_fa_scff", "mis_acyr_id", acyrs)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_deg_fa_submitted(acyrs: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("deg_fa_submitted", "acyr_id", acyrs)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_deg_sp_current(acyrs: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("deg_sp_current", "acyr_id", acyrs)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_fast_facts_stu(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("fast_facts_stu", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_fast_facts_emp(fisc_years: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("fast_facts_emp", "fisc_year", fisc_years)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_cte_scff(acyrs: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("cte_scff", "mis_acyr_id", acyrs)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_cte_sx_submitted(acyrs: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("cte_sx_submitted", "mis_acyr_id", acyrs)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_class_schedule_heatmap(terms: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("class_schedule_heatmap", "mis_term_id", terms)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_kpi_persistence(terms: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("kpi_persistence", "mis_term_id", terms)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_kpi_persistence_noce(terms: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("kpi_persistence_noce", "mis_term_id", terms)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_term_calendar() -> pd.DataFrame:
    """Banner term start/end dates, whole. Join on ``stvterm_code`` only."""
    return _download_and_read("term_calendar")


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_kpi_applied_to_enrolled(terms: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("kpi_applied_to_enrolled", "mis_term_id", terms)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_kpi_dual_enrollment(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("kpi_dual_enrollment", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_kpi_styp_headcount(terms: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("kpi_styp_headcount", "mis_term_id", terms)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_seat_count_report(term_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("seat_count_report", "term_code", term_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal1_students(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal1_students", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_cert(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_cert", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_cert_nc(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_cert_nc", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_cert_nc_denom(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_cert_nc_denom", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_assoc(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_assoc", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_adt(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_adt", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_bac(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_bac", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_xfer(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_xfer", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_wage(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_wage", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal2_wage_denom(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal2_wage_denom", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal3_finaid(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal3_finaid", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal3_units(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal3_units", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_goal4_xfer_ready(acyr_codes: tuple[str, ...]) -> pd.DataFrame:
    return _download_and_read("bot_goal4_xfer_ready", "acyr_code", acyr_codes)


@st.cache_data(ttl=600, show_spinner="Loading data...")
def fetch_bot_target_frame(dataset_name: str) -> pd.DataFrame:
    return _read_target_frame(dataset_name)
