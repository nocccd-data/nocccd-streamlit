# Tabs (`src/scripts/tabs/`)

How tabs are wired up, registered, and how they handle filters, downloads, and PDF rendering.

## Tab system

`tabs/__init__.py` has a `TABS` list of `(label, render_fn)` tuples. `streamlit_app.py` renders whichever tab is selected in the sidebar.

**Adding a new dataset + tab (full checklist):**
1. Add SQL file to `src/pipeline/sql/`
2. Register dataset in `src/pipeline/config.py` (name, sql_file, param_name, values under semantic key, db_section)
3. Add a `fetch_*()` function in `data_provider.py` — one line: `return _download_and_read("<dataset_name>", "<filter_col>", values)`, wrapped with `@st.cache_data(ttl=600, show_spinner="Loading data...")`. `<filter_col>` is the column the Hyper file is filtered on (e.g. `"acyr_code"`, `"mis_term_id"`).
4. Create tab module in `src/scripts/tabs/` with a `render()` function
5. **Default values**: Import from `config.py` (`from src.pipeline.config import DATASETS`) — never hardcode value lists in tab files. Look up via the dataset's `param_name`. Example: `cfg = DATASETS["your_dataset"]; _DEFAULT_VALS = cfg[cfg["param_name"]]`
6. **Widget keys**: Use a unique prefix for all `st.session_state` keys and widget `key=` params to avoid collisions between tabs
7. Register in `tabs/__init__.py`
8. Add a project card in `home_config.py` — `tab_label` must exactly match the label string in `tabs.TABS` or the Home "Open" button won't navigate correctly. **The Home cards and the dropdown list the same tabs in the same order** (user rule, 2026-12-06): put the card at the same position as its `TABS` row; admin-protected tabs (`PROTECTED_TABS`) get no card. `tests/test_home_cards_match_tabs.py` fails otherwise. Hiding or retiring a tab means removing both its `TABS` row and its card.
9. Update `README.md` file tree

## Cascading sidebar filters

The Seat Count Report tab (`seat_count_report.py`) uses cascading dynamic filters: Term Code → Campus → Division → Department. The approach:
1. Query button fetches **all** rows for the selected term into `st.session_state`
2. Campus/Division/Department `st.sidebar.selectbox()` widgets each include an "All" option
3. Each filter's options list is derived from the **already-filtered** DataFrame (filtered by parent selections)
4. When a parent filter changes, Streamlit reruns the script; child options update and reset to "All" if the previous selection is no longer valid
5. No additional database calls — all filtering is local pandas operations

This pattern is suitable for any tab where the full dataset fits in memory and users need hierarchical drill-down.

## Fast Facts student term filter

Fast Facts (`fast_facts.py`) uses the same load-then-filter pattern for one level. Query stores the raw student and employee rows (`ff_raw`), and a **Student - Term** multiselect appears under it, listing the term codes in the loaded academic year. It defaults to all of them, so the unfiltered view and its titles (`2025-2026 Race/Ethnicity`) match the tab before the filter existed. A new Query drops the old selection, so a different year's codes can't carry over.

- **Districtwide term = both tracks.** A districtwide Fall is the credit term plus the NOCE term (`202510` + `202515`), and the two must be selected *together* rather than added up. A student enrolled in both tracks counts once in the Districtwide headcount and in the race and gender tables, which can't be combined by hand at all. The Campus and Avg. Age tables group by campus or site, so they count that student under each (their `pct` divides by the sum of those per-group headcounts, as it did before the filter).
- **Subset titles** list the codes (`202510 + 202515 Race/Ethnicity`) in the tab and the PDF. A PDF title wider than its table area (five ticked terms do it) is shrunk to fit; a normal-width title stays at 13pt.
- **Student Characteristics** is credit only. With no credit term selected it shows `N/A`, not `0.00`.
- **Employee tables** are fiscal-year based and ignore the term filter.
- **Labels** (`202510 · Fall 2025 (Credit)`) take the season from the code suffix and the calendar year from the code: `05`/`10`/`15` start in the code's own year and `20`/`25`/`30`/`35` in the next (`202430` is Summer 2025), checked against `stvterm` start dates. A suffix not in that table (e.g. `40`, which has no calendar rows) shows as the bare code rather than a guessed label.
- **Summaries rebuild on every rerun.** `_process` therefore must not use chained assignment (`df[mask]["col"] = …`). pandas 3 skips that write without an error, so the value never lands. A test turns pandas' `ChainedAssignmentError` warning into a failure. The PDF bytes are cached on `(loaded data, selected terms)`.
- **Academic years** come from `DATASETS["fast_facts_stu"]["acyr_code"]`, and the dropdown defaults to the last one. When adding a year, refresh the extract (`python -m src.pipeline.run fast_facts_stu`) *before* merging. Otherwise the new default year shows "No student data returned" until the next scheduled run.

## Per-campus column layout (Seat Count Report)

The Seat Count Report shows a different column set per campus, in both the banded HTML table and the PDF (interactive download + bulk export):

- **Cypress, Fullerton** (credit colleges, campus codes 1/2): 13 columns. **Census 2 count + % are hidden** — these campuses don't run a second census.
- **NOCE** (campus code 3): 16 columns. **Building column is added** between End Time and XList — names like "Anaheim Campus" or "NOCE Cypress Tech Ed 2" come from `dim_section_meeting.building_desc`, picked from the lowest `meeting_category` whose value is non-null (see `building_pick` CTE in `seat_count_report.sql`).
- **"All"** (mixed-campus filter): does **not** show a union. Instead, `_resolve_layout_mode(campus, term_code)` looks at the term-code suffix and picks credit vs NOCE — Banner term codes ending in `0` (e.g. 202310, 202320, 202330) are credit-only, codes ending in `5` (e.g. 202315, 202335, 202405) are NOCE-only, and the two never overlap. This is what you want for "All" because the data only contains one set of campuses for any given term.

`_layout_for_campus(campus_mode)` returns the per-mode metadata (`html_labels`, `pdf_cols` with widths summing to 1.0, rate-color indices, alignment sets, and visibility flags) used by `_build_banded_html` and `_generate_pdf`. PDF widths differ between credit (13 cols, INSM 0.27, no Building) and NOCE (16 cols, INSM 0.14, Building 0.19); both sum to 1.000. The bulk export passes the per-PDF campus directly so each `<Campus>/<Season>/*.pdf` lands in its correct layout automatically.

## Persistence projections (`kpi_persistence.py`)

The KPI - Persistence tab shows one line chart per campus (Cypress, Fullerton, NOCE), then a fourth for NOCE without the students who move on to credit (see [NOCE excluding credit students](#noce-excluding-credit-students-second-extract)), with a `Fall → Spring` / `Fall → Next Fall` radio. Each chart carries **one line per student type** (`first_time`, `first_time_trans`, `returning`, `continuing`, `adult`, `dual_enroll` — NOCE only reports `adult`) plus a bold dashed **Overall** line. The source MV `dwh.mv_persistence_by_styp` has always been per-student-type; the tab used to aggregate that away.

**`concurrent` is no longer plotted.** The MV rebuild excludes concurrent enrollment (special admits, styp `Y`, carrying neither a CCAP nor an early-college record) from persistence entirely — special admits are not expected to persist past one term. Nothing in the tab enumerates student types by hand: `_prepare_data()` maps whatever `styp_code` values arrive, `_styp_order()` intersects `STYP_MAP` with what is actually present, and `_build_overall()` sums the rows it is given. So the line simply stops appearing once the extract is refreshed, and the Overall line re-weights across the remaining types. `STYP_MAP` keeps its `concurrent` entry — it is a display/order lookup filtered by presence, and the Applied-to-Enrolled tab still plots that type.

### Reading a data point (this is the tab's most-asked question)

- **Each x value is a fall cohort, not a term in the ratio.** `Fall 2024` means *students enrolled in Fall 2024*, persisting into Spring 2025 (Fall → Spring) or Fall 2025 (Fall → Next Fall). The MV labels this `2024-25 Fall` in its `academic_term` column; the tab previously stripped the `" Fall"` suffix, leaving a bare `2024-25` that reads as though it might mean the spring. `_term_label()` now derives `Fall 2024` from `mis_term_id` instead, matching the Applied-to-Enrolled tab so one MIS term reads identically on both.
- **The axis tick names both ends** (`_axis_tick()` / `_axis_ticks()`): `Fall 2024` over `→Spr 2025`, switching to `→Fall 2025` with the radio. This is a *display* layer only — `tickvals` stay the plain `term_short` category, so the data, the Excel export, and the cross-tab match with Applied-to-Enrolled are untouched. It exists because a chart pasted into a deck loses the caption, and the cohort-vs-destination question is the tab's most-asked. `_axis_ticks(extra=...)` must also be handed the projected term or the forecast point renders with no tick label.
- **The denominator drops that fall's graduates, the numerator does not.** Dividing by raw fall headcount instead gives a figure ~2 points lower district-wide (~4 for `continuing`), which is the usual cause of numbers not reconciling against hand-built sheets.
- **The two rates do not share a denominator** — this is the second-most common reconciliation failure:
  - `Fall → Spring` = `spring_total_headcount / curr_fall_p_count`, where `curr_fall_p_count` = fall headcount − that fall's completers.
  - `Fall → Next Fall` = `next_fall_total_headcount / next_fall_p_denominator`, where the denominator is the fall cohort minus anyone who completed **in the fall or the following spring** — a student holding a credential would not be expected to re-enroll. The MV counts that as one set rather than two subtractions, so a student who completed in both terms is not removed twice.

  `RATE_OPTIONS` therefore carries a per-mode `p_count_col` and `p_count_label`, and `_hover_template()` is built per mode — a single hard-coded "Fall P-Count" would print a number that does not reproduce the rate above it. The Excel export lists both counts, each beside the rate it divides (`Fall P-Count (→Spring)` / `Fall P-Count (→Next Fall)`); neither is labelled with a bare "Fall P-Count". Before the MV rebuild the tab used `curr_fall_p_count` for both, which understates Fall → Next Fall against the MV's own rate column by however large the spring graduating class is — several points for `continuing`, the type with the most completers.
- **Missing-column guard.** `_REQUIRED_COLS` is checked in `render()` right after the fetch. An extract built before the MV rebuild has no `next_fall_p_denominator`; the tab shows an actionable `st.error` naming the missing columns and the refresh command rather than a bare `KeyError` traceback.
- Per-type rates are recomputed from the raw counts in `_prepare_data()` rather than read from the MV's `*_persistence_rate` columns, which are rounded to 2 dp. Overall divides summed counts, so every line shares one unrounded methodology.

### Incomplete cohorts

The newest fall cohort has no follow-up registrations yet, so its rate computes to a flat 0%. `_drop_incomplete()` removes those campus/term points from **both** views (previously only `Fall → Next Fall` filtered them, so `Fall → Spring` plotted a 0% cliff — and the projection fitted a line through it, extrapolating a **0% forecast**). Completeness is judged per campus/term from the *summed* follow-up headcount, so a single student type that genuinely fell to zero still shows 0%.

### Provisional points (`_attach_completeness`)

A surviving point can still be partial if its follow-up term is mid-enrollment. `_attach_completeness()` decides that from Banner's term calendar rather than guessing: **complete iff `stvterm_end_date < today`**, so a term is provisional through its own end date inclusive. Flagged points get a grey `provisional` annotation below the marker, a caption, and a PDF footnote.

An earlier version was driven by `_provisional_term()`, which labelled the newest surviving cohort *unconditionally*, with no test of whether that term had finished. It fired on cohorts whose follow-up was long over — viewed in August 2026 the Fall 2025 → Spring 2026 point was marked provisional though Spring 2026 ended in May. It was removed (2026-08-05) and replaced by this check; see `docs/superpowers/specs/2026-08-05-persistence-term-completeness-design.md` for the full design.

Three things worth knowing:

- **The join is on `stvterm_code`, never `mis_term_id`.** One MIS term maps to *two* Banner terms — the credit term (suffix `0`) and the NOCE term (suffix `5`) — so joining on `mis_term_id` fans every row 2:1 and attaches the wrong track's calendar to half of them. `mv_persistence_by_styp` resolves the track in Oracle, where `camp_code` is known, and emits `spring_term_code` / `next_fall_term_code` per row. `RATE_OPTIONS[...]["term_code_col"]` picks the right one per mode. The `term_calendar` extract deliberately does **not** carry `mis_term_id`, so the unsafe join is not available.
- **The flag is per campus.** NOCE's spring ends on a different date than the credit spring — for 2026, 5/21 vs 5/30 — so for nine days NOCE is settled while Cypress and Fullerton are not. A single global label cannot express that.
- **A missing calendar row means provisional, never complete.** An unmatched code yields `NaT`, and every comparison with `NaT` is False, so it lands on the safe side. `has_calendar` exists so the gap is surfaced in a caption rather than passing as a silent caveat — this is not hypothetical, as Banner may define a credit term (`202710`) before its NOCE counterpart (`202715`). `stvterm` also carries a `999999` sentinel term dated 2999, outside pandas' nanosecond range, which is why the date parse uses `errors="coerce"`.

The PDF cache key includes `today`; without it a PDF cached before a term ended would keep its stale footnote after the flag flipped.

`_drop_incomplete()` is separate and still runs — cohorts whose follow-up has *no* data are dropped outright.

### Projections

- **Linear Regression**: `np.polyfit(x, y, 1)` over **real years** — x comes from `term_sort`, not row position — extrapolated to the projected term. Reports R² (goodness of fit) per campus. Minimum 2 *distinct* terms.
- **Weighted Moving Average**: last 3 completed points weighted [1×, 2×, 3×]. Minimum 3 data points. It never references an x axis, so term spacing cannot affect it.

**Provisional cohorts are excluded from the fit.** A provisional rate is a partial count — its follow-up term is still enrolling — so including it projects a decline that reflects the calendar rather than the students. Measured on the 2020–2025 history, including the single provisional point moved Fullerton's Fall → Next Fall forecast from 53.9% to 47.1% and collapsed its R² from **0.89 to 0.20**, turning a real trend into noise.

Three mechanics make this work, and all are easy to get wrong:

- **The x axis is the term, not the row.** `_project_rate` takes `terms` alongside `rates`, fits on `(term_sort - base) / 10` — academic years — and extrapolates at the projected term's own offset. The sidebar multiselect permits any subset, so gaps are the user's to choose and the fit has to honour them. Fitting on `enumerate` position made the slope per *selection step* instead. Measured on the even-year selection (NOCE Fall → Spring fits Fall 2020/2022/2024 at 79.11/65.80/64.66 — the live rates, quoted to enough precision to reproduce — a -3.6 pp/yr trend, so Fall 2025 is 59.0%): the chart read **55.4% under a "Fall 2025" label** — that same line's **Fall 2026** value, one 2-year step out. Worst measured case: *selecting* Fall 2020/2023/2026 — where Fall 2026 then drops out as incomplete, leaving a single 3-year step between the two survivors — moved NOCE **11.0 pp**. Contiguous selections, including the default, are bit-identical either way, which is how this survived as `docs/deferred.md` cluster 3.
- **Provisional rates are masked to `NaN`, not dropped**, so the rate list stays aligned with the term list row for row; `_project_rate` skips them. Which points are excluded can no longer move the line or the horizon — before the term-derived x axis, both were positional (`enumerate` and `len(rates)`) and the masking was load-bearing for that reason.
- **The dashed segment anchors on the last *completed* point** (`_last_completed`), in both the Plotly and matplotlib charts. Starting it at a provisional marker would imply the forecast was projected out of it. The segment spans the provisional point instead.

**R² is suppressed below 3 completed terms** and renders as `n/a (<3 terms)` via `_fmt_r_squared`. A straight line fits two points perfectly, so R² at n=2 is 1.0 by construction — it looks like strong evidence while carrying none. At n=5 it discriminates properly: Fullerton 0.89 (real trend) against NOCE 0.02 (none, correctly refusing to fit a line through COVID-era volatility).

Projections run on the *filtered* frame, and are computed on the Overall line only. Projected values are clipped to [0, 1]. The projected term comes from `_compute_next_term` (`max + 10`; MIS IDs increment by 10 per year: 207→217→…→257→267) and is passed to `_project_rate` as the extrapolation target, so the label on the chart and the point the arithmetic actually estimates cannot drift apart.

**PDF export**: One page per campus, including the NOCE excluding credit page — all student-type lines plus Overall, with projected dashed lines and, when that campus has a provisional point, a footnote naming it. Values are printed for the Overall line only; eight sets of point labels would collide. The NOCE difference table follows on its own page (below). A final methodology page (method description, caveat, R² table for linear regression) is appended when projections are active.

**Excel export**: One `chart_data` sheet with two sections — overall rates + counts per campus/term, then the same broken out by student type — followed by the two NOCE difference sections (below). It carries both rate columns at once and is independent of the projection/persistence-type toggles (cache key is just `(id(df_overall),)`), so instead of dropping incomplete cohorts it keeps their real fall counts and blanks only the meaningless rate cells via `_blank_incomplete_rates()` — an empty cell, never a 0% that reads as "nobody persisted". The NOCE excluding credit series appears in both sections as its own Campus value, sorted right after NOCE.

### NOCE excluding credit students (second extract)

The fourth chart, **NOCE (excl. Credit Students)**, comes from a second extract, `kpi_persistence_noce` (`dwh.mv_noce_persistence_excl_credit`, defined in `nocccd-sql/district/views/`). That MV reports each NOCE fall cohort twice. Its unchanged-rule columns reproduce the NOCE row of `mv_persistence_by_styp` exactly. Its `*_excl_credit` columns remove students enrolled at Cypress or Fullerton in the follow-up term: the credit spring for Fall → Spring, the credit spring or the next credit fall for Fall → Next Fall. An excluded student leaves the persisted count as well as the cohort.

- **One Query loads both extracts** with the same term selection (`config._PERSISTENCE_TERMS`). `_prepare_noce_excl_credit()` keeps only the `*_excl_credit` counts, renamed onto the standard columns (`_EXCL_CREDIT_COLS`), and labels the rows with the campus `NOCE_EXCL_CREDIT`. From there it is one more campus: Overall line, incomplete-cohort drop, provisional flags, projections and R², its own PDF page, Excel rows. `CAMPUSES` is the order every loop uses. The charts ignore the MV's unchanged-rule columns (the NOCE chart keeps reading the main extract); only the difference table below reads them.
- **Its points wait on the credit terms too** (`_attach_credit_completeness`). It carries the NOCE follow-up term codes like NOCE does, but its exclusion reads credit enrollment, and credit terms end on their own dates: NOCE Spring 2026 ended May 21, credit Spring 2026 May 30. Between the two, the NOCE-only flag would call Fall 2025 → Spring 2026 final while a late credit registration could still move a student out of the cohort. So an excluded point stays provisional until the credit spring (`_credit_exclusion_terms`: credit fall + 10, as in the MV) has ended as well, and for Fall → Next Fall also the credit next fall (+ 100). A credit term missing from the calendar counts as not ended. The difference table marks a cohort provisional when either side is, so it follows. Found by `/octo:review` on PR #31.
- **It never takes the tab down.** `_load_noce_extract()` returns `(pair, error)` and does not raise. An unpublished extract, a missing column or no rows leaves Cypress, Fullerton and NOCE as they are, and a warning with the reason takes the fourth chart's place; there is then no difference table either.
- **Both NOCE charts print one decimal** (`_rate_label`, `_ONE_DECIMAL_CAMPUSES`); Cypress and Fullerton stay whole. The exclusion moves NOCE by −0.1 to +0.3 points on every cohort from Fall 2020 to Fall 2025 (Fall 2024 → Spring 2025: 64.7% vs 64.9%), so at whole percents both charts print the same labels. Even at one decimal a few match (Fall 2021 → Spring 2022 moves 0.01 points: 55.4% on both), and the move can go either way (Fall 2021 → Fall 2022 drops, 35.6% to 35.5%). Labelling only the new chart to one decimal would put 64.9% under 65%, which reads as a drop when the rate went up.
- **The rule is stated beside the chart**, as a caption on screen and a footnote on its PDF page (`_noce_excl_credit_note()`), since a PDF page has no caption.

**The difference table** sits at the bottom of the tab: NOCE vs NOCE (excl. Credit Students), one row per fall cohort, with the mode's P-Count, the persisted count and the rate for each side and a Change (= Excl. − NOCE) for each. It follows the Persistence Type radio and the charts' cohorts (unstarted cohorts dropped, provisional ones marked). The PDF gives it its own page after the two NOCE charts, for the selected mode; Excel gets one section per mode whatever the radio says, keeping unstarted cohorts with blank rates like the sections above.

- **Both sides come from the NOCE extract**, never from the main extract's NOCE rows. `_prepare_noce_pair()` reads the MV's unchanged-rule columns as `NOCE` and its `*_excl_credit` columns as the excluded side, one refresh, so the Change is the credit exclusion and nothing else. On 2026-09-30 the main extract was a day behind (published 08:36, before the MVs' 09:00 refresh) and its Fall 2024 cohort one student bigger; taking NOCE from it printed −215 / −115 where the exclusion is −214 / −114. The cost is that the table's NOCE counts can differ from the NOCE chart by a student or two on such a day, which the caption says. The pair lives in `st.session_state["pbs_noce_pair"]`. Its excluded half is also what the fourth chart plots (Query slices it into `pbs_df_types`), so a change to `_prepare_noce_pair()` or `_prepare_noce_excl_credit()` moves the chart too; only its `NOCE` half is table-only.
- **Rates print to two decimals and the rate change is the printed difference** (`_pct_shown`, half up like Excel's `0.00%`), so every row adds up: Fall 2022 → Spring 2023 prints 65.80% and 65.91%, a +0.11 change, where the true +0.104 would print +0.10. At one decimal Fall 2021 → Spring 2022 would read +0.0. Excel stores the rates unrounded and the change as the printed difference, via `ExcelSection.num_formats` (a per-column number format that overrides the percent/integer/decimal defaults).
- The grouped header (P-Count / Persisted / Rate over NOCE · Excl. · Change) is HTML on screen, since `st.dataframe` has no merged headers, and group labels drawn above `ax.table` in the PDF. Both render the same cell text from `_noce_diff_cells()`.

Widget prefix: `"pbs_"`

## 1st-time applied-to-enrolled yield (`kpi_applied_to_enrolled.py`)

The KPI - 1st Time Applied to Enrolled tab shows one line chart per campus (Cypress, Fullerton, NOCE) of the application-to-enrollment yield (`% enrolled` = enrolled ÷ applied), **each chart followed by its own change-vs-baseline table**. Unlike the single-line Persistence tab, each chart carries **multiple lines — one per student type** (`first_time`, `first_time_trans`, `concurrent`, `adult`) plus a bold black dashed **Overall** line. The tab is titled "1st Time" because the four student types are all entry types — returning and continuing students are out of scope.

- The source MV (`dwh.mv_applied_to_enrolled`) has no overall/all-types row, so **Overall is computed in Python** in `_build_overall()` as `SUM(enrl_pidm_count) / SUM(app_pidm_count)` per campus/term — a count-weighted rate, **not** an average of the per-type rates (matches the repo's weighted-% rule in the parent `CLAUDE.md`).
- Per-type rates are recomputed from the raw counts (not the pre-rounded `pct_enrolled` column) so per-type lines and the Overall line share one unrounded methodology. NULL/zero denominators yield NaN, never `inf`.
- Per-type lines come from `px.line(color="styp_label")`; the Overall line is added as a separate `go.Scatter` so it renders distinctly. Term labels (`Fall 2024`…) are derived from `mis_term_id` (`year = 2000 + mis_term_id // 10`). NOCE only has the `adult` student type, so its Overall line coincides with the Adult line.
- The Overall line is **black on light themes, white on dark themes** — Plotly traces don't honor the app's CSS `light-dark()`, so the color is picked at render time from `_is_dark_theme()` (falls back to light until the frontend reports the theme; corrects on the next rerun). The matplotlib PDF stays black because it always renders on a white background.
- **Change tables** (`TABLE_SPECS` + `_build_change_table()`): under each chart, **two** tables — one row per student type present at that campus with **Overall** last (bold), then exactly three columns: the fixed Fall 2024 baseline, the latest selected term, and their change. Intermediate terms (Fall 2025, …) are deliberately *not* columns; they stay on the chart, so the tables never widen as years accumulate — Fall 2028 still renders three columns, just with a `5-Yr` header. Declines read negative and are colored red; gains green (`_delta_colors()` picks the pair per theme, same reason as the Overall line).
- **The two tables measure change in different units, and that distinction is load-bearing.** `% Enrolled (Yield)` subtracts two *rates*, so its change is in **percentage points** (`3-Yr Change vs Fall 2024 (pts)`, `-6.5` = the yield fell 6.5 points). `Applied (Headcount)` divides two *counts*, so its change is a **relative percent** (`3-Yr % Change vs Fall 2024`, `-22.6%`). Reading one as the other badly misstates the movement, so each surface labels and formats them differently — including Excel, where the relative change is stored as a fraction under `percent_cols` and the point change as a plain number under `decimal_cols`. Adding a third table means appending a `_TableSpec`; screen, PDF, and Excel all iterate `TABLE_SPECS`.
- A zero baseline in the Applied table yields `NaN`, never `inf` — `baseline.where(baseline != 0)` guards the division.
- **The baseline is fixed at Fall 2024** (`BASELINE_TERM_ID = 247`), *not* the earliest selected term — Fall 2027 will still be measured against Fall 2024. The column header counts years inclusively (`3-Yr Change vs Fall 2024 (pts)` for Fall 2024→2026, `4-Yr` once Fall 2027 lands). When Fall 2024 is not in the term selection the change column is dropped and only the latest term column remains (the tab shows an `st.info` explaining why); when Fall 2024 *is* the latest selected term the table collapses to that one column. Missing cells render as `—`, never as a bogus 0.
- **PDF export**: one matplotlib page per campus — chart on top (explicit `fig.add_axes`, not `subplots`, so the blocks can be positioned), then both change tables stacked beneath it via `_mpl_change_table()` with the same bold-Overall and red/green styling. The three bboxes are hand-tuned to fit an 11×8.5 landscape page; adding a fourth block means re-tuning them.
- **Excel export**: one `chart_data` sheet — a tidy table of per-student-type rows plus the computed Overall rows (Campus, Term, Student Type, Applied, Enrolled, % Enrolled), then both change tables per campus.

Widget prefix: `"ate_"`

## Dual enrollment (`kpi_dual_enrollment.py`)

The KPI - Dual Enrollment tab shows one line chart per **credit campus** (Cypress, Fullerton) of the dual-enrollment headcount by academic year. The source MV (`dwh.mv_dual_enrollment`) has no NOCE row, so `CAMP_MAP` only maps codes `1`/`2`.

- Filtered on `acyr_code` (one of the few KPI tabs on academic year, not term). Year labels (`2024-25`) are derived from `acyr_code` via `_acyr_label()`, matching `config.max_acyr_label()`.
- The MV also carries `concurrent_enroll_count`, but the tab plots **only `dual_enroll_count`** — one line per chart, no second series.
- It's a raw count, not a rate, so the y-axis uses `rangemode="tozero"` (Plotly) / `set_ylim(bottom=0)` (PDF) for an honest trend, with the count printed at each point.
- **PDF export**: one matplotlib page per campus.
- **Excel export**: one `chart_data` sheet — dual-enrollment count pivoted by academic year × campus.

Widget prefix: `"kde_"`

## Student headcount by type (`kpi_styp_headcount.py`)

The KPI - Student Headcount by Type tab replicates the district's "Who Is Driving Enrollment?" slide: one small line chart ("card") per student type, Fall headcount, with the change from the first selected Fall to the last. The district asked for the six types on the **credit colleges combined** (Cypress + Fullerton), plus a seventh card for **NOCE**, which has no type split.

- **The SQL returns finished headcounts; the tab never adds rows together.** One row per Fall × `college_group` (`credit` / `noce`) × `styp_code`, each a distinct headcount. There is no `camp_code` column on purpose: 1,758 (Fall 2022) to 2,500 (Fall 2026) students take classes at both credit colleges, and adding per-college counts would count them twice. The one sum the tab does is the credit total row in the table and Excel ("Total (six types)"), which counts no one twice because each credit student lands in at most one type. It is not quite the credit headcount: credit students with no usable type are in no card. Checked 2026-10-28, that is 1 student each in Fall 2025 and Fall 2026 (35,055 of 35,056 and 34,553 of 34,554) and none in 2022–2024.
- **Student types** (`kpi_styp_headcount.sql`, run on REPT): the combined **Special Admit / Dual Enrollment** type is tested first. It is dual enrollment as in `nocccd-sql/district/views/mv_dual_enrollment.sql` (CCAP or early-college record, matched per college) or a special admit as in `nocccd-sql/district/queries/students/special_admit.sql` (styp `Y`, education level `100`, program `1SPADMIT`/`2SPADMIT`, major `1111`/`2222`, or rate `HS` on the effective SGBSTDN record). Testing it first matters: these students often carry styp `1` or `5`. A student flagged at either college counts as this type for the whole credit group. Then first-time / first-time transfer (styp `1` / `2`, under 25), returning (`3`/`4`), continuing (`5`), adult (`1`/`2`, 25+). The special-admit flags are read off the effective record whatever its styp, as `special_admit.sql` does (the `X`/`0` filter in `dual_enrl_count.sql` would hide them). NOCE is all one `adult` count and needs no SPBPERS row (it's a LEFT JOIN, since only the credit age tests use the birth date). This card is broader than the dual-enrollment cohort on KPI - Persistence, which drops concurrent special admits.
- **Checked against the slide (2026-10-28):** run with the old styp-`Y`-only rule, Fall 2025 reproduces the slide's six numbers exactly. The new rule moves 61 students into Special Admit / Dual Enrollment (3,528 → 3,589): 29 from first-time, 20 from continuing, 12 who had no type.
- **Baseline** is the earliest selected Fall, not a fixed term (unlike Applied-to-Enrolled): the cards read "vs. Fall 2022" when 227 is selected. One selected Fall shows no change. A zero or missing baseline shows no change rather than `inf`.
- **Highlighted (orange) cards** are the two credit types with the largest gains; a decline is never highlighted, and a tie goes to the earlier card. NOCE is never highlighted. On the slide's data these are Special Admit / Dual Enrollment and Adult. The sidebar toggle **Highlight fastest-growing** (on by default) turns it off for plain cards; it is display-only (no re-query), and the PDF follows it (its cache key includes the toggle).
- **Each card is scaled to its own data** (the y-axis is hidden), as on the slide, so compare cards by their percentages, not by line slope.
- **A type the SQL emits but no card shows raises** in `_prepare_data()`, rather than silently disappearing from the screen.
- **Card styling** is keyed CSS in `theme.py` (`ksh_card_*`, `ksh_hl_*`, `ksh_head_*`, `ksh_up_*`/`ksh_down_*`/`ksh_flat_*`, `ksh_grid_*`); see `docs/theme.md` for why the change colors can't use markdown `:green[]`.
- **PDF export**: one landscape page in the slide's layout: two rows of credit cards, then the NOCE card, each row under a section label. Card positions are figure fractions (`_PDF_*` constants); the card boxes sit at `zorder=-1`, or their fill covers the charts.
- **Excel export**: one `chart_data` sheet: the credit types plus a credit total by Fall with the % change, then the NOCE row.

Widget prefix: `"ksh_"`

## SCFF Awards – MIS FA Submitted (`mis_fa_submitted_scff.py`)

> **Hidden since 2026-12.** This tab and the other three SCFF tabs (`mis_sp_submitted_scff.py`, `mis_sp_current_scff.py`, `cte_sx_submitted_scff.py`) are commented out of `TABS` and `home_config.py`, and their 7 datasets carry `skip_refresh: True`. The modules, SQL and tests stay, so the tabs can come back. To restore them, uncomment the imports, the `TABS` rows and the Home cards together (a card whose tab is gone breaks when clicked), then remove the 7 `skip_refresh` flags. The notes below describe the tab as it was.

The tab reconciles the SCFF file CCCCO sends back against our MIS FA submission, award type by award type. The CCCCO SCFF metric definitions count Pell recipients as SF21 `GP` and Promise Grant (CCPG) recipients as SF21 `BA`/`B1`/`B2`/`B3`/`BB`/`BC`/`BD`, each with an SF22 amount > 0, as one headcount per student. They don't rank one CCPG method above another.

- **Reconcile on the award-type rows** ("FA Submitted File Match Counts": ccpg, pell, other) against "SCFF File Counts". Those rows, and each expanded sub-table's Total, count every student once.
- **Expanded description rows count the students who received that award**, from all of the award type's records: a student with both CCPG Method B and Method C appears in both rows, so the rows can add up to more than the Total (ACYR 220 ccpg: 11,871 + 8,719 vs 19,945, with 645 holding both). Until 2026-10-28 each student was counted under one description picked by row order, which undercounted stacked "other" grants (Cal Grant B showed ~1,600 of 4,767) and moved between queries.
- The "Counts by Award Type and DICD Code" table counts records, not students: a student with awards in three terms counts three times.

## Admin authentication (`auth.py`, `admin_config.py`)

Protected tabs (currently Mail Admin) require a password before access. The system:

1. **`admin_config.py`** — `PROTECTED_TABS` set defines which tab labels require authentication
2. **`auth.py`** — `render_admin_hub()` shows the admin tab selector after password check. Password stored in `.streamlit/secrets.toml` under `[admin]` section: `password = "your-password"`
3. **`streamlit_app.py`** — splits `TABS` into public and admin lists. Admin button appears in the sidebar below the author line. `on_change` callback on the project dropdown exits admin mode automatically.

Session state keys: `_admin_mode`, `_admin_authenticated`, `_admin_selected_tab`

**Adding a new admin-protected tab**: Add the tab label string to `PROTECTED_TABS` in `admin_config.py`.

## Class Schedule Heatmap drill-down

The heatmap tab (`class_schedule_heatmap.py`) shows section counts by day/time. Below each heatmap, an expander with dropdown selectors (Campus+Day or Day+Hour depending on chart type) lets users drill into a specific cell combination. `_render_drilldown()` shows 4 tables: top 10 Divisions, top 10 Departments, top 10 Subjects, and full Modality breakdown — each with enrollment count and percentage. CRN deduplication (`drop_duplicates(subset=["crn"])`) is applied before aggregation to avoid inflated counts from multiple meeting rows per section.

Widget prefix: `"csh_"`

## Sidebar download exports

Tabs with PDF export (Fast Facts, Class Schedule Heatmap, Seat Count Report, KPI - Persistence, KPI - 1st Time Applied to Enrolled, KPI - Dual Enrollment, KPI - Student Headcount by Type, all BOT tabs) use `st.sidebar.download_button()` to offer a PDF download. The BOT tabs and all four KPI tabs also show a `Download Excel` button directly below `Download PDF`; each button downloads only the current tab as one `.xlsx` workbook with a single `chart_data` worksheet, not the all-BOT workbook produced by `src.pipeline.bot_excel_export`.

The KPI tabs build their Excel from the underlying chart data via the generic `ExcelSection` / `sections_to_excel_bytes` / `EXCEL_MIME` building blocks in `bot_excel_helpers.py` (these are not BOT-specific — only `generate_bot_excel` and `standard_bot_excel_sections` are). Each KPI tab has a small `_build_excel_sections()` + `_generate_excel()` pair and follows the same `cached_excel_bytes("<prefix>", (id(df),), ...)` / `clear_excel_cache("<prefix>")` pattern as the PDF cache. The exported tables: Persistence → overall rates + counts per campus/term; 1st Time Applied to Enrolled → per-student-type rows plus the computed Overall rows; Dual Enrollment → count by academic year × campus; Student Headcount by Type → the credit types plus a credit total, then the NOCE row, by Fall.

For BOT-specific PDF/Excel generator details (paper coordinates, layout gotchas, font sizes), see `docs/bot-tabs.md`.

**Critical ordering rule**: The download button block **must run after the query block**, not before it. Streamlit executes top-to-bottom; if the download check (`if "key" in st.session_state`) runs before the query block that sets that key, the buttons won't appear on the same run as the query — they only show after navigating away and back.

```python
# CORRECT — download block after query block
query_btn = st.sidebar.button("Query", key="xx_query_btn")

if query_btn:
    # ... fetch data, store in st.session_state["xx_data"] ...

if "xx_data" in st.session_state:
    st.sidebar.download_button("Download PDF", data=..., key="xx_pdf_btn")
    st.sidebar.download_button("Download Excel", data=..., key="xx_excel_btn")
```

**Memoize download bytes per filter combination**: `st.download_button` registers `data` in an in-memory media-file store keyed by a content hash, then hands the browser a URL like `/media/<hash>.pdf`. Matplotlib **embeds a creation timestamp in every PDF**, so calling the generator on each rerun (every sidebar widget change triggers one) yields different bytes → different hash → the URL the browser is about to fetch is already invalid. The browser then silently saves Streamlit's 404 HTML response under the `.pdf` filename, producing the "downloaded an HTML file" symptom. Use `cached_pdf_bytes()` / `clear_pdf_cache()` and `cached_excel_bytes()` / `clear_excel_cache()` from `src/scripts/pdf_cache.py` for new download-enabled tabs; the Query handler should clear the cache so a fresh fetch triggers fresh download files. `seat_count_report.py` has an equivalent custom cache pattern because its PDF key depends on cascading filter state.

**PDF rendering approach**: Use matplotlib (not kaleido/plotly `to_image()`). Kaleido 1.x launches a Chrome process to render images, which is slow and causes a visible Chrome window to flash on macOS. Matplotlib renders natively with no browser dependency. Two patterns exist:
- **Table-based**: `ax.table()` renders a DataFrame as a table on a matplotlib axes. Good for small/medium tables. See `fast_facts.py` and `class_schedule_heatmap.py`.
- **Row-by-row drawing**: For long banded reports that span many pages, draw each row with `ax.text()` and `Rectangle` patches directly on a full-page axes (`ax.set_xlim(0, PAGE_W)`). This avoids clipping — rows flow continuously across pages. See `seat_count_report.py` (`_generate_pdf`).

**Page layout**: Use a fixed page size (e.g. `8.5 x 11` portrait for tables, `11 x 8.5` landscape for charts) and position content with `fig.subplots_adjust()` margins. Do **not** use `tight_layout()` or `bbox_inches="tight"` — these shrink-wrap the figure to the content, leaving no room for headers/footers and causing overlaps. Content should fit within the page margins, not fill the entire page.

**Tab title header**: Every exported PDF must include the tab title (e.g. "Fast Facts", "Class Schedule Heatmap") as a `fig.suptitle()` on the first page. This makes it clear which tab the PDF came from when printed or shared.

**Page footer**: Every PDF page must include a footer via `_add_pdf_footer(fig)` called before each `pdf.savefig()`. The footer has the app URL (`https://nocccd.streamlit.app/`) left-justified and the author (`Author: Jihoon Ahn  jahn@nocccd.edu`) right-justified, both in small grey font (`fontsize=7, color="grey"`).
