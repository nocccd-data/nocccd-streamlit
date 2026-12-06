from pathlib import Path

# Fall cohorts for the KPI - Persistence tab. Shared by both of its extracts:
# one Query sends the same selection to each. Must match the MVs' own floor
# (`stvterm_mis_term_id >= '207'` in cte_params). A term the MV holds but this
# list omits simply never reaches the app -- the extract SQL filters on it.
_PERSISTENCE_TERMS = ["207", "217", "227", "237", "247", "257", "267"]

DATASETS = {
    "fast_facts_emp": {
        "sql_file": "fast_facts_emp.sql",
        "fisc_year": ["2024", "2025", "2026"],
        "param_name": "fisc_year",
        "db_section": "rept",
    },
    "fast_facts_stu": {
        "sql_file": "fast_facts_stu.sql",
        "acyr_code": ["2023", "2024", "2025", "2026"],
        "param_name": "acyr_code",
        "db_section": "rept",
    },
    "coi_nhrdist_val": {
        "sql_file": "coi_nhrdist_val.sql",
        "mis_term_id": ["247", "253", "255", "257", "263", "265"],
        "param_name": "mis_term_id",
        "db_section": "dwhdb",
    },
    # The 7 SCFF datasets below fed the 4 SCFF tabs, hidden 2026-12 (see the
    # note in src/scripts/tabs/__init__.py). They stay defined -- the tab
    # modules and their tests read this config on import -- but skip the
    # daily refresh. Run one by hand if needed:
    #   python -m src.pipeline.run deg_scff
    "deg_scff": {
        "skip_refresh": True,
        "sql_file": "deg_scff.sql",
        "mis_acyr_id": ["220", "230", "240", "250"],
        "param_name": "mis_acyr_id",
        "db_section": "dwhdb",
    },
    "deg_sp_submitted": {
        "skip_refresh": True,
        "sql_file": "deg_sp_submitted.sql",
        "mis_acyr_id": ["220", "230", "240", "250"],
        "param_name": "mis_acyr_id",
        "db_section": "dwhdb",
    },
    "deg_sp_current": {
        "skip_refresh": True,
        "sql_file": "deg_sp_current.sql",
        "mis_acyr_id": ["240", "250"],
        "param_name": "mis_acyr_id",
        "db_section": "rept",
    },
    "deg_fa_scff": {
        "skip_refresh": True,
        "sql_file": "deg_fa_scff.sql",
        "mis_acyr_id": ["220", "230", "240", "250"],
        "param_name": "mis_acyr_id",
        "db_section": "dwhdb",
    },
    "deg_fa_submitted": {
        "skip_refresh": True,
        "sql_file": "deg_fa_submitted.sql",
        "mis_acyr_id": ["220", "230", "240", "250"],
        "param_name": "mis_acyr_id",
        "db_section": "dwhdb",
    },
    "cte_scff": {
        "skip_refresh": True,
        "sql_file": "cte_scff.sql",
        "mis_acyr_id": ["230", "240", "250"],
        "param_name": "mis_acyr_id",
        "db_section": "dwhdb",
    },
    "cte_sx_submitted": {
        "skip_refresh": True,
        "sql_file": "cte_sx_submitted.sql",
        "mis_acyr_id": ["230", "240", "250"],
        "param_name": "mis_acyr_id",
        "db_section": "dwhdb",
    },
    "class_schedule_heatmap": {
        "sql_file": "class_schedule_heatmap.sql",
        "mis_term_id": ["257", "263", "265"],
        "param_name": "mis_term_id",
        "db_section": "dwhdb",
    },
    "kpi_persistence": {
        "sql_file": "kpi_persistence.sql",
        "mis_term_id": _PERSISTENCE_TERMS,
        "param_name": "mis_term_id",
        "db_section": "dwhdb",
    },
    # NOCE only, with students who enroll at Cypress/Fullerton in the
    # follow-up term taken out of the cohort (the MV's *_excl_credit
    # columns). Plotted below the NOCE chart on the same tab.
    "kpi_persistence_noce": {
        "sql_file": "kpi_persistence_noce.sql",
        "mis_term_id": _PERSISTENCE_TERMS,
        "param_name": "mis_term_id",
        "db_section": "dwhdb",
    },
    # Small dimension, pulled whole. `unparameterized` is a deliberate opt-in,
    # not the absence of `param_name` -- a config that merely forgot its
    # param_name must fail, not silently pull every row. Joined on
    # `stvterm_code` (never `mis_term_id`, 1:many against stvterm); see the SQL.
    "term_calendar": {
        "sql_file": "term_calendar.sql",
        "unparameterized": True,
        "db_section": "rept",
    },
    "kpi_applied_to_enrolled": {
        "sql_file": "kpi_applied_to_enrolled.sql",
        "mis_term_id": ["247", "257", "267"],
        "param_name": "mis_term_id",
        "db_section": "dwhdb",
    },
    "kpi_dual_enrollment": {
        "sql_file": "kpi_dual_enrollment.sql",
        "acyr_code": ["2024", "2025", "2026"],
        "param_name": "acyr_code",
        "db_section": "dwhdb",
    },
    "kpi_styp_headcount": {
        "sql_file": "kpi_styp_headcount.sql",
        "mis_term_id": ["227", "237", "247", "257", "267"],
        "param_name": "mis_term_id",
        "db_section": "rept",
    },
    "enrollment_dashboard": {
        # Used by the Tableau hyper pipeline only (no Streamlit tab). Excluded
        # from the bulk/scheduled refresh; run manually when needed:
        #   python -m src.pipeline.run enrollment_dashboard
        "skip_refresh": True,
        # The MV is a rolling 5-year window (by SYSDATE); we filter it down to
        # the two terms being compared so the extract stays small. Change the
        # term list to reslice without touching the SQL.
        "sql_file": "enrollment_dashboard.sql",
        "banner_term_code": ["202510", "202610"],
        "param_name": "banner_term_code",
        "db_section": "dwhdb",
    },
    "seat_count_report": {
        "sql_file": "seat_count_report.sql",
        "banner_term_code": ["202310", "202315", "202320", "202335", "202330", "202405",
                             "202410", "202415", "202420", "202435", "202430", "202505",
                             "202510", "202515", "202520", "202535", "202530", "202605",
                             "202610", "202615"],
        "param_name": "banner_term_code",
        "db_section": "rept",
    },
    "bot_goal1_students": {
        "sql_file": "bot_goal1_students.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
    },
    "bot_goal2_cert": {
        "sql_file": "bot_goal2_cert.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
        "target": {"growth": 0.30},
    },
    "bot_goal2_cert_nc": {
        "sql_file": "bot_goal2_cert_nc.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
        "target": {"growth": 0.30},
    },
    "bot_goal2_cert_nc_denom": {
        "sql_file": "bot_goal2_cert_nc_denom.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
    },
    "bot_goal2_assoc": {
        "sql_file": "bot_goal2_assoc.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
        "target": {"growth": 0.30},
    },
    "bot_goal2_adt": {
        "sql_file": "bot_goal2_adt.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
        "target": {"growth": 0.30},
    },
    "bot_goal2_bac": {
        "sql_file": "bot_goal2_bac.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
        "target": {"growth": 0.30, "round_up": True},
    },
    "bot_goal2_xfer": {
        "sql_file": "bot_goal2_xfer.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
    },
    "bot_goal2_wage": {
        "sql_file": "bot_goal2_wage.sql",
        "acyr_code": ["2019", "2020", "2021", "2022", "2023"],
        "ref_acyr_code": ["2017"],  # +1 display shift renders this as 2018-19
        "param_name": "acyr_code",
        "db_section": "rept",
    },
    "bot_goal2_wage_denom": {
        "sql_file": "bot_goal2_wage_denom.sql",
        "acyr_code": ["2019", "2020", "2021", "2022", "2023"],
        "ref_acyr_code": ["2017"],  # +1 display shift renders this as 2018-19
        "param_name": "acyr_code",
        "db_section": "dwhdb",
    },
    "bot_goal3_finaid": {
        "sql_file": "bot_goal3_finaid.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
    },
    "bot_goal3_units": {
        "sql_file": "bot_goal3_units.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
        "target": {"growth": 0.20, "reduce_over": 60, "value_col": "sum_hours_earned"},
    },
    "bot_goal4_xfer_ready": {
        "sql_file": "bot_goal4_xfer_ready.sql",
        "acyr_code": ["2021", "2022", "2023", "2024", "2025"],
        "ref_acyr_code": ["2018"],
        "param_name": "acyr_code",
        "db_section": "rept",
        "target": {"growth": 0.30},
    }
}

# Each BOT dataset's `acyr_code` is its rolling metrics window; `ref_acyr_code`
# holds reference-only years the executives asked to see alongside it (2018-19,
# added 2026-09-18). extract.py pulls both, but the .hyper carries no marker,
# so the tabs treat the LAST this-many academic years as the window and
# anything earlier as reference. Summary-table first/last columns, "5-Yr %
# Change", and small-n suppression never see a reference year.
# tests/test_bot_window_years.py pins len(acyr_code) == this for every BOT
# dataset and every ref year < the window, so the two rules cannot disagree.
BOT_WINDOW_YEARS = 5

# Vision 2030 target plan — FIXED. Unlike the rolling `acyr_code` window it
# never moves: 2022-23 is the baseline and 2029-30 the end year for every
# dataset that carries a `target` rule (the manager's workbook,
# docs/specification_docs_2/). Re-basing the plan means changing these two.
BOT_TARGET_BASELINE_ACYR = "2022"
BOT_TARGET_END_ACYR = "2029"


def target_acyrs(name: str) -> list[str]:
    """Years a target dataset needs for its plan: baseline through the
    latest window year (capped at the plan end). ``[]`` without a target.

    The window drops acyr 2022 on the 2028 run; these years keep the
    baseline in the extract regardless.
    """
    cfg = DATASETS[name]
    if "target" not in cfg:
        return []
    last = min(int(BOT_TARGET_END_ACYR), max(int(a) for a in cfg["acyr_code"]))
    return [str(y) for y in range(int(BOT_TARGET_BASELINE_ACYR), last + 1)]


def display_acyrs(name: str) -> list[str]:
    """Reference + window years — what the existing charts render."""
    cfg = DATASETS[name]
    param = cfg["param_name"]
    return sorted(set(cfg.get(f"ref_{param}", [])) | set(cfg[param]))


def extract_values(name: str) -> list[str]:
    """Every value the extract pulls: reference, window, then any target
    years not already present (order kept stable for existing datasets)."""
    cfg = DATASETS[name]
    param = cfg["param_name"]
    values = list(cfg.get(f"ref_{param}", [])) + list(cfg[param])
    return values + [a for a in target_acyrs(name) if a not in values]


SQL_DIR = Path(__file__).resolve().parent / "sql"
HYPER_DIR = Path(__file__).resolve().parent / "hyper"


def max_acyr_label() -> str:
    """Academic-year label from the max bot_goal1_students acyr_code.

    Other BOT datasets sometimes cover a different 5-year window (e.g.
    living-wage is shifted by 1), so export organization is anchored on the
    canonical Goal 1 students range. Example: ``2024`` -> ``2024-25``.
    """
    cfg = DATASETS["bot_goal1_students"]
    max_acyr = max(cfg[cfg["param_name"]], key=lambda value: int(value))
    start_year = int(max_acyr)
    return f"{start_year}-{(start_year + 1) % 100:02d}"
