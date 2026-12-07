# Pipeline (`src/pipeline/`)

ETL flow that extracts Oracle data, writes local `.hyper` files, and publishes them to Tableau Cloud.

## Pipeline flow

1. **`config.py`** — defines datasets: name → SQL file + value list + `param_name` + `db_section`. Each dataset stores its values under a semantic key (e.g. `mis_acyr_id`, `acyr_code`, `fisc_year`) and `param_name` tells extract.py which key to read. A dataset may also carry reference-only values under `ref_<param_name>` (the BOT datasets' `ref_acyr_code`, see `docs/bot-tabs.md`); they are extracted exactly like the main values — the distinction only matters to the consumers. BOT target datasets also extract the Vision 2030 plan years (`config.target_acyrs`: 2022 → latest window year, capped at `BOT_TARGET_END_ACYR` = 2029). The full value list is `config.extract_values(name)`.
2. **`extract.py`** — reads SQL, resolves values via `config.extract_values(name)`, expands `IN (:t1...)` or loops single-param SQL, queries Oracle, writes `.hyper` via `pantab.frame_to_hyper()`
3. **`publish.py`** — uploads `.hyper` to "Streamlit Data" project on Tableau Cloud; also has `download_hyper()` which downloads `.tdsx`, extracts `.hyper` from the ZIP
4. **`run.py`** — CLI orchestrator, reads Tableau credentials from `.streamlit/secrets.toml`

## Scheduled refresh & failure isolation

The daily refresh runs on an always-on **Windows** box under Task Scheduler, live since 2026-08-01 (`docs/windows-scheduling.md`). Its wrapper first runs `git pull --ff-only`, so dataset and SQL changes merged to `main` reach the next run with no manual step (a failed pull is non-fatal: it logs `[git] WARNING` in the Windows log and the run uses the code already on disk; a changed `requirements.txt` is flagged, not installed — run that `pip install` on the box by hand), then `python -m src.pipeline.run` with no arguments, which selects every dataset whose config lacks `skip_refresh: True`. Runs took 143–197 min in July 2026 and longer since; the observed start and end times, and the headroom they leave under the 5 h watchdog below, are kept in one place: the Goal section of `docs/windows-scheduling.md`.

The KPI - Persistence extracts are normally taken before their MVs' 09:00 refresh, so that tab shows the previous day's MV; the timing and the one window where its two extracts can come from different days are in `docs/deferred.md` #8.

Before the cutover the refresh was a launchd agent on the author's Mac (`docs/macos-scheduling.md`), now retired; the July 2026 incidents below happened there.

`run.py` has three guards, all added after a July 2026 post-mortem:

- **Preflight** — probes each distinct `db_section` once with `SELECT 1 FROM dual` before extracting. Off VPN the DSN does not resolve and every dataset fails identically; probing once turns 28 duplicate stack traces into one line per section. A section that fails is skipped while other sections still run. Bypass with `--no-preflight`.
- **Per-dataset isolation** — each dataset runs in its own `try`/`except`; one failure no longer aborts the rest. Failures are reported as one line (Oracle puts the actionable `ORA-xxxxx` first) and summarized at the end. *Before this, a single unreachable DSN on the first dataset meant a run that published nothing at all — which is what happened on 12 of the 24 days from 2026-06-25 to 07-18.*
- **Watchdog** — `--timeout` (default 5h) hard-aborts the process via `os._exit`. This must be `os._exit` from a separate thread: a thread blocked inside the Oracle client's C code never returns to the interpreter, so exceptions and signals are never delivered. On 2026-07-18 a mid-run VPN drop left the process blocked in `recv()` for 93 hours, and because **launchd will not start a second instance of a label that is still running**, the next four scheduled refreshes never fired.

Exit codes: `0` all datasets succeeded · `1` some failed or were skipped · `2` unknown dataset name · `3` no section reachable · `75` watchdog abort.

**Connection timeouts are thick-mode-limited.** `libs/sql.py` passes `tcp_connect_timeout` and `expire_time`, but these only bind in *thin* mode. This project runs thick (an Instant Client is present), and a measured probe against an unroutable host with `tcp_connect_timeout=5` still failed at exactly 60.0s — the client's own default. Connects are therefore bounded at 60s either way, but **reads on an already-established socket are not bounded at all**, which is the hang above. Bounding those needs `SQLNET.RECV_TIMEOUT` in a `sqlnet.ora` (machine config outside this repo) and risks killing legitimate long queries — `bot_goal4_xfer_ready` alone runs 11–12 min between round trips. The watchdog is the guard that actually covers this case.

## SQL parameterization

Three patterns are supported by `extract.py`:
- **Unparameterized** (small dimensions pulled whole): no binds at all. The config entry omits `param_name` and sets **`"unparameterized": True`**. `term_calendar` is the only one today.
- **Multi-acyr**: SQL uses `IN (:t1...)`. The placeholder list is expanded to match the number of values via case-insensitive regex substitution (`re.IGNORECASE`). SQL files may use uppercase `IN` or lowercase `in` — both work, and the count is rebuilt from the config value list, so the SQL can hardcode any starter count (e.g. `IN (:t1,:t2)`). `enrollment_dashboard` uses this to limit its enrichment query to the two terms being compared.
- **Single-acyr**: SQL uses a single named bind like `:mis_acyr_id`. The runner detects this (no `IN` expansion match) and loops over each value, concatenating results.

`extract.py` dispatches on the `IN (:t1` pattern (multi vs single). A SQL file's parameterization style plus its config entry are the single source of truth — no per-caller flag.

### Unparameterized datasets

**Pulling a whole table is an explicit opt-in, never inferred from a missing `param_name`.** A config entry with neither `param_name` nor `"unparameterized": True` raises immediately. This matters because the natural way to add a dataset is to copy an existing entry, and dropping the `param_name` line while editing is easy — if absence implied "pull everything", that typo would ship every row of every term to the app with no error, exactly the unfiltered-data case this repo forbids. Setting both keys is also an error.

For an unparameterized dataset, `extract.py` scans the SQL for a stray `:bind` placeholder and raises if it finds one — catching a file that *should* have been parameterized but whose config lost its `param_name`. This is the mirror of the no-op assertion on `IN (:t1)` expansion. The scan strips `--` comments, `/* */` blocks, and `'single-quoted literals'` first, so prose like `1:many` in a SQL header and Oracle format masks like `'HH24:MI:SS'` are not mistaken for binds. `tests/test_extract.py` pins all four cases plus the config invariant.

Consumer side: `_download_and_read(dataset_name)` with no `filter_col` returns the extract whole. `filter_col` and `values` must be passed together or both omitted — supplying one without the other raises, so a fetcher that loses its column name in a refactor fails instead of silently shipping the full extract to a tab.

**Bind variable arithmetic gotcha**: Avoid `:acyr_code + 1` when the target column is VARCHAR2. The Python-bound `:acyr_code` is VARCHAR2; `+ 1` forces an implicit conversion to NUMBER, and Oracle then applies another implicit conversion to the compared column — **disabling index use and causing full table scans**. Use `TO_CHAR(TO_NUMBER(:acyr_code) + 1)` to keep both sides VARCHAR2 explicitly. See `bot_goal2_wage_denom.sql` for a working example.

**Choosing db_section for performance**: When a query joins tables across REPT and DWHDB, prefer the `db_section` that **minimizes dblink traversal**. For example, `bot_goal2_wage_denom` uses `db_section: "dwhdb"` because it needs `dwh.scff_xfer` (local to DWHDB) plus Banner tables (accessible via `@banner.nocccd.edu` dblink). Running it from REPT with `@dwhdb.nocccd.edu` for the fact table ran for 17+ hours before timing out; running from DWHDB with the dblinks pointing to Banner ran in minutes. The dblink direction matters because Oracle's filter pushdown is sometimes one-way.

**Student ethnicity comes from `edw_prod.dim_student`, not the Banner function.** The BOT queries and `fast_facts_stu` build `race_description` from `ds.ipeds_ethnicity` via `LEFT JOIN edw_prod.dim_student@dwhdb.nocccd.edu ds` (plain `edw_prod.dim_student` in the DWHDB query `bot_goal2_wage_denom`). They used to call `baninst1.fz_get_student_ipeds_ethnicity(pidm)` inside a 9-branch `CASE`, which re-ran the function, and the Banner race lookup behind it, up to 9 times per *registration row*: about 2.6M PL/SQL calls for one acyr of `bot_goal1_students`. dbt's `int_ethnicity` uses the same IPEDS rules. On 2026-12-07 it matched the function for every 2020 and 2026 registrant and every ADT graduate; of 18,886 SCFF transfer students it differed on 1. A full acyr 2026 `bot_goal1_students` run gave identical counts for all nine groups either way. `dim_student` holds only people with `sfrstca` rows, but every acyr 2012–2026 registrant is in it except one in 2023. Keep the `CASE` on the one-letter code rather than using `ipeds_ethnicity_description`, which fills missing values with `'Unknown'` instead of `'Unreported'` and would split a chart series. Two trade-offs: these extracts now need the REPT→DWHDB link, and ethnicity is as of the last nightly dbt build. That build rebuilt `dim_student` 07:13–07:31 on 2026-12-07, close to the 08:00 refresh, so a late build can fail these extracts with ORA-00942. `fast_facts_emp` still calls the function, because `dim_student` only holds people with registration records and ~44% of employees aren't in it. `enrollment_dashboard` (`dwh.fz_…`) is left alone because it's already broken: its driving MV was dropped.
