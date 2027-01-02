# PROGRESS.md — Architectural & Interface Log

Append-only log of completed tasks, architectural decisions, public interfaces, and verification conventions for downstream agents.

---

## Architecture Overview

* **`src/focused_financial/engine/` (Pure Python Domain Core):** Self-contained investing rules, SEC EDGAR HTTP client & gzip cache, XBRL/R-page financial statement extractors, company classification, mandatory eligibility gates, 10-year FCFE DCF & DDM valuation engine, 100-point investability ranking, dividend ETF screening (SCHD, VIG, VYM), qualitative judgment & management tracker, Markdown worksheet exporter, and SQLite persistence. Zero Tkinter or GUI imports.
* **`src/focused_financial/ui/` (Thin Tkinter / `ttk` Desktop Presentation Layer):** Dark-themed native desktop UI with Single-Company Analyzer, S&P 500 & Investability Ranking, Dividend ETFs, Judgment & Management, Embedded Matplotlib Charts, and Rules/Settings views. Uses background worker threads + `queue.Queue` + `root.after(...)` polling to keep the UI responsive and thread-safe.
* **`src/focused_financial/app.py` (Composition Root & Entrypoint):** Handles PyInstaller frozen vs. source path resolution, CLI flags (`--headless-smoke`), dependency wiring, and Tkinter root startup.
* **`packaging/`:** Version-controlled PyInstaller `.spec` build configuration and desktop assets for producing standalone Windows `FocusedFinancial.exe` binaries requiring no Python installation.
* **`tests/`:** Automated offline `pytest` unit/integration suites plus AST clean-code and architectural boundary guardrails (`tests/test_architecture_guardrails.py`).

## Legacy Prototype Note

* Existing root prototype files (`main.py`, `get_data.py`, `process_data.py`, `graph.py`, `edgarScraper/`, `graphDisplay/`, `notes.txt`, `requirements.txt`) predate this architecture and will be retired or archived during the Milestone 1 foundation tasks.

## Build, Lint, Test & Packaging Conventions

* Lint & Complexity: `.venv\Scripts\python.exe -m ruff check src tests`
* Format Check: `.venv\Scripts\python.exe -m ruff format --check src tests`
* Type Check: `.venv\Scripts\python.exe -m mypy src`
* Full Test Suite: `.venv\Scripts\python.exe -m pytest -v`
* Build Standalone `.exe`: `.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean packaging/focused_financial.spec`
* Smoke Test `.exe`: `dist\FocusedFinancial.exe --headless-smoke`

---

## Task Log

### Process Bootstrap — Establish autonomous GitHub-issue workflow & product specification
* **Date:** 2026-12-30
* **Changes:**
  * Added `AGENTS.md` and `CLAUDE.md` defining Planner/Worker GitHub Issue workflow, Pythonic clean-code rules (<= 35-line functions, cohesive classes, strict `mypy` typing, `ruff` complexity checks, AST architectural guardrails), Tkinter boundary isolation, and PyInstaller standalone executable standards.
  * Added `.github/ISSUE_TEMPLATE/agent-task.md` canonical issue schema.
  * Initialized `PROGRESS.md` architectural and interface log.
  * Authored comprehensive product & architecture specification in `README.md` with Mermaid architecture, pipeline, concurrency, schema, and workflow diagrams.
* **Public Interfaces / Packages Available:**
  * Process & specification complete; package scaffolding (`pyproject.toml`, `src/focused_financial/`, `tests/`, `packaging/`) queued for Milestone 1 GitHub Issues.

### Issue #4 — Bootstrap `pyproject.toml`, `src/focused_financial` skeleton, and retire legacy prototype files
* **Date:** 2026-12-30
* **Changes:**
  * Removed remaining legacy root prototype file (`requirements.txt`; earlier Dash/Excel scripts already retired on `main`).
  * Added `pyproject.toml` configuring `setuptools` `src/` package layout (`focused-financial==0.1.0`, `requires-python >= 3.11`), lean runtime deps (`requests`, `yfinance`, `matplotlib`), dev toolchain (`pytest`, `ruff`, `mypy`, `pyinstaller`, `types-requests`), Ruff rules (`E/W/F/I/B/UP/SIM/C901/PLR0912/PLR0913/D`, `max-complexity = 8`, `max-args = 5`, Google docstrings), strict `mypy`, and `pytest`.
  * Created package skeleton: `src/focused_financial/__init__.py` (`__version__ = "0.1.0"`), `src/focused_financial/engine/__init__.py`, and `src/focused_financial/ui/__init__.py`.
  * Added `tests/test_bootstrap.py` verifying package version, required workflow state files, and legacy prototype retirement.
* **Public Interfaces / Packages Available:**
  * `focused_financial` (`__version__: str = "0.1.0"`)
  * `focused_financial.engine` (pure domain package root)
  * `focused_financial.ui` (Tkinter presentation package root)
  * Editable `.venv` dev environment verified with `ruff`, `mypy`, and `pytest`.

### Issue #5 — Add automated AST architecture and clean-code guardrail tests
* **Date:** 2026-12-30
* **Changes:**
  * Added `tests/test_architecture_guardrails.py` mechanically auditing all `.py` modules under `src/focused_financial/` via Python's `ast` module.
  * Enforces five mandatory rules on every `pytest` run: zero Tkinter/UI imports in `src/focused_financial/engine/` (absolute and relative), zero direct `sqlite3` imports in `src/focused_financial/ui/`, hard 35-line executable body cap per function/method (excluding docstrings, comments, and blank lines), hard 350-line module size cap, and `from __future__ import annotations` presence on all non-empty modules.
  * Added synthetic self-tests confirming every violation detector triggers on regressions while allowing compliant 35-line functions with docstrings and blank lines.
* **Public Interfaces / Test Guardrails Available:**
  * `tests/test_architecture_guardrails.py` (`find_forbidden_imports`, `count_function_code_lines`, `find_oversized_functions`, `check_module_size`, `has_future_annotations`) — runs automatically in `pytest -v`.

### Issue #6 — Implement frozen-aware runtime path resolver and settings loader (`engine/paths.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/paths.py` providing frozen `RuntimePaths` (with `ensure_writable_dirs`), injectable `PathResolveContext`, and deterministic `resolve_runtime_paths` supporting `FOCUSED_FINANCIAL_DATA_DIR`, frozen portable sibling `data/`, frozen standard `%LOCALAPPDATA%\FocusedFinancial\` (never inside `sys._MEIPASS`), and source `<repo>/data/` modes.
  * Added atomic UTF-8 JSON settings helpers (`load_settings`, `save_settings`) with safe recovery on missing/corrupt files, plus `resolve_edgar_identity` honoring `EDGAR_IDENTITY` over `settings.json`.
  * Added `tests/test_paths.py` covering all four path resolution modes, `_MEIPASS` separation, directory creation, atomic settings persistence, and EDGAR identity precedence.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.paths`: `RuntimePaths`, `PathResolveContext`, `resolve_runtime_paths`, `load_settings`, `save_settings`, `resolve_edgar_identity`, and path/env constants.

### Issue #7 — Implement core numeric, date, and JSON serialization helpers (`engine/util.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/util.py` implementing strictly typed UTC/date helpers (`utcnow`, `utcnow_iso`, `parse_iso_datetime`, `parse_date`, `days_between`, `one_year_before`), numeric guards & financial math (`is_number`, `safe_div`, `clamp`, `floor_cents`, positive-endpoint `cagr`), USD/percent/multiple formatters (`fmt_money`, `fmt_pct`, `fmt_ratio`), and recursive `json_safe` sanitization (converting dataclasses, Enums, dates, and mapping `NaN`/`Inf` to `None`).
  * Added `tests/test_util.py` covering `bool`/`NaN`/`Inf` guards, IEEE-754 `floor_cents` precision boundaries, invalid CAGR endpoints, naive vs. aware ISO datetimes, formatting, and recursive `json_safe` serialization.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.util`: `utcnow`, `utcnow_iso`, `parse_iso_datetime`, `parse_date`, `days_between`, `one_year_before`, `is_number`, `safe_div`, `clamp`, `floor_cents`, `cagr`, `fmt_money`, `fmt_pct`, `fmt_ratio`, `json_safe`.

### Issue #8 — Define immutable domain models, enums, and exceptions (`engine/errors.py`, `engine/models.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/errors.py` defining narrow domain exceptions inheriting from `FocusedFinancialError` (`SecClientError`, `AnalysisError`, `ValuationError`, `ValidationError`, `StorageError`).
  * Added `src/focused_financial/engine/models.py` defining canonical `StrEnum` states (`CompanyKind`, `GateStatus`, `DecisionCode`, `ManualSection`, `TrendDirection`, `ConvictionLevel`) and `@dataclass(frozen=True)` contracts (`MosPolicy`, `FilingRef`, `GateResult`, `DecisionOutcome`, `AnalysisSummary`, `ManualEntry`, `JudgmentRecord`, `IndexMemberRecord`) using immutable `tuple` sequence defaults.
  * Added `tests/test_models.py` verifying exception hierarchy, enum wire values, frozen immutability, and `asdict` / `json_safe` compatibility.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.errors`: `FocusedFinancialError`, `SecClientError`, `AnalysisError`, `ValuationError`, `ValidationError`, `StorageError`.
  * `focused_financial.engine.models`: `CompanyKind`, `GateStatus`, `DecisionCode`, `ManualSection`, `TrendDirection`, `ConvictionLevel`, `MosPolicy`, `FilingRef`, `GateResult`, `DecisionOutcome`, `AnalysisSummary`, `ManualEntry`, `JudgmentRecord`, `IndexMemberRecord`.

### Issue #9 — Implement centralized investing policy constants and immutable `AppConfig` (`engine/config.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/config.py` centralizing all binding financial-strength gate limits (Ordinary `4.0x`, REIT R1–R4, Bank K1–K4), governance gate bounds, Big Five & Section 14 red-flag thresholds, CAPM/DDM/Town/Bear-Bull valuation defaults, immutable `MOS_POLICIES` (`MappingProxyType`), SEC fair-access rate-limit/TTL constants, and dividend screening thresholds with inline rationale comments.
  * Implemented immutable `@dataclass(frozen=True) class AppConfig` and `load_app_config(paths, env)` supporting safe environment overrides (`FOCUSED_FINANCIAL_*`) and `resolve_edgar_identity`.
  * Added `tests/test_config.py` verifying constant values, `MOS_POLICIES` and `AppConfig` immutability, valid env overrides, and graceful invalid-env fallbacks.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.config`: `AppConfig`, `load_app_config`, `MOS_POLICIES`, `DDM_KINDS`, and centralized rule/freshness/rate-limit constants.

### Issue #10 — Implement SQLite WAL schema and core analysis/manual/cache store (`engine/db.py`, `engine/store.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/db.py` defining `EXPECTED_TABLES`, WAL-mode `DDL` across all 7 tables (`analyses`, `analysis_log`, `manual_inputs`, `index_members`, `dividends`, `filing_cache`, `judgments`) with indexes, and `SqliteDatabase` transactional context manager wrapping `sqlite3.Error` into `StorageError` with rollback safety.
  * Added `src/focused_financial/engine/store.py` implementing `AnalysisStore` (no global singletons) covering analysis upserts with change-only `analysis_log` appends, non-logging `update_scores`, listing/streaming/deleting analyses, `ManualSection`-validated filing-pinned manual overrides, and extracted `filing_cache`.
  * Added `tests/test_store.py` verifying WAL mode, all 7 tables, transaction rollbacks, `StorageError` wrapping, change-only decision logging, `json_safe` sanitization, manual override validation, and filing cache round-trips.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.db`: `EXPECTED_TABLES`, `DDL`, `SQLITE_TIMEOUT_SECONDS`, `SqliteDatabase`.
  * `focused_financial.engine.store`: `AnalysisStore` (`save_analysis`, `get_analysis`, `list_summaries`, `delete_analysis`, `iter_results`, `update_scores`, `history`, `get_manual`, `set_manual`, `clear_manual`, `get_filing_cache`, `set_filing_cache`).

### Issue #11 — Implement index, dividend, and append-only judgment store plus `Store` facade (`engine/screening_store.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/screening_store.py` providing frozen `DividendListWrite`, `ScreeningStore` (index constituent replacement/summary, dividend merge/replace, atomic 3-table `save_dividend_list`, and append-only qualitative judgments with SQL window-function top-2 `latest_judgments` and deletion), and unified `Store(db_path)` facade composing `db`, `analyses`, and `screening`.
  * Re-exported `Store` from `src/focused_financial/engine/__init__.py`.
  * Added `tests/test_screening_store.py` verifying index membership, dividend merge/replace, atomic 3-table rollback via SQLite trigger, append-only judgment ordering/top-2 windowing/deletion, and unified `Store` composition.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.Store` (composed facade: `.db`, `.analyses`, `.screening`)
  * `focused_financial.engine.screening_store`: `DividendListWrite`, `ScreeningStore`, `Store`.

### Issue #12 — Wire composition root (`app.py`, `__main__.py`) and `--headless-smoke` CLI verification
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/app.py` implementing frozen `CliOptions`, `parse_args`, frozen `AppContext`, `build_app_context` (resolving paths, creating writable directories, loading `AppConfig`, initializing `Store`), `run_headless_smoke` (verifying all 7 SQLite tables and `sec_cache/` directory), and `main`.
  * Added `src/focused_financial/__main__.py` enabling `python -m focused_financial`.
  * Added `tests/test_app_smoke.py` covering CLI parsing, error exits, in-process smoke pass/failure, and subprocess `python -m focused_financial --headless-smoke --data-dir <tmp_path>`.
  * Verified live CLI smoke execution (`Focused Financial 0.1.0 headless smoke OK ...`, exit code `0`).
* **Public Interfaces / Modules Available:**
  * `focused_financial.app`: `CliOptions`, `AppContext`, `parse_args`, `build_app_context`, `run_headless_smoke`, `main`, `EXIT_OK`, `EXIT_FAILURE`.
  * CLI entrypoint `python -m focused_financial [--headless-smoke] [--data-dir <path>]`.
  * Milestone 1 (`epic:bootstrap-foundation`) complete across foundation, AST guardrails, config, SQLite persistence, and CLI smoke entrypoint.

### Issue #22 — Implement rate-limited, gzip disk-cached SEC EDGAR client (`engine/sec_client.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/sec_client.py` implementing narrow exceptions (`SecNotFoundError`, `IdentityMissingError`), frozen `HttpResponse`, `HttpTransport` protocol + `RequestsTransport`, thread-safe `_RateLimiter` (<= 10 req/s), atomic SHA-1 `.gz` disk caching with TTL/force/bypass and oldest-first `prune_cache`, and `SecClient` (`get_bytes`, `get_text`, `get_json`, `prune_cache`) with bounded 429/5xx exponential backoff retries.
  * Added `tests/test_sec_client.py` covering missing identity rejection, fake-clock rate-limit spacing, gzip cache hit/TTL expiry/force/`cache=False`, 404 vs. 429/503 retries, and oldest-first cache eviction.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.sec_client`: `SecClient`, `HttpResponse`, `HttpTransport`, `RequestsTransport`, `SecNotFoundError`, `IdentityMissingError`.

### Issue #23 — Implement SEC HTML plain-text extraction and snippet helpers (`engine/text.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/text.py` implementing `html_to_text` (stripping `<script>`, `<style>`, and `<ix:header>` hidden iXBRL blocks, decoding entities, normalizing typographic quotes/dashes/spaces, and collapsing whitespace), word-trimmed `snippet`, and bounded `sentence_around`.
  * Added `tests/test_text.py` covering hidden block stripping, HTML entities, punctuation normalization, word-boundary clipping with ellipses, and sentence boundary isolation.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.text`: `html_to_text`, `snippet`, `sentence_around`, `DEFAULT_SNIPPET_WIDTH`, `DEFAULT_SENTENCE_LIMIT`.

### Issue #24 — Implement ticker normalization, CIK lookup, and SEC filing discovery (`engine/filings.py`)
* **Date:** 2026-12-30
* **Changes:**
  * Added `src/focused_financial/engine/filings.py` implementing `TickerNotFoundError`, `normalize_ticker`, `is_valid_ticker`, frozen `Filing` (with `accession_nodash`, `directory_url`, `url`, `index_url`, `to_ref`), `lookup_cik` (handling dot/hyphen/compact share-class matches), `get_submissions`, `latest_filings` (covering `10-K`/`10-KT`/`10-K405`, `10-Q`/`10-QT`, `DEF 14A`/`DEF 14C` across recent and up to 4 overflow archive blocks), `latest_financial_filing`, and `company_profile`.
  * Added `tests/test_filings.py` with offline routed `SecClient` fixtures testing ticker normalization/validation, `BRK.B`/`BRKB` CIK matching, missing ticker errors, archive pagination, `latest_financial_filing`, and profile extraction.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.filings`: `Filing`, `TickerNotFoundError`, `normalize_ticker`, `is_valid_ticker`, `lookup_cik`, `get_submissions`, `latest_filings`, `latest_financial_filing`, `company_profile`.

### Issue #25 — Implement XBRL `CompanyFacts` accessor and TTM window builder (`engine/xbrl.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/xbrl.py` implementing frozen `Fact` (`is_instant`, `duration_days`, `is_annual`), `TTMWindow` (`describe`), `TTMValue`, and cached `CompanyFacts` supporting `us-gaap` and `dei` namespaces, 10-K/10-Q filtering with latest-filed restatement precedence, `raw_facts` (for split detection), `facts`, `annual`, `instants`, `instant_at`, `latest_instant`, `flow_at`, `fiscal_year_label`, and `ttm` (`FY + YTD - prior YTD`, 10-K-only fallback, and conservative missing-prior-YTD mode).
  * Added `tests/test_xbrl.py` testing restatement precedence, non-periodic form filtering, 10-K vs. `FY + YTD - prior YTD` TTM math, conservative vs. incomplete missing-prior-YTD behavior, multi-concept priority fallback, instant tolerance matching, and DEI share lookup.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.xbrl`: `COMPANY_FACTS_URL`, `Fact`, `TTMWindow`, `TTMValue`, `CompanyFacts`.

### Issue #26 — Implement SEC `FilingSummary.xml` and R-page statement parser (`engine/statements.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/statements.py` defining frozen `Column`, `Segment`, `Row` (`qname`, `is_standard`, `is_abstract`, `is_total`, `segments`), and `Statement` (`column_index`), plus `parse_header_date`, `parse_number`, `parse_r_file` (handling unit scales, footnote colspans, multi-row month-span headers, `defref_` standard/extension concepts, and dimensional segment headers), `find_statement` (ranking `FilingSummary.xml` face reports while excluding parenthetical/supplemental tables), and `statement_period`.
  * Added `tests/test_statements.py` with offline `FilingSummary.xml` and `R*.htm` fixtures verifying unit scaling, negative parentheses, extension concepts, segment headers, parenthetical filtering, and multi-row headers.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.statements`: `Column`, `Segment`, `Row`, `Statement`, `parse_header_date`, `parse_number`, `parse_r_file`, `find_statement`, `statement_period`.

### Issue #27 — Implement company scope classifier, sector map, and commodity detector (`engine/classification.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/classification.py` implementing frozen `Classification` (`kind`, `label`, `sector`, `commodity`, `notes`), GICS-style `sector_from_sic`, SIC-based `commodity_exposure` (oil/gas, refining, mining, fertilizers, steel, aluminum, resins, pulp/paper), 10-K `text_flags` (equity vs. mortgage REIT, bank holding company, insurer), and `classify` routing all 6 `CompanyKind` scopes.
  * Added `tests/test_classification.py` covering ordinary companies, missing/malformed SICs, equity vs. mortgage REIT disambiguation, banks/bank holding companies, insurers, other financials, and commodity producer detection.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.classification`: `Classification`, `COMMODITY_SIC`, `sector_from_sic`, `commodity_exposure`, `text_flags`, `classify`.

### Issue #28 — Implement balance-sheet debt extraction and XBRL debt fallback (`engine/debt.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/debt_models.py` defining frozen `DebtLine` and `DebtResult` dataclasses, US-GAAP borrowing/finance-lease concept taxonomies, `HOST_CURRENT_MAP`, row/long-term classifiers (`classify_debt_row`, `is_long_term_line`), and XBRL finance-lease presentation reconciliation (`latest_instant_on_or_before`, `collect_finance_leases`).
  * Added `src/focused_financial/engine/debt_xbrl.py` implementing non-overlapping XBRL total-debt extraction (`xbrl_debt_at`) and statement-vs-XBRL overlap/divergence cross-checks (`xbrl_overlap`).
  * Added `src/focused_financial/engine/debt.py` implementing 10-K iXBRL lease-presentation scanning (`finance_lease_presentation`), Section 7.7 face balance-sheet debt extraction with subtotal deduplication and segmented balance-sheet handling (`debt_from_balance_sheet`), and re-exporting the public debt API (`DebtLine`, `DebtResult`, `debt_from_balance_sheet`, `finance_lease_presentation`, `xbrl_debt_at`, `xbrl_overlap`).
  * Added `tests/test_debt.py` with offline unit tests covering face balance-sheet borrowing/lease summation, cash/operating-lease exclusion, subtotal deduplication, embedded vs. debt-included finance-lease reconciliation, zero-debt and segmented balance sheets, XBRL fallback (including carry-forward leases), and overlap/divergence warnings.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.debt`: `DebtLine`, `DebtResult`, `debt_from_balance_sheet`, `finance_lease_presentation`, `xbrl_debt_at`, `xbrl_overlap`.
  * `focused_financial.engine.debt_models`: `DebtLine`, `DebtResult`, `DEBT_CURRENT_CONCEPTS`, `DEBT_NONCURRENT_CONCEPTS`, `FINANCE_LEASE_CONCEPTS`, `DEBT_FACE_CONCEPTS`, `HOST_CURRENT_MAP`, `classify_debt_row`, `is_long_term_line`, `latest_instant_on_or_before`, `collect_finance_leases`.
  * `focused_financial.engine.debt_xbrl`: `xbrl_debt_at`, `xbrl_overlap`.

### Issue #29 — Implement TTM free cash flow extraction from statements and XBRL (`engine/cashflow.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/cashflow_models.py` defining frozen `FlowLine`, `AnnualCashFlow`, and `CashFlowResult`, US-GAAP CFO/SBC/capex concept taxonomies (including capitalized software, intangibles, and aggregate productive assets), investing/operating section parsing (`cashflow_sections`, `entity_capex_rows`), cash-outflow non-netting (`cash_outflow`), TTM roll-forward (`roll_ttm`), and FCF calculation (`compute_fcf`).
  * Added `src/focused_financial/engine/cashflow_xbrl.py` implementing `cash_flow_from_facts` (window-aligned XBRL TTM extraction for CFO, capex with aggregate productive-asset deduplication, SBC, and missing prior-YTD blockers).
  * Added `src/focused_financial/engine/cashflow.py` implementing `cash_flow_from_statements` (10-K-only and 10-K + newer 10-Q `FY + YTD - prior YTD` roll-forward, conservative `FY + YTD` mixed-capex reserve with warnings, entity-level capex fallback, and multi-year 10-K annual history) and re-exporting the public cash-flow API.
  * Added `tests/test_cashflow.py` with offline R-page and XBRL fixtures verifying 10-K-only FCF, software capex inclusion, asset-sale non-netting, 10-K + 10-Q TTM math, conservative mixed-capex reserve, missing newer 10-Q fallback trigger, SBC extraction, and XBRL aggregate deduplication & missing-prior blockers.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.cashflow`: `FlowLine`, `AnnualCashFlow`, `CashFlowResult`, `CFO_CONCEPTS`, `CAPEX_CONCEPTS`, `CAPEX_AGGREGATE`, `SBC_CONCEPTS`, `cash_flow_from_statements`, `cash_flow_from_facts`.
  * `focused_financial.engine.cashflow_models`: row classifiers (`is_capex_row`, `is_mixed_capex_row`, `is_sbc_row`), `cash_outflow`, `roll_ttm`, `compute_fcf`, `cashflow_sections`, `entity_capex_rows`, `keyed_rows`.
  * `focused_financial.engine.cashflow_xbrl`: `cash_flow_from_facts`.

### Issue #30 — Implement stock-split detection, annual history, and TTM items (`engine/history.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/history_concepts.py` centralizing US-GAAP/DEI flow and balance-sheet concept tuples (`ANNUAL_FLOW_SPEC`, `ANNUAL_INSTANT_SPEC`, `TTM_METRICS_SPEC`, `SPLIT_RATIOS`) plus forward/reverse stock-split detection (`detect_splits`) and cumulative restatement multiplier (`split_factor`) built on `CompanyFacts.raw_facts`.
  * Added `src/focused_financial/engine/history.py` implementing newest-first split-adjusted `annual_history` (including `ebit`, `free_cashflow`, `current_assets`, `current_liabilities`, `long_term_debt`, `equity`, `diluted_shares`, `bvps`, and `roe`), window-aligned `ttm_items` (including TTM revenue/operating income/interest/net income/EPS/SBC/dividends, YTD momentum, latest quarterly diluted shares, DEI cover shares, cash, and annualized quarterly DPS), and re-exporting `detect_splits`.
  * Added `tests/test_history.py` verifying 25-for-1, 2-for-1, and 1-for-10 reverse split detection, split adjustment of pre-split diluted shares/EPS/BVPS, newest-first multi-year ordering, ROE computation, and `ttm_items` extraction.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.history`: `detect_splits`, `annual_history`, `ttm_items`.
  * `focused_financial.engine.history_concepts`: US-GAAP/DEI concept priority tuples, `SPLIT_RATIOS`, `ANNUAL_FLOW_SPEC`, `ANNUAL_INSTANT_SPEC`, `TTM_METRICS_SPEC`, `detect_splits`, `split_factor`.

### Issue #31 — Implement 10-K cover share-class parser and governance scanner (`engine/governance_cover.py`, `engine/governance.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/governance_cover.py` defining frozen `ShareClass`, iXBRL cover-page share-class extraction (`cover_share_classes`, handling `scale`, comma-decimals, non-voting labels/titles, and non-common member filtering), `humanize_member`, `class_letter`, and `listed_class_tickers`.
  * Added `src/focused_financial/engine/governance_patterns.py` and `src/focused_financial/engine/governance_scan.py` implementing frozen `Signal` and `scan_text` covering `controlled_company`, `super_voting`, `low_vote`, `board_control`, `fixed_voting_power`, `dual_class`, and `non_voting_public`, with false-positive filters for negated/former structures, blank-check preferred, preferred-stock voting rights, 5%-holder share classes, and single-transaction voting pledges.
  * Added `src/focused_financial/engine/governance.py` defining `DETECTOR_VERSION`, frozen `GovernanceResult`, and `decide_governance` enforcing binding `FAIL` / `UNVERIFIED` / `PASS` rules and re-exporting the full governance API.
  * Added `tests/test_governance.py` covering iXBRL cover parsing, listed ticker pairs, all five binding `FAIL` triggers, `UNVERIFIED` multi-class and unreadable-10-K flows, and false-positive/context `PASS` filters.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.governance_cover`: `ShareClass`, `cover_share_classes`, `listed_class_tickers`, `humanize_member`, `class_letter`.
  * `focused_financial.engine.governance`: `DETECTOR_VERSION`, `Signal`, `GovernanceResult`, `scan_text`, `decide_governance`, plus `ShareClass`, `cover_share_classes`, `listed_class_tickers` re-exports.

### Issue #32 — Implement mandatory eligibility gates for Ordinary, REIT, Bank, and Governance (`engine/sector_gates.py`, `engine/gates.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/sector_gates.py` implementing filing-pinned staleness detection (`manual_state`, `parse_manual_float`), `reit_gate` (automatic `FAIL` for `CompanyKind.REIT_MORTGAGE`; R1–R4 threshold evaluation with staleness expiry for `CompanyKind.REIT`), and `bank_gate` (K1–K4 capital, liquidity, asset-quality, and downside scenario evaluation with staleness expiry).
  * Added `src/focused_financial/engine/gates.py` implementing frozen `OrdinaryGateInput`, `ordinary_gate` (unrounded `total_debt / positive TTM FCF <= 4.0x`, >200-day filing staleness, manual override & staleness handling, insurer/financial meaningfulness confirmation), `governance_gate` (requiring non-empty notes on fresh determinations and expiring on newer 10-K/proxy), `manual_basis_for_financial`, `manual_basis_for_governance`, and sector-gate re-exports.
  * Added `tests/test_gates.py` pinning the exact `4.0x` boundary (`4.0` passes, `4.004` fails), zero-debt non-positive FCF failure, filing & manual staleness expiry, insurer confirmation, Equity REIT R1–R4 & Mortgage REIT automatic `FAIL`, Bank K1–K4, and governance override note/staleness rules.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.sector_gates`: `manual_state`, `parse_manual_float`, `reit_gate`, `bank_gate`.
  * `focused_financial.engine.gates`: `OrdinaryGateInput`, `ordinary_gate`, `governance_gate`, `manual_basis_for_financial`, `manual_basis_for_governance`, plus `manual_state`, `reit_gate`, `bank_gate` re-exports.

### Issue #33 — Implement strict gate-first decision precedence engine (`engine/decision.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/decision.py` defining immutable `DECISION_LABELS`, arithmetic pass-threshold helper `what_would_change` (explicitly stating arithmetic thresholds, not forecasts, for both excess-debt and non-positive FCF failures), and `decide` returning frozen `DecisionOutcome` instances enforcing strict Section 7.7 precedence (`FAIL -> DO_NOT_INVEST`, `UNVERIFIED -> DO_NOT_INVEST_YET`, both `PASS` + missing valuation/uncertain shares/missing price -> `WATCH_LIST`, `price <= mos_price -> CANDIDATE`, `price > mos_price -> WATCH_LIST`).
  * Added `tests/test_decision.py` verifying `FAIL` dominance over `UNVERIFIED` and cheap prices, `UNVERIFIED` blocking `CANDIDATE` and clearing `buy_limit`, `shares_uncertain=True` and missing valuation handling, exact `price == mos_price` vs `price > mos_price` boundaries, and `what_would_change` arithmetic formatting.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.decision`: `DECISION_LABELS`, `MAX_BLOCKERS_PER_GATE`, `what_would_change`, `decide`.
  * Milestone 2 (`epic:sec-gates`) complete across SEC EDGAR client, HTML text extraction, filings discovery, XBRL `CompanyFacts`, R-page parser, classification, debt extraction, TTM cash flow, split-adjusted annual history, governance cover & scanner, mandatory eligibility gates, and strict gate-first decision precedence.

### Issue #46 — Implement 10-year FCFE DCF, DDM, Town cross-checks, and MOS policy pricing (`engine/dcf.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/dcf.py` implementing 10-year FCFE/DDM valuation (`fcfe_value`), bisection Reverse DCF (`reverse_dcf_growth`), Phil Town Sticker Price (`town_sticker`) & Payback Time (`payback_years`), 80th-percentile historical P/E (`representative_high_pe`, `fy_end_pes`), clamped CAPM `cost_of_equity`, mechanical Bear/Base/Bull `default_scenarios` (enforcing DDM `5%` growth cap and `9%` hurdle floor), `evaluate_scenarios`, cent-floored `policy_price`, and `median_or_none`.
  * Added `tests/test_dcf.py` verifying worked FCFE PV math, invalid rate `ValuationError`, reverse-DCF round-trip accuracy, Town Sticker Price & Payback Time, 80th-percentile P/E filtering, CAPM/DDM floors and caps, Bear/Base/Bull scenario evaluation, and `floor_cents` MOS policy pricing.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.dcf`: `fcfe_value`, `reverse_dcf_growth`, `town_sticker`, `payback_years`, `representative_high_pe`, `cost_of_equity`, `default_scenarios`, `evaluate_scenarios`, `policy_price`, `fy_end_pes`, `median_or_none`.

### Issue #47 — Implement Big Five growth table, ROIC series, and Section 14 research prompts (`engine/metrics.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/metrics_prompts.py` implementing non-binding Section 7.1, 7.2, and 14 screening prompts and accounting red flags (`town_debt`, `interest_coverage`, `roe`, `share_count`, `sbc`, `goodwill`, `capex_intensity`, `accruals`, `receivables`, `inventory`, `debt_funded_distributions`, `profit_streak`, `margins`).
  * Added `src/focused_financial/engine/metrics.py` implementing `GROWTH_METRICS`, `SPANS`, Big Five `growth_table` (10/5/3/1-yr CAGR with `n/m: start -> end` non-positive notes and missing-history handling), `roic_series` (NOPAT / average invested capital with bounded `[0, 50%]` effective tax rate and 25% fallback), and re-exporting `research_prompts`.
  * Added `tests/test_metrics.py` verifying Big Five CAGRs, non-positive `n/m` notes, ROIC average invested capital & tax-rate clamping, and every Section 14 red-flag trigger.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.metrics`: `GROWTH_METRICS`, `SPANS`, `growth_table`, `roic_series`, `research_prompts`.
  * `focused_financial.engine.metrics_prompts`: `research_prompts`.

### Issue #48 — Implement plain-English decision explainer (`engine/explain.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/explain.py` implementing offline `explain_decision(result, *, judgment=None)` ordering gates `FAIL -> UNVERIFIED -> PASS`, surfacing arithmetic pass thresholds on financial `FAIL`, blockers on `UNVERIFIED`, concise counted governance evidence quotes, Watch-List price-drop percentage (`1 - mos / price`), cyclicality/uncertain-share/commodity/B1–B12 cautions, and qualitative-review failure overrides.
  * Added `tests/test_explain.py` verifying `CANDIDATE`, `WATCH_LIST` drop math, `DO_NOT_INVEST_YET` blockers, `DO_NOT_INVEST` debt thresholds & governance quotations, and failing-judgment overrides.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.explain`: `explain_decision`, `EVIDENCE_KINDS`, `STATUS_ORDER`, `DEBT_GATE_NAME`, `GATE_NAMES`, `GOV_GATE_NAME`.

### Issue #49 — Implement qualitative judgment validator, direction indicators, and review-due engine (`engine/judgment.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/judgment_indicators.py` implementing offline business-direction indicators (`direction_indicators`: sales CAGR, YTD sales & operating margin momentum, operating/gross/FCF margin & ROIC/ROE shifts, share count, total debt, goodwill share) and Buffett's retained-earnings `one_dollar_test`.
  * Added `src/focused_financial/engine/judgment.py` defining canonical 7 qualitative `DIMENSIONS` (B1/B2/B5/S1), `SCORES`, `TRENDS`, `CONVICTION`, `MANAGEMENT_KEYS`, `REVIEW_EVENT_TAGS`, strict `clean_review` (raising `ValidationError`), `has_failing_rating` & `effective_decision` (score `1` -> `DecisionCode.DO_NOT_INVEST`), 4-trigger `review_due`, `summarize_reviews`, and re-exports of `direction_indicators` and `one_dollar_test`.
  * Added `tests/test_judgment.py` verifying validation guards, score-1 `DO_NOT_INVEST` override, all 4 review-due conditions, direction indicators, and the one-dollar retained-earnings test.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.judgment`: `DIMENSIONS`, `DIMENSION_KEYS`, `SCORES`, `TRENDS`, `CONVICTION`, `MANAGEMENT_KEYS`, `REVIEW_EVENT_TAGS`, `clean_review`, `has_failing_rating`, `effective_decision`, `review_due`, `summarize_reviews`, `direction_indicators`, `one_dollar_test`.
  * `focused_financial.engine.judgment_indicators`: `direction_indicators`, `one_dollar_test`.

### Issue #50 — Implement SEC 8-K events, Form 4 insider trades, and proxy Pay-vs-Performance loader (`engine/management*.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/management_form4.py` implementing submissions recent + overflow pagination (`filing_rows`, `archive_url`), XXE/DOCTYPE-safe Form 4 XML parsing (`parse_form4_xml` filtering open-market `P`/`S` trades and detecting Rule `10b5-1` plans via `aff10b5One` or footnotes), and 12-month insider trade aggregation (`extract_form4_trades` separating `buy_value`, `planned_sell_value`, `discretionary_sell_value`, and CEO totals while stripping SEC XSLT document prefixes).
  * Added `src/focused_financial/engine/management_8k.py` implementing 5-year SEC Form 8-K/8-K/A event extraction (`classify_8k_event`, `extract_8k_events`) covering items `5.02` (CEO/CFO/COO/Chair/Director leave/join detection with external-company and reporting-to false-positive guards, plus `Compensation` fallback), `4.01` (`Auditor change`), `4.02` (`Restatement`), and `2.01` (`Acquisition or disposal`).
  * Added `src/focused_financial/engine/management_pvp.py` implementing `extract_proxy_pvp` to parse DEF 14A iXBRL `ecd:` Pay-versus-Performance facts (PEO total & actually-paid compensation with `IndividualAxis` attribution, `scale`/`sign`, zeroed non-serving CEO filtering, NEO averages, Company & Peer TSR, company-selected measure, and PvP-scoped `NetIncomeLoss`) ordered newest-first.
  * Added `src/focused_financial/engine/management.py` facade assembling versioned JSON-safe management records via `load_management_record` (`version`, `fetched_at`, `events`, `insiders`, `pvp`, `errors`) and re-exporting all public management helpers.
  * Added `tests/test_management.py` with offline routed `SecClient` fixtures covering 8-K items & false-positive filters, Form 4 open-market/10b5-1/XXE handling, iXBRL PvP parsing, `review_due` integration, and graceful partial SEC error capture.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.management`: `MANAGEMENT_VERSION`, `EVENT_ITEMS`, `EVENT_YEARS`, `MAX_EVENTS`, `INSIDER_DAYS`, `MAX_FORM4`, `filing_rows`, `archive_url`, `classify_8k_event`, `extract_8k_events`, `parse_form4_xml`, `extract_form4_trades`, `extract_proxy_pvp`, `load_management_record`.
  * `focused_financial.engine.management_8k`: `EVENT_ITEMS`, `EVENT_YEARS`, `MAX_EVENTS`, `classify_8k_event`, `extract_8k_events`.
  * `focused_financial.engine.management_form4`: `INSIDER_DAYS`, `MAX_FORM4`, `filing_rows`, `archive_url`, `parse_form4_xml`, `extract_form4_trades`.
  * `focused_financial.engine.management_pvp`: `PVP_FIELDS`, `extract_proxy_pvp`.

### Issue #51 — Implement optional yfinance market data provider and share-count helper (`engine/market.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/market.py` implementing frozen `MarketSnapshot`, `MarketFetcher` protocol, lazy-imported `YFinanceFetcher` (normalizing tickers via `normalize_ticker`, extracting price/fast_info fallback, UTC `price_date`, `market_cap`, `beta`, 10-year monthly closes, and stock splits while catching narrow provider/`YFException` errors into `MarketSnapshot.error`), `get_market_data` (validating tickers and gracefully handling offline exceptions), and `implied_shares(market_cap, price)`.
  * Added `tests/test_market.py` verifying offline stubbed `MarketFetcher` happy path, frozen `MarketSnapshot`, ticker normalization (`BRK.B` -> `BRK-B`), invalid-ticker short-circuit, offline/rate-limit error degradation, unavailable-`yfinance` fallback, and `implied_shares` edge cases.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.market`: `HISTORY_PERIOD`, `HISTORY_INTERVAL`, `PRICE_DECIMALS`, `DEFAULT_CURRENCY`, `DEFAULT_SOURCE`, `MarketSnapshot`, `MarketFetcher`, `YFinanceFetcher`, `get_market_data`, `implied_shares`.

### Issue #52 — Implement 0-100 investability ranking scorer and tier comparator (`engine/ranking_pillars.py`, `engine/ranking.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/ranking_pillars.py` implementing piecewise-linear clamped `interp`, `MISSING_SCORE` (`0.3` uncertainty cost), frozen `ComponentSpec` + `build_component`, and the Business Quality & Moat (`30` pts, substituting ROE for financial companies), Financial Strength (`20` pts, including `0.6` REIT/Bank replacement-gate PASS credit), and Owner Earnings & Management (`15` pts) scoring pillars.
  * Added `src/focused_financial/engine/ranking.py` implementing the Big Five Growth (`10` pts, supporting both `bvps` and `book_value_per_share`) and Price & Margin of Safety (`25` pts, penalizing uncertain share bases) pillars, Section 14 red-flag (`-2` each, capped `-10`) and commodity-producer SIC (`-5`) deductions, `score_analysis`, `tier_of`, `ranking_sort_key` (strict Decision Tier first, descending score second), and `assign_ranks`.
  * Added `tests/test_ranking.py` verifying `interp` clamping, `0.3` missing-evidence cost, financial ROE substitution & replacement-gate credit, red-flag cap and commodity deductions, uncertain-share price penalties, and tier-first sort precedence.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.ranking`: `SCORE_VERSION`, `MISSING_SCORE`, `FLAG_PENALTY`, `MAX_PENALTY`, `COMMODITY_PENALTY`, `PENALTY_FLAGS`, `TIERS`, `TIER_LABELS`, `PILLARS`, `interp`, `tier_of`, `score_analysis`, `ranking_sort_key`, `assign_ranks`.
  * `focused_financial.engine.ranking_pillars`: `MISSING_SCORE`, `ComponentSpec`, `interp`, `build_component`, `quality_pillar`, `strength_pillar`, `owner_pillar`.

### Issue #53 — Implement one-page Markdown screening worksheet exporter (`engine/worksheet_sections.py`, `engine/worksheet.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/worksheet_sections.py` implementing review formatting helpers (`ARROWS`, `review_payload`, `fmt_price`, `fmt_rating`, `fmt_note`, `check_box`) and modular Section 15 header, quality/Big Five (`*` below 10%) + 5-year ROIC, ordinary/REIT/Bank financial-strength gate, governance gate, and Section 14 research prompt builders.
  * Added `src/focused_financial/engine/worksheet.py` implementing `render_worksheet(result, reviews=None)` combining valuation Bear/Base/Bull scenarios, Town Sticker Price & Payback Time cross-checks, Reverse DCF, conditional MOS buy limit, qualitative judgment summary (`↑/→/↓` arrows, `[x]` checkboxes for scores `>= 3`, `[HIT]` triggers, thesis, next review date), decision reasons, and SEC source URLs.
  * Added `tests/test_worksheet.py` verifying ordinary unreviewed, ordinary reviewed (with scores, arrows, checkboxes, triggers, and thesis), and REIT/Bank adapted-model worksheet rendering.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.worksheet`: `ARROWS`, `render_worksheet`.
  * `focused_financial.engine.worksheet_sections`: `ARROWS`, `header_lines`, `quality_lines`, `financial_gate_lines`, `governance_lines`, `research_lines`.

### Issue #54 — Implement no-debt corroboration, share-count reconciliation, and valuation builder (`engine/share_reconcile.py`, `engine/valuation_builder.py`, `engine/valuation_town.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/share_reconcile.py` implementing `corroborate_no_debt` (blocking zero-debt balance sheets when reported interest exceeds `max($5M, 1% * |CFO|)` and confirming truly debt-free firms via warning), `price_below_per_share`, frozen `ShareBasis` & `ShareReconcileInput`, and `reconcile_share_count` (reconciling cover-page all-class shares, diluted shares, stock splits, `1,000x`/`1,000,000x` XBRL tagging errors via `NI / EPS`, market-implied shares, manual overrides, and `uncertain=True` conflict flags).
  * Added `src/focused_financial/engine/valuation_builder.py` and `src/focused_financial/engine/valuation_town.py` implementing `ValuationInput` and `build_valuation_bundle` (FCFE `(TTM FCF - SBC) / shares` vs DDM for `DDM_KINDS`, 3-year cyclicality check against `NORMALIZATION_GAP = 25%`, Bear/Base/Bull scenarios with manual overrides, Phil Town Sticker Price & Payback Time cross-checks, Reverse DCF, and cent-floored MOS `policy_price`).
  * Added `tests/test_share_reconcile.py` verifying hidden-debt corroboration, 1,000x XBRL tagging repair, split restatement, irreconcilable share uncertainty, manual overrides, cyclicality warnings, FCFE, and REIT DDM assembly.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.share_reconcile`: `NO_DEBT_MIN_INTEREST_USD`, `NO_DEBT_CFO_INTEREST_RATIO`, `ShareBasis`, `ShareReconcileInput`, `ValuationInput`, `corroborate_no_debt`, `price_below_per_share`, `reconcile_share_count`, `build_valuation_bundle`.
  * `focused_financial.engine.valuation_builder`: `ValuationInput`, `build_valuation_bundle`.
  * `focused_financial.engine.valuation_town`: `build_town_check`, `finalize_valuation`, `pct_input`, `market_field`, `big5_cagr`.

### Issue #55 — Implement single-company end-to-end analysis orchestrator and live recalculator (`engine/analysis_extract.py`, `engine/analysis_serialize.py`, `engine/analysis.py`)
* **Date:** 2026-12-31
* **Changes:**
  * Added `src/focused_financial/engine/analysis_extract.py` implementing `EXTRACT_VERSION`, `ENGINE_VERSION`, `PROXY_MAX_AGE_DAYS`, 6-hour/manual-override freshness checking (`is_analysis_fresh`), accession-keyed 10-K/proxy `filing_cache` helpers (`extract_tenk_cached`, `extract_proxy_cached`, `read_filings_bundle`), and balance-sheet/cash-flow XBRL reconciliation (`extract_debt_reconciled`, `extract_cashflow_reconciled`).
  * Added `src/focused_financial/engine/analysis_serialize.py` implementing gate/cash-flow JSON round-trip serializers (`serialize_gate_payloads`, `gate_from_dict`, `cashflow_from_dict`), `build_analysis_record`, `attach_scoring_and_explanation`, and `summarize_analysis`.
  * Added `src/focused_financial/engine/analysis.py` implementing immutable `AnalyzeContext`, full gate-first `analyze_company` (SEC discovery, XBRL `CompanyFacts`, cached 10-K/proxy extraction, debt/FCF reconciliation, `corroborate_no_debt`, governance/financial gates, valuation, `decide`, `score_analysis`, `explain_decision`, SQLite persistence), and zero-network `recalculate_valuation` (saving `ManualSection.VALUATION` overrides and updating decision/log/score/explanation completely offline).
  * Added `tests/test_analysis.py` verifying end-to-end offline analysis, 6-hour reuse caching, `filing_cache` reuse on forced refresh, zero-network `recalculate_valuation` flipping `WATCH_LIST -> CANDIDATE` and logging transitions to `analysis_log`, and `AnalysisError` input guards.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.analysis`: `EXTRACT_VERSION`, `ENGINE_VERSION`, `PROXY_MAX_AGE_DAYS`, `AnalyzeContext`, `analyze_company`, `recalculate_valuation`, `is_analysis_fresh`, `summarize_analysis`.
  * Milestone 3 (`epic:valuation-and-judgment`) complete across DCF/DDM/Town/MOS valuation, Big Five/ROIC/Section 14 prompts, decision explanation, qualitative judgment & review-due, on-demand SEC management evidence (8-K/Form 4/PvP), optional `yfinance` market provider, 0–100 investability ranking, Section 15 Markdown worksheet export, no-debt/share reconciliation, and end-to-end single-company analysis + live recalculation.

### Issue #66 — Add bulk monthly beta, daily dividend history, and market prefetch helpers (`engine/market_bulk.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/engine/market_bulk.py` implementing 60-month CAPM `beta_from_monthly` (requiring `>= 24` common months and non-zero benchmark variance), frozen `DailyHistory` and chunked `daily_history` (unadjusted closes, split-adjusted dividends & splits, and on-or-before `closes_at` report-date lookup), and thread-safe instance-scoped `CachedMarketFetcher` (wrapping `MarketFetcher` with configurable `CacheTtl` normal/error/prefetch TTLs and 10-year monthly + SPY beta `prefetch`, with zero module-level mutable globals).
  * Added `tests/test_market_bulk.py` verifying exact beta math and guards, `daily_history` dividend/split/`closes_at` extraction, and `CachedMarketFetcher` TTL expiry and bulk `prefetch` offline.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.market_bulk`: `BENCHMARK_TICKER`, `BETA_MONTHS`, `MIN_BETA_MONTHS`, `DEFAULT_BULK_CHUNK`, `CACHE_TTL_SECONDS`, `ERROR_TTL_SECONDS`, `PREFETCH_TTL_SECONDS`, `CacheTtl`, `DailyHistory`, `CachedMarketFetcher`, `beta_from_monthly`, `daily_history`.

### Issue #67 — Implement S&P 500 constituent loader with Wikipedia and SPY XLSX fallbacks (`engine/index_members.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/engine/index_members.py` implementing `IndexFetchError`, frozen `Member`, `parse_wikipedia` (`id="constituents"` HTML parser stripping footnotes and normalizing tickers), `parse_spy_holdings` (stdlib `zipfile` + XXE-guarded OOXML parser requiring 9-char CUSIP equity rows), and `fetch_sp500` (trying Wikipedia then State Street SPY via injected `HttpTransport` with neutral non-SEC `INDEX_USER_AGENT` and enforcing `[480, 520]` count sanity bounds).
  * Added `tests/test_index_members.py` verifying Wikipedia parsing, synthetic in-memory `.xlsx` parsing and XXE blocking, Wikipedia -> SPY fallback, neutral User-Agent headers, and sanity-count rejection offline.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.index_members`: `INDEX_NAME`, `WIKIPEDIA_URL`, `SPY_HOLDINGS_URL`, `INDEX_USER_AGENT`, `MIN_MEMBERS`, `MAX_MEMBERS`, `CUSIP_LENGTH`, `IndexFetchError`, `Member`, `parse_wikipedia`, `parse_spy_holdings`, `fetch_sp500`.

### Issue #68 — Implement smart annual dividend rate, special/variable/suspended, and 10-K cross-check engine (`engine/dividends*.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/engine/dividends_schedule.py` (235 lines) defining documented dividend cadence constants (`FREQUENCIES`, `RECENT_GAPS`, `SPECIAL_MULTIPLE`, `FALL_BACK`, `MINOR_SHARE`, `EARLY_SHARE`, `VARIABLE_CHANGES`, `LATE_DAYS`, `YEAR_DAYS`, `CHECK_GAP`, `SEC_MAX_AGE_DAYS`) and schedule/pattern detectors (`normalize_events`, `detect_frequency`, `detect_schedule`, `find_minor_payments`, `find_special_payments`, `is_variable_payer`, `year_payments_up_to`, `find_schedule_holes`).
  * Added `src/focused_financial/engine/dividends_check.py` (226 lines) implementing default assessment creation, recent 10-K missing-history fallback (`assess_missing_history`), schedule-hole commentary (`note_missing_holes`), split-aware fiscal-year 10-K cross-checks (`cross_check_sec`, `finalize_assessment`), special-dividend note recording (`record_recent_specials`), and 10-K declared DPS extraction (`sec_dividend_facts`).
  * Added `src/focused_financial/engine/dividends.py` (275 lines) implementing `assess_dividends` (monthly/quarterly indicated rates with confirmed-raise vs. special separation, semiannual/annual trailing-year sums, variable-payer detection and late TTM handling, overdue suspension, minor artifact exclusion, and 10-K fallback/cross-check), `dividend_yield`, and re-exporting `sec_dividend_facts` and public constants.
  * Added `tests/test_dividends.py` verifying monthly/quarterly raises, special/early/alternating exclusions, minor artifact filtering, semiannual/annual sums, variable/suspended transitions, 10-K fallback, split-skipped cross-checks, schedule holes, `sec_dividend_facts`, and `dividend_yield` offline.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.dividends`: `SOURCE`, `FREQUENCIES`, `RECENT_GAPS`, `SPECIAL_MULTIPLE`, `FALL_BACK`, `MINOR_SHARE`, `EARLY_SHARE`, `VARIABLE_CHANGES`, `LATE_DAYS`, `SPECIALS_SHOWN_DAYS`, `YEAR_DAYS`, `CHECK_GAP`, `SEC_MAX_AGE_DAYS`, `assess_dividends`, `sec_dividend_facts`, `dividend_yield`.
  * `focused_financial.engine.dividends_schedule`: schedule, minor, special, variable, year-sum, and hole detectors.
  * `focused_financial.engine.dividends_check`: `empty_assessment`, `is_recent_fy`, `is_close`, `assess_missing_history`, `note_missing_holes`, `cross_check_sec`, `finalize_assessment`, `record_recent_specials`, `sec_dividend_facts`.

### Issue #69 — Implement SEC Form N-PORT ETF holdings parser and price-confirmed ticker resolver (`engine/dividend_nport.py`, `engine/dividend_ticker_index.py`, `engine/dividend_universe.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/engine/dividend_nport.py` (250 lines) defining `INDEX_NAME`, `INFO_KEY`, `FILINGS_URL`, `PRICE_TOLERANCE`, `MAX_NO_PRICE_SHARE`, `MIN_NO_PRICE_GUARD`, `LISTING_TTL`, `TICKER_INDEX_TTL`, `UniverseError(AnalysisError)`, frozen `Fund` (`FUNDS` = SCHD, VIG, VYM), frozen `Holding` (with `.price = value / shares`), frozen `Report` (with `.to_dict()`), Atom discovery `list_nport_filings`, DTD/XXE-guarded `parse_nport_report` (retaining only `assetCat == "EC"` & `units == "NS"`), and amendment-precedence `fetch_nport_report` / `fetch_nport_reports`.
  * Added `src/focused_financial/engine/dividend_ticker_index.py` (183 lines) implementing order-free legal-suffix/synonym `name_key`, frozen `Candidate`, and multi-key `TickerIndex` (indexing SEC `company_tickers.json` by key, compact name, leading words, and CIK sibling share classes).
  * Added `src/focused_financial/engine/dividend_universe.py` (236 lines) implementing split-aware 1% `price_matches`, `close_lookup`, `resolve_holdings`, multi-fund `members_from_matched`, and `build_dividend_universe` (confirming candidates via report-date split-adjusted closes, merging ETF weights, recording unmatched holdings transparently, and aborting on empty or excessive missing-price downloads), while re-exporting all N-PORT and `TickerIndex` public symbols.
  * Added `tests/test_dividend_universe.py` verifying Atom & N-PORT XML parsing, XXE rejection, `NPORT-P/A` period precedence, `name_key` normalization, share-class disambiguation (`BF-B` vs `BF-A`), post-report stock-split confirmation, namesake rejection, multi-fund merging, and missing-price safety guards offline.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.dividend_universe`: `INDEX_NAME`, `INFO_KEY`, `PRICE_TOLERANCE`, `MAX_NO_PRICE_SHARE`, `LISTING_TTL`, `FUNDS`, `Fund`, `Holding`, `Report`, `Candidate`, `TickerIndex`, `UniverseError`, `list_nport_filings`, `parse_nport_report`, `fetch_nport_report`, `fetch_nport_reports`, `name_key`, `price_matches`, `close_lookup`, `resolve_holdings`, `members_from_matched`, `build_dividend_universe`.
  * `focused_financial.engine.dividend_nport`: N-PORT models, constants, Atom listing, XML parser, and report fetcher.
  * `focused_financial.engine.dividend_ticker_index`: `name_key`, `Candidate`, `TickerIndex`.

### Issue #70 — Implement resumable, cancellable chunked batch runner (`engine/batch.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/engine/batch.py` (217 lines) defining documented batch constants (`DEFAULT_WORKERS = 3`, `CHUNK_SIZE = 50`, `DEFAULT_MAX_AGE_HOURS = 24.0`, `MAX_SURFACED_ERRORS = 50`), frozen `BatchOptions` (concurrency, chunk size, reuse age, optional `on_progress` snapshot callback, optional `analyze_fn` hook), `BatchProgress` (with deterministic `eta_seconds(now=...)`, thread-safe `snapshot()`, and `to_dict(now=...)`), and `run_batch` (normalizing/deduplicating tickers, skipping fresh `ENGINE_VERSION`-matching stored summaries unless `reanalyze=True`, chunked `prefetch_fn` calls, bounded `ThreadPoolExecutor`, `threading.Event` cancellation checks, per-ticker error isolation, and safe progress callbacks).
  * Added `tests/test_batch.py` verifying ETA/serialization bounds, fresh-analysis reuse skipping vs. stale/old-version/reanalyze overrides, chunked prefetch calls, partial error isolation (`AnalysisError`, `SecClientError`, unexpected errors), safe callback exception handling, and mid-batch/pre-cancelled `threading.Event` stops offline.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.batch`: `DEFAULT_WORKERS`, `CHUNK_SIZE`, `DEFAULT_MAX_AGE_HOURS`, `MAX_SURFACED_ERRORS`, `BatchOptions`, `BatchProgress`, `run_batch`.

### Issue #71 — Implement SCHD/VIG/VYM dividend screener refresh, finish, and yield row builder (`engine/dividend_screen.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/engine/dividend_screen.py` (237 lines) defining documented screening safeguards (`MIN_KEPT_SHARE = 0.80`, `STALE_ANALYSIS_DAYS = 3`, `SPLIT_SUSPECT_LO = 0.70`, `SPLIT_SUSPECT_HI = 1.43`), `refresh_dividend_universe` (running `build_dividend_universe`, enforcing the `>= 80%` shrinkage guard, assessing holdings via `assess_dividends`, pre-enriching from existing analyses, filtering above `DIVIDEND_ANALYSE_FLOOR`, and persisting atomically via `store.screening.save_dividend_list(DividendListWrite(...))`), `finish_dividend_screen` (post-analysis 10-K cross-check and `sector_from_sic` enrichment), `saved_dividend_tickers`, `yield_price` (guarding stale analysis prices and `> 30%` split-suspect gaps), and `dividend_row_fields`.
  * Added `tests/test_dividend_screen.py` verifying atomic 3-table SQLite persistence, `< 80%` shrinkage protection preserving prior saved holdings, `saved_dividend_tickers`, `finish_dividend_screen` 10-K cross-check/sector enrichment, and `yield_price` / `dividend_row_fields` stale and split-suspect fallbacks offline.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.dividend_screen`: `MIN_KEPT_SHARE`, `STALE_ANALYSIS_DAYS`, `SPLIT_SUSPECT_LO`, `SPLIT_SUSPECT_HI`, `refresh_dividend_universe`, `finish_dividend_screen`, `saved_dividend_tickers`, `yield_price`, `dividend_row_fields`.

### Issue #72 — Implement unified ranked listing and offline rescore service (`engine/listing.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/engine/listing.py` (181 lines) implementing `management_cache_key` (`MGMT:<ticker>`), `rescore_stored` (iterating stored analyses offline via `iter_results` and calling `update_scores` without writing decision-log rows), and `list_ranked_analyses` (auto-rescoring outdated `score_version` rows, enriching with S&P 500 membership/GICS sector with `sector_from_sic` fallback, dividend yield & SCHD/VIG/VYM weights via `dividend_row_fields`, latest `summarize_reviews` fed with cached `MGMT:<ticker>` 8-K events for `review_due`, enforcing the Part A 1/5 failing-judgment downgrade to Tier 4 `DO_NOT_INVEST` while preserving `mechanical_decision`, optional `index_name` filtering, and 1-based tier-first ranking via `assign_ranks`).
  * Added `tests/test_listing.py` verifying offline `rescore_stored`, auto-rescoring, S&P 500/SIC sector and dividend enrichment, universe filtering (`SP500`/`DIVIDEND`), Part A failing-judgment downgrade to Tier 4, cached 8-K `review_due` integration, and deterministic tier-first ranking.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.listing`: `MANAGEMENT_CACHE_PREFIX`, `JUDGMENT_FAIL_DECISION`, `JUDGMENT_FAIL_LABEL`, `JUDGMENT_FAIL_TONE`, `JUDGMENT_FAIL_TIER`, `management_cache_key`, `rescore_stored`, `list_ranked_analyses`.
  * Milestone 4 (`epic:batch-and-dividends`) complete across bulk market prefetch, S&P 500 constituent loader, smart dividend rate & 10-K cross-check engine, SEC Form N-PORT ETF holdings & price-confirmed ticker resolver, chunked cancellable batch runner, SCHD/VIG/VYM dividend screener orchestrator, and unified ranked listing/rescore service. The pure Python `engine/` domain core is now feature-complete and ready for Milestone 5 Tkinter desktop UI & PyInstaller packaging.

### Issue #80 — Implement dark ttk theme palette and reusable Tkinter widgets (`ui/theme.py`, `ui/table_widget.py`, `ui/widgets.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/theme.py` (202 lines) defining typography constants, immutable `Palette` / `DARK_PALETTE` (`#1e1e2e` canvas, `#2a2a3e` cards, `#313244` surfaces, semantic green/red/amber/blue badges), `tone_colors`, and `apply_dark_theme(root)` configuring `clam` `ttk.Style` across frames, cards, labels, buttons, inputs, notebooks, scrollbars, progressbars, and treeviews.
  * Added `src/focused_financial/ui/table_widget.py` (201 lines) implementing `Anchor`, frozen `ColumnSpec` and `TreeRow`, and `SortableTreeview` with scrollbars, semantic row tags, missing-always-last numeric/string click sorting, and selection/activation callbacks.
  * Added `src/focused_financial/ui/widgets.py` (125 lines) implementing `ScrollableFrame` (vertical canvas + scrollbar + mousewheel hooks), `StatCard` (dark KPI card), `StatusBadge` (semantic pill badge), and re-exporting `SortableTreeview`, `ColumnSpec`, `TreeRow`, and `Anchor`.
  * Added `tests/test_ui_theme_widgets.py` verifying dark styling, semantic tone mapping, scrollable/KPI/badge widgets, and numeric/string/missing-last Treeview sorting + callbacks headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.theme`: `DARK_PALETTE`, `Palette`, `FONT_FAMILY`, `MONO_FONT_FAMILY`, `FONT_BODY`, `FONT_SMALL`, `FONT_HEADING`, `FONT_TITLE`, `FONT_KPI`, `FONT_BADGE`, `TREE_ROW_HEIGHT`, `tone_colors`, `apply_dark_theme`.
  * `focused_financial.ui.widgets`: `Anchor`, `ColumnSpec`, `TreeRow`, `SortableTreeview`, `ScrollableFrame`, `StatCard`, `StatusBadge`.
  * `focused_financial.ui.table_widget`: `Anchor`, `ColumnSpec`, `TreeRow`, `SortableTreeview`.

### Issue #81 — Implement thread-safe `WorkerController` and `DesktopServices` facade (`ui/worker.py`, `ui/services.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/worker.py` (217 lines) defining `POLL_INTERVAL_MS = 50`, frozen event models (`ProgressEvent`, `CompletedEvent`, `ErrorEvent`, `CancelledEvent`), `WorkerCallbacks`, `TaskContext`, and `WorkerController` running single daemon worker jobs with `queue.Queue` + `root.after(...)` main-thread dispatch, cooperative `threading.Event` cancellation, busy guard, follow-up chaining safety, and clean `shutdown()`.
  * Added `src/focused_financial/ui/services.py` (256 lines) defining frozen `ServiceDeps` and `DesktopServices` delegating single-company analysis, offline recalculation, manual overrides, qualitative judgments, cached on-demand SEC management loading (`MGMT:<ticker>`), S&P 500 & SCHD/VIG/VYM dividend refreshes, chunked batch screening, ranked listing/rescoring, Markdown worksheet export, live settings reload, and SEC cache statistics/pruning strictly to `engine/`.
  * Added `tests/test_ui_worker_services.py` verifying main-thread event dispatch, busy guard, error isolation, cooperative cancel, clean shutdown, and full offline `DesktopServices` delegation headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.worker`: `POLL_INTERVAL_MS`, `ProgressEvent`, `CompletedEvent`, `ErrorEvent`, `CancelledEvent`, `WorkerEvent`, `WorkerCallbacks`, `TaskContext`, `WorkerController`.
  * `focused_financial.ui.services`: `PriceLookupFn`, `ServiceDeps`, `DesktopServices`.

### Issue #82 — Implement reusable modal dialogs for Why-Decision, Manual Overrides, and Custom Tickers (`ui/dialogs.py`, `ui/manual_dialog.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/dialogs.py` (240 lines) implementing `parse_ticker_list` (splitting, normalizing, validating, and deduplicating free-form tickers), `configure_modal`, `WhyDecisionDialog` (rendering `explain_decision` ordered gates, blockers/pass thresholds, watch-list price guidance, cautions, and qualitative review overrides), `CustomTickersDialog` (multi-line ticker modal with inline validation), and `UnmatchedHoldingsDialog` (sortable ETF unmatched-holdings report).
  * Added `src/focused_financial/ui/manual_dialog.py` (261 lines) implementing declarative `FieldSpec` / `SECTION_FIELDS` matching exact `gates.py` / `sector_gates.py` keys across all four gate sections (`ManualSection.FINANCIAL`, `REIT`, `BANK`, `GOVERNANCE`), `ManualDialogConfig`, pure `validate_manual_inputs`, and `ManualOverrideDialog` with required source notes, inline error reporting, and Save / Clear Override flows.
  * Added `tests/test_ui_dialogs.py` verifying `parse_ticker_list`, all three dialogs in `ui/dialogs.py`, and `ManualOverrideDialog` validation, save, and clear flows across all 4 `ManualSection` modes headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.dialogs`: `parse_ticker_list`, `configure_modal`, `WhyDecisionDialog`, `CustomTickersDialog`, `UnmatchedHoldingsDialog`.
  * `focused_financial.ui.manual_dialog`: `SECTION_FIELDS`, `FieldSpec`, `ManualDialogConfig`, `ManualOverrideDialog`, `validate_manual_inputs`.

### Issue #83 — Implement Score Breakdown, Big Five/Red Flags, 10-Year History, and Audit/Export sub-tabs (`ui/score_history_tabs.py`, `ui/research_audit_tabs.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/score_history_tabs.py` (236 lines) implementing `ScoreBreakdownPanel` (0–100 score & tier badge, 5 pillar progress bars, red-flag/commodity/missing deductions banner, and sortable component table) and `FinancialHistoryPanel` (newest-first 10-year split-adjusted income, cash flow, balance sheet, ROIC, ROE, and DPS table with raw numeric sort keys).
  * Added `src/focused_financial/ui/research_audit_tabs.py` (282 lines) implementing `BigFiveAndFlagsPanel` (10/5/3/1-year Big Five CAGR table highlighting sub-10% `*` cells and `n/m` notes, ROIC summary strip, and Section 14 prompts/red-flag table) and `AuditLogAndExportPanel` (SEC EDGAR filing source table with clipboard URL copy, `analysis_log` state-transition table, and Markdown worksheet `.md` exporter with injectable `SavePathFn`).
  * Added `tests/test_ui_analysis_tabs.py` verifying all four sub-tab panels across full and sparse/empty analyses, URL copy, and offline `.md` worksheet export headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.score_history_tabs`: `ScoreBreakdownPanel`, `FinancialHistoryPanel`.
  * `focused_financial.ui.research_audit_tabs`: `BigFiveAndFlagsPanel`, `AuditLogAndExportPanel`, `SavePathFn`.


### Issue #84 — Implement dark-themed 6-panel embedded Matplotlib dashboard (`ui/charts_plots.py`, `ui/charts_panel.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/charts_plots.py` (287 lines) implementing dark-themed OO Matplotlib subplot plotters (`plot_revenue_ebit`, `plot_cashflow`, `plot_debt_cash`, `plot_roic_roe` with Phil Town's 10% target reference line, `plot_per_share`, and `plot_price_bands` overlaying Base Intrinsic Value & MoS Buy Limit bands on monthly price history) plus USD auto-scaling (`$B`/`$M`/`$`) and graceful `draw_empty` placeholders for sparse/missing data.
  * Added `src/focused_financial/ui/charts_panel.py` (120 lines) implementing `ChartsPanel(ttk.Frame)` embedding a 2×3 dark Matplotlib `Figure` via `FigureCanvasTkAgg` (zero `matplotlib.pyplot` global state), supporting `load_analysis`, `clear`, high-DPI `export_png`, and `save_png_interactive` with injectable `SavePngFn`.
  * Added `tests/test_ui_charts_panel.py` verifying cleared, full multi-year, and sparse/empty rendering across all 6 axes plus PNG export (`\x89PNG` header verification) headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.charts_panel`: `FIGURE_SIZE`, `FIGURE_DPI`, `EXPORT_DPI`, `SavePngFn`, `ChartsPanel`.
  * `focused_financial.ui.charts_plots`: `PCT_SCALE`, `MAX_X_TICKS`, `EMPTY_TITLES`, `draw_empty`, `plot_revenue_ebit`, `plot_cashflow`, `plot_debt_cash`, `plot_roic_roe`, `plot_per_share`, `plot_price_bands`.

### Issue #85 — Implement Qualitative Judgment editor and SEC Management evidence panels (`ui/judgment_panel.py`, `ui/management_panel.py`, `ui/judgment_management_rows.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/judgment_management_rows.py` (296 lines) implementing pure view-model column specs, `banner_state`, `analysis_basis`, `compute_one_dollar` (Buffett one-dollar retained-earnings helper), `parse_triggers_text` (`[x]` hit / `[ ]` unhit trigger parsing), `score_token`, `indicator_rows`, `history_row`, `event_rows`, `trade_rows`, and `pvp_rows`.
  * Added `src/focused_financial/ui/judgment_panel.py` (272 lines) implementing `JudgmentPanel(ttk.Frame)` with Part A failing-rating (`DO NOT INVEST - YOUR JUDGMENT`) and review-due banner (incorporating cached 8-K events), Buffett one-dollar summary, business-direction indicators `SortableTreeview`, 7-dimension `DIMENSIONS` review form (1–5 scores, `up`/`flat`/`down` trends, notes, conviction, CEO, ISO next-review date, thesis, and `[x]` invalidation triggers), inline `ValidationError` reporting via `DesktopServices.add_judgment`, `on_changed` parent-refresh hook, and append-only Review History with delete support (`DesktopServices.delete_judgment`).
  * Added `src/focused_financial/ui/management_panel.py` (213 lines) implementing `ManagementPanel(ttk.Frame)` with automatic cached `MGMT:<ticker>` display on ticker switch, non-blocking background `Load SEC 8-K / Form 4 / Proxy PvP` and `Force Refresh` via `WorkerController`, 4 Form 4 insider KPI cards (`Open-Market Buys`, `Planned 10b5-1 Sales`, `Discretionary Sales`, `CEO Net`), 5-year 8-K events / 12-month Form 4 trades / DEF 14A Pay-vs-Performance `SortableTreeview` tables, and partial SEC error notes.
  * Added `tests/test_ui_judgment_management.py` verifying trigger parsing, inline validation, Part A score-1 save, review-due status, history deletion, cached display, background SEC fetching, and error handling headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.judgment_panel`: `JudgmentPanel`, `parse_triggers_text`.
  * `focused_financial.ui.management_panel`: `ManagementPanel`.
  * `focused_financial.ui.judgment_management_rows`: `INDICATOR_COLS`, `HISTORY_COLS`, `EVENT_COLS`, `TRADE_COLS`, `PVP_COLS`, `banner_state`, `analysis_basis`, `compute_one_dollar`, `parse_triggers_text`, `score_token`, `indicator_rows`, `history_row`, `event_rows`, `trade_rows`, `pvp_rows`.

### Issue #86 — Implement Rules & Settings view with SEC identity, cache tools, and live rulebook (`ui/rules_settings_view.py`, `ui/rulebook_rows.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/rulebook_rows.py` (111 lines) dynamically building live investing rulebook `TreeRow` specifications directly from `focused_financial.engine.config` (Ordinary `4.0x` Debt/FCF, Equity REIT R1–R4, Bank K1–K4, Governance bounds & filing freshness, Big Five 10% & Phil Town prompts, Section 14 red-flag thresholds, DCF/DDM/cyclicality bounds, and every entry in `MOS_POLICIES`).
  * Added `src/focused_financial/ui/rules_settings_view.py` (182 lines) implementing `RulesSettingsView(ttk.Frame)` with SEC EDGAR identity editor (`EDGAR_IDENTITY` env override vs. `settings.json` active source indicator & `StatusBadge`), persistent `Save Settings` reloading live `AppConfig`/`SecClient` via `DesktopServices.update_settings`, read-only runtime paths/mode and CAPM/MoS defaults readout, SEC cache file/size KPIs with `Refresh Stats` / `Prune SEC Cache` / `Rescore All Stored Analyses Offline` actions, and the live investing rulebook `SortableTreeview`.
  * Added `tests/test_ui_rules_settings.py` verifying live rulebook reflection, `edgar_identity` persistence, `EDGAR_IDENTITY` env override badge, cache stats & oldest-first pruning, and offline rescoring headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.rules_settings_view`: `RULEBOOK_COLS`, `RulesSettingsView`, `build_rulebook_rows`.
  * `focused_financial.ui.rulebook_rows`: `RULEBOOK_COLS`, `RuleSpec`, `build_rulebook_rows`.

### Issue #87 — Implement Financial/Governance gate audit panels and interactive Valuation workbench (`ui/gate_panels.py`, `ui/valuation_panel.py`, `ui/gate_valuation_rows.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/gate_valuation_rows.py` (277 lines) implementing pure view-model builders and override parsers (`financial_section_for_kind`, `gate_manual_tag`, `format_financial_gate_lines`, `format_governance_gate_lines`, `SCENARIO_COLS`, `scenario_rows`, `valuation_summary_texts`, `ValuationFormRaw`, `build_valuation_overrides`, `POLICY_OPTIONS`) with zero valuation math or SQLite imports.
  * Added `src/focused_financial/ui/gate_panels.py` (177 lines) implementing `GateAuditPanels(ttk.Frame)` rendering side-by-side Financial-Strength and Governance gate cards with semantic `StatusBadge`, headline, manual-applied/stale status, debt/FCF & share-class/quote audit breakdown, blockers/warnings/not-automated checklist, and inline `Manual Override...` buttons launching `ManualOverrideDialog` scoped dynamically (`FINANCIAL`/`REIT`/`BANK` vs. `GOVERNANCE`) via injectable `ManualDialogLauncher`.
  * Added `src/focused_financial/ui/valuation_panel.py` (270 lines) implementing `ValuationPanel(ttk.Frame)` rendering active model (`FCFE DCF` vs. `DDM`), Price / Base Intrinsic Value / MoS Buy Limit / Reverse DCF Growth KPIs, Phil Town Sticker Price & Payback Time cross-checks, cyclicality & uncertain-share warnings, Bear/Base/Bull `SortableTreeview`, editable offline override inputs (`MOS_POLICIES`, price, shares, `CF0`/`DPS`, `g1`, `g2`, `tg`, `rate`), `Recalculate (Offline)` via `DesktopServices.recalculate`, and `Reset Overrides` via `clear_manual` + recalculate.
  * Added `tests/test_ui_gate_valuation.py` verifying Ordinary/REIT/Bank gate rendering, manual override persistence/clearing & callback routing, DCF/DDM display, inline validation, offline recalculation (`WATCH_LIST -> CANDIDATE`), and override reset headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.gate_panels`: `GateAuditPanels`, `ManualDialogLauncher`, `financial_section_for_kind`.
  * `focused_financial.ui.valuation_panel`: `ValuationPanel`.
  * `focused_financial.ui.gate_valuation_rows`: `POLICY_OPTIONS`, `SCENARIO_COLS`, `ValuationFormRaw`, `financial_section_for_kind`, `gate_manual_tag`, `format_financial_gate_lines`, `format_governance_gate_lines`, `scenario_rows`, `valuation_summary_texts`, `build_valuation_overrides`.

### Issue #88 — Implement S&P 500 and custom batch Ranking view (`ui/ranking_filters.py`, `ui/ranking_bars.py`, `ui/ranking_view.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/ranking_filters.py` (191 lines) implementing immutable `RankingFilter`, deterministic `filter_ranked_rows` (Universe, Decision, Sector, Ticker/Name search, `exclude_commodity`, `reviewed_only`, `review_due_only`), `collect_sectors`, `format_judgment_cell`, `RANKING_COLS`, `ranked_tree_rows`, and `format_batch_status` (progress percent & ETA formatting from `BatchProgress`).
  * Added `src/focused_financial/ui/ranking_bars.py` (173 lines) implementing cohesive `BatchControlBar` (`Refresh S&P 500 List`, `Screen S&P 500`, `Screen Custom Tickers...`, `Rescore Offline`, `Why Decision?`, `Reanalyze All`, `Stop`, determinate `ttk.Progressbar`, and ETA readout) and `RankingFilterBar` (Universe, Decision, dynamic Sector, Search, Hide Commodity, Reviewed Only, Review Due Only, and count label).
  * Added `src/focused_financial/ui/ranking_view.py` (213 lines) implementing `RankingView(ttk.Frame)` composing `BatchControlBar`, `RankingFilterBar`, and `SortableTreeview` with async chunked `WorkerController` execution, live `BatchProgress` updates, cooperative `Stop` cancellation, `refresh_table()` reload hook, double-click `on_open_ticker(ticker)` navigation, `CustomTickersDialog` launch, and `WhyDecisionDialog` inspection.
  * Added `tests/test_ui_ranking_view.py` verifying every `RankingFilter` dimension, table rendering, filtering, double-click navigation, `Why Decision?` modal wiring, offline rescore, and cancellable background batch progress/stop behavior headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.ranking_view`: `RankingView`, `CustomTickersLauncher`, `WhyDialogLauncher`.
  * `focused_financial.ui.ranking_filters`: `RankingFilter`, `RANKING_COLS`, `UNIVERSE_OPTIONS`, `DECISION_OPTIONS`, `collect_sectors`, `filter_ranked_rows`, `format_judgment_cell`, `ranked_tree_rows`, `format_batch_status`.
  * `focused_financial.ui.ranking_bars`: `BatchBarHandlers`, `BatchControlBar`, `RankingFilterBar`.

### Issue #89 — Implement Dividend ETFs (SCHD/VIG/VYM) screener view (`ui/dividends_format.py`, `ui/dividends_bars.py`, `ui/dividends_view.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/dividends_format.py` (205 lines) implementing pure `filter_dividend_rows(rows, *, min_yield=DIVIDEND_MIN_YIELD, fund="ALL", query="", decision="ALL")`, `parse_min_yield_pct`, `format_funds_cell`, `format_universe_meta`, `DIVIDEND_COLS`, `dividend_tree_rows`, and `format_dividend_detail` (surfacing 10-K cross-check warnings, yield price notes, recent special dividends, and notes).
  * Added `src/focused_financial/ui/dividends_bars.py` (123 lines) implementing `DividendActionBar` (`Refresh SCHD / VIG / VYM (N-PORT)`, `Analyze Qualifying Holdings`, `View Unmatched Holdings (N)`, `Stop`, `ttk.Progressbar`, and live status) and `DividendFilterBar` (stored N-PORT report dates strip, Min Yield % spinbox defaulting to `DIVIDEND_MIN_YIELD * 100`, ETF selector, Decision dropdown, Search input, and row count).
  * Added `src/focused_financial/ui/dividends_view.py` (236 lines) implementing `DividendsView(ttk.Frame)` composing `DividendActionBar`, `DividendFilterBar`, `SortableTreeview`, and read-only bottom detail strip with background `WorkerController` execution for N-PORT refresh (`refresh_dividends`) and batch analysis + 10-K cross-check (`run_batch_screen` + `finish_dividends`), `UnmatchedHoldingsDialog` launch, `refresh_table()`, and double-click `on_open_ticker(ticker)` navigation.
  * Added `tests/test_ui_dividends_view.py` verifying `filter_dividend_rows`, detail-strip formatting, stored N-PORT metadata & unmatched dialog wiring, selection detail updates, double-click navigation, and background refresh + analyze/10-K finish headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.dividends_view`: `DividendsView`, `UnmatchedLauncher`.
  * `focused_financial.ui.dividends_format`: `DEFAULT_MIN_YIELD_PCT`, `DIVIDEND_COLS`, `FUND_OPTIONS`, `PCT_SCALE`, `filter_dividend_rows`, `parse_min_yield_pct`, `format_funds_cell`, `format_universe_meta`, `dividend_tree_rows`, `format_dividend_detail`.
  * `focused_financial.ui.dividends_bars`: `DividendBarHandlers`, `DividendActionBar`, `DividendFilterBar`.

### Issue #90 — Implement Analyze Company view composing banner, KPIs, gates, and 7 detail sub-tabs (`ui/analyze_header.py`, `ui/analyze_view.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/analyze_header.py` (177 lines) implementing `AnalyzeBarHandlers`, `effective_banner_info` (enforcing Part A `DO NOT INVEST - YOUR JUDGMENT` override when latest review has a 1/5 score while preserving the mechanical decision text), and `AnalyzeHeader(ttk.Frame)` composing the Return-bound ticker search & action bar (`Analyze`, `Force Refresh`, `Why Decision?`, `Export Worksheet`), semantic decision `StatusBadge` banner, and 6 summary KPI `StatCard`s (`Price`, `Base Value`, `MoS Buy Limit`, `Debt / TTM FCF`, `Investability Score`, `Dividend Yield`).
  * Added `src/focused_financial/ui/analyze_view.py` (276 lines) implementing `AnalyzeView(ttk.Frame)` composing `AnalyzeHeader`, `GateAuditPanels` (re-analyzing after manual gate edits), and the 7-tab Company Detail `ttk.Notebook` (`Valuation`, `Score Breakdown`, `Judgment & Management` combining `JudgmentPanel` + `ManagementPanel`, `Big Five & Red Flags`, `10-Year History`, `Charts`, and `Audit Log & Export`), with live offline recalculation refresh, instant Part A judgment banner refresh, `open_ticker(ticker, *, auto_analyze=True)`, `WhyDecisionDialog`, and Markdown worksheet export.
  * Added `tests/test_ui_analyze_view.py` verifying all 7 sub-tabs in order, stored `open_ticker` loading, Part A failing-judgment banner override, live offline valuation recalculation (`WATCH_LIST -> CANDIDATE`), worksheet export, and background `open_ticker` SEC fetching headlessly via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.analyze_view`: `AnalyzeView`, `WhyDialogLauncher`.
  * `focused_financial.ui.analyze_header`: `AnalyzeBarHandlers`, `AnalyzeHeader`, `effective_banner_info`.

### Issue #91 — Implement `MainWindow` desktop shell and live Tkinter startup wiring (`ui/main_window.py`, `app.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/ui/main_window.py` (189 lines) defining `DEFAULT_WINDOW_TITLE`, `DEFAULT_GEOMETRY` (`1360x860`), `MIN_WIDTH` (`1024`), `MIN_HEIGHT` (`680`), `MainWindow(ttk.Frame)` (applying `apply_dark_theme`, hosting the top header with version badge & clickable missing-SEC-identity amber warning strip, primary 4-tab `ttk.Notebook` across `Analyze Company`, `S&P 500 & Ranking`, `Dividend ETFs`, and `Rules & Settings`, cross-tab `open_ticker` / `open_settings_tab` / refresh hooks, bottom DB path & worker status bar, and clean `shutdown()`), and `launch_desktop_app(context)` wired with `WM_DELETE_WINDOW`.
  * Updated `src/focused_financial/app.py` (157 lines) to lazily import and invoke `launch_desktop_app(context)` when `--headless-smoke` is not passed, keeping `--headless-smoke` fast and pure-engine-verified.
  * Updated `tests/test_app_smoke.py` to test default `main()` GUI launch via monkeypatch alongside subprocess `--headless-smoke` verification.
  * Added `tests/test_ui_main_window.py` verifying headless 4-tab shell assembly, missing-identity warning toggle on settings save, cross-tab `open_ticker` navigation from Ranking & Dividends into Tab 1, DB path status readout, and clean `shutdown()` via withdrawn `tk.Tk()`.
* **Public Interfaces / Modules Available:**
  * `focused_financial.ui.main_window`: `DEFAULT_WINDOW_TITLE`, `DEFAULT_GEOMETRY`, `MIN_WIDTH`, `MIN_HEIGHT`, `MainWindow`, `launch_desktop_app`.
  * Live desktop application entrypoint: `.venv\Scripts\python.exe -m focused_financial` (with `--headless-smoke` preserved for automated verification).
  * Milestone 5 (`epic:tkinter-desktop-ui`) complete across dark theme, reusable widgets, thread-safe `WorkerController` & `DesktopServices`, modal dialogs, 6-panel Matplotlib charts, qualitative judgment & SEC management panels, rules & settings, gate audit panels, offline valuation workbench, S&P 500 batch ranking, SCHD/VIG/VYM dividend screener, Analyze Company 7-tab view, and `MainWindow` live Tkinter startup. Ready for Milestone 6 (`epic:pyinstaller-release`).

### Issue #104 — Add bundled Windows app icon, PE version metadata, and frozen-safe asset loader (`packaging/assets/`, `packaging/version_info.txt`, `engine/assets.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added bundled read-only desktop icon assets `packaging/assets/focused_financial.png` (256×256 PNG) and `packaging/assets/focused_financial.ico` (multi-size 16–256px Windows ICO) plus Windows PE `VSVersionInfo` metadata in `packaging/version_info.txt` matching `focused_financial.__version__` (`0.1.0`, `FocusedFinancial.exe`).
  * Added `src/focused_financial/engine/assets.py` (61 lines) implementing `ASSETS_REL_DIR`, `APP_ICO_NAME`, `APP_PNG_NAME`, traversal-guarded `resolve_asset_path(paths, filename)` strictly resolving under `paths.bundle_dir` (`sys._MEIPASS` when frozen, repo root in source checkouts), `app_icon_path`, and `app_png_icon_path` with zero GUI imports.
  * Updated `src/focused_financial/ui/main_window.py` (211 lines) with `_apply_window_icon` applying the bundled `.ico` (with PNG `iconphoto` fallback) gracefully in `launch_desktop_app`.
  * Added `tests/test_assets.py` verifying committed ICO/PNG headers, `version_info.txt` alignment, simulated frozen `_MEIPASS` asset resolution, traversal rejection, and graceful headless icon attachment.
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.assets`: `ASSETS_REL_DIR`, `APP_ICO_NAME`, `APP_PNG_NAME`, `resolve_asset_path`, `app_icon_path`, `app_png_icon_path`.
  * Bundled read-only resources: `packaging/assets/focused_financial.ico`, `packaging/assets/focused_financial.png`, `packaging/version_info.txt`.

### Issue #105 — Add rotating file logging, windowed-safe streams, and full Tk/Matplotlib `--headless-smoke` checks (`engine/logging_setup.py`, `app.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `src/focused_financial/engine/logging_setup.py` (104 lines) implementing `LOGGER_NAME`, `LOG_FILENAME`, `MAX_LOG_BYTES` (2 MB), `LOG_BACKUP_COUNT` (3), duplicate-free/retargetable UTF-8 `configure_logging(logs_dir)`, `--windowed`-safe `safe_write(stream, message)` (no-oping when `sys.stdout`/`sys.stderr` are `None`), and `install_excepthook()` recording uncaught exceptions into `logs/focused_financial.log`.
  * Updated `src/focused_financial/app.py` (189 lines) to configure rotating logging in `build_app_context`, install the crash logger in `main()`, use `safe_write` for all CLI streams, and expand `run_headless_smoke` to verify SQLite WAL + all 7 tables, writable `sec_cache/` & `logs/` dirs (distinct from `bundle_dir`), bundled `.ico` asset presence, and headless Tkinter dark theme + Matplotlib `FigureCanvasTkAgg` (`ChartsPanel`) bootstrap & teardown.
  * Added `tests/test_logging_smoke.py` and updated `tests/test_app_smoke.py` verifying rotating log file creation/retargeting, `sys.stdout=None` / `sys.stderr=None` safety, uncaught exception logging, missing-icon failure detection, and full subprocess `--headless-smoke` verification (`gui=ok` + `logs/focused_financial.log`).
* **Public Interfaces / Modules Available:**
  * `focused_financial.engine.logging_setup`: `LOGGER_NAME`, `LOG_FILENAME`, `MAX_LOG_BYTES`, `LOG_BACKUP_COUNT`, `LOG_FORMAT`, `configure_logging`, `safe_write`, `install_excepthook`.
  * `focused_financial.app`: `EXPECTED_CHART_PANELS` + hardened `run_headless_smoke`.

### Issue #106 — Add PyInstaller standalone Windows `.exe` spec, launcher, and build helper (`packaging/focused_financial.spec`, `packaging/entrypoint.py`, `packaging/build_exe.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `packaging/entrypoint.py` (8 lines) thin top-level PyInstaller launcher invoking `focused_financial.app.main`.
  * Added `packaging/focused_financial.spec` configuring a `--onefile --windowed` (`console=False`, `upx=False`) Windows executable `dist/FocusedFinancial.exe` bundling `packaging/assets/` (`focused_financial.ico`, `focused_financial.png`), `packaging/version_info.txt`, `certifi` CA bundle, `matplotlib.backends.backend_tkagg`, `tkinter`, `sqlite3`, `focused_financial`, and `yfinance` while excluding dev/unused GUI frameworks (`PyQt5/6`, `PySide2/6`, `wx`, `IPython`, `jupyter`, `pytest`, `mypy`, `ruff`).
  * Added `packaging/build_exe.py` (74 lines) compiling `dist/FocusedFinancial.exe`, computing its size & SHA-256 checksum, and verifying the compiled binary via `--headless-smoke --data-dir <temp>` (checking exit `0`, `valuation.db`, and `"headless smoke OK"` in `logs/focused_financial.log`).
  * Added `tests/test_packaging_spec.py` statically validating `entrypoint.py`, `build_exe.py`, and `focused_financial.spec`.
  * Verified live PyInstaller build (`dist\FocusedFinancial.exe`, 60.80 MB) and `dist\FocusedFinancial.exe --headless-smoke` exit code `0` (`tables=7, gui=ok`), while keeping `dist/` and `build/` gitignored.
* **Public Interfaces / Packaging Artifacts Available:**
  * `packaging/focused_financial.spec` — version-controlled PyInstaller build spec.
  * `packaging/entrypoint.py` — PyInstaller launcher entrypoint.
  * `packaging/build_exe.py` — automated build + SHA-256 + `--headless-smoke` verification CLI (`sha256_file`, `build_executable`, `smoke_test_executable`, `main`).

### Issue #107 — Add compiled `FocusedFinancial.exe` integration tests for portable, LocalAppData, and zero-Python PATH modes (`tests/test_exe_release.py`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `tests/test_exe_release.py` (138 lines) verifying the compiled `FocusedFinancial.exe` binary end-to-end when `FOCUSED_FINANCIAL_TEST_EXE` is set (and skipping cleanly in 0.10s during fast unit runs when unset):
    * `_isolated_env` strips `PYTHONHOME`, `PYTHONPATH`, `VIRTUAL_ENV`, `FOCUSED_FINANCIAL_DATA_DIR`, and all Python/venv `PATH` entries to simulate a target Windows PC with zero Python installed.
    * `test_exe_headless_smoke_data_dir_override_and_zero_python_path` verifies `--headless-smoke --data-dir <tmp>` initializes WAL `valuation.db` (all 7 tables), `sec_cache/`, and `logs/focused_financial.log` (`headless smoke OK`, `gui=ok`).
    * `test_exe_portable_mode_uses_sibling_data_dir` verifies a sibling `data/` directory beside a copied `FocusedFinancial.exe` captures all mutable data without touching `LOCALAPPDATA`.
    * `test_exe_standard_mode_uses_localappdata_not_exe_dir` verifies standard frozen mode writes strictly into `%LOCALAPPDATA%\FocusedFinancial\` with zero files written beside the `.exe`.
* **Public Interfaces / Verification Suites Available:**
  * `tests/test_exe_release.py` — activated via `$env:FOCUSED_FINANCIAL_TEST_EXE = (Resolve-Path dist\FocusedFinancial.exe).Path` in local release checks and Windows CI.

### Issue #108 — Add Windows CI/Release GitHub Actions workflow and v0.1.0 release documentation (`.github/workflows/ci-release.yml`, `README.md`)
* **Date:** 2027-01-01
* **Changes:**
  * Added `.github/workflows/ci-release.yml` running on `windows-latest` for PRs, pushes to `main`, `v*` semver tags, and `workflow_dispatch`: runs `ruff check`, `ruff format --check`, `mypy src`, `pytest -v`, builds `dist\FocusedFinancial.exe` via `packaging/focused_financial.spec`, runs `dist\FocusedFinancial.exe --headless-smoke` + `tests/test_exe_release.py`, generates `dist\SHA256SUMS.txt`, uploads `FocusedFinancial-win64` artifacts, and publishes GitHub Releases automatically on `v*` tags (`permissions: contents: write` scoped strictly to the release job).
  * Updated `README.md` to reflect the completed v0.1.0 desktop application and standalone Windows `.exe` end-user Standard (`%LOCALAPPDATA%\FocusedFinancial\`) vs. Portable (`data/` sibling folder) usage, local `packaging/build_exe.py` / `PyInstaller` commands, and frozen binary verification instructions, while preserving all Mermaid diagrams and retiring stale pre-Milestone-1 prototype/planned notes.
  * Added `tests/test_release_workflow.py` validating `.github/workflows/ci-release.yml` mandatory checks and `README.md` v0.1.0 alignment.
* **Public Interfaces / Release Pipeline Complete:**
  * `.github/workflows/ci-release.yml` — automated Windows CI, frozen `.exe` verification, artifact upload, and `v*` tag GitHub Release publishing.
  * **Milestone 6 (`epic:pyinstaller-release`) complete** — all 6 roadmap milestones (`v0.1.0`) delivered and verified end-to-end.
