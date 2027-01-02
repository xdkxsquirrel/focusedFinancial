# Focused Financial

> **A standalone Windows desktop SEC EDGAR fundamental screening, valuation, and qualitative research workstation — zero Python installation required.**

[![Target Platform](https://img.shields.io/badge/Platform-Windows%20Standalone%20.exe-0078D6?style=flat-square)](#standalone-windows-executable-pyinstaller)
[![GUI](https://img.shields.io/badge/GUI-Python%20Tkinter%20%2F%20ttk-3776AB?style=flat-square)](#desktop-workstation-screens--user-experience)
[![Packaging](https://img.shields.io/badge/Packaging-PyInstaller%20One--File-FF9900?style=flat-square)](#standalone-windows-executable-pyinstaller)
[![Storage](https://img.shields.io/badge/Database-Local%20SQLite%20WAL-003B57?style=flat-square)](#local-sqlite-persistence-schema)
[![Code Quality](https://img.shields.io/badge/Quality-Ruff%20%2B%20Mypy%20%2B%20AST%20Guardrails-2ECC71?style=flat-square)](#pythonic-clean-code--engineering-standards)

**Focused Financial** screens US-listed companies directly from **SEC EDGAR filings** (10-K, 10-Q, DEF 14A, 8-K, Form 4, and Form N-PORT) inside a fast, dark-themed native desktop application built with **Python**, **Tkinter (`ttk`)**, **Matplotlib**, and **SQLite**, distributed as a single self-contained **PyInstaller Windows `.exe`**.

It enforces disciplined value-investing precedence:
1. **Mandatory eligibility gates first** — from filed balance sheets, cash-flow statements, and proxy/10-K governance text.
2. **Intrinsic valuation second** — 10-year shareholder cash-flow DCF (or DDM for REITs, banks, and insurers) with Town Sticker Price, Payback Time, and Reverse DCF cross-checks.
3. **Price comparison last** — strictly against a pre-committed Margin-of-Safety policy.

> **Important Philosophy:** Focused Financial **never says "BUY."** No cheap price, high yield, or 95/100 score can override a failed balance-sheet or governance gate. Qualitative judgment checks (meaning, moat, management integrity, thesis, and sell triggers) always remain yours.

---

## Table of Contents

1. [Why Focused Financial?](#why-focused-financial)
2. [Core Investing Rules & Decision Pipeline](#core-investing-rules--decision-pipeline)
3. [Desktop Workstation Screens & User Experience](#desktop-workstation-screens--user-experience)
4. [Valuation Engine & 100-Point Investability Score](#valuation-engine--100-point-investability-score)
5. [Dividend ETF Screening (SCHD, VIG, VYM)](#dividend-etf-screening-schd-vig-vym)
6. [System Architecture & Boundary Isolation](#system-architecture--boundary-isolation)
7. [Non-Blocking Desktop Concurrency & SEC Rate Limiting](#non-blocking-desktop-concurrency--sec-rate-limiting)
8. [Local SQLite Persistence Schema](#local-sqlite-persistence-schema)
9. [Standalone Windows Executable (PyInstaller)](#standalone-windows-executable-pyinstaller)
10. [Pythonic Clean Code & Engineering Standards](#pythonic-clean-code--engineering-standards)
11. [Autonomous GitHub Development Workflow](#autonomous-github-development-workflow)
12. [Implementation Roadmap](#implementation-roadmap)
13. [Developer Setup, Configuration & Limits](#developer-setup-configuration--limits)

---

## Why Focused Financial?

| Capability | Focused Financial Desktop App |
|---|---|
| **Distribution** | Single standalone Windows `.exe` built with **PyInstaller** — double-click and run with **zero Python installation**, zero web server, and zero browser localhost setup. |
| **Primary Data Truth** | Authoritative **SEC EDGAR** rendered financial statements ("R" pages via `FilingSummary.xml`), XBRL Company Facts, 10-K/DEF 14A governance filings, 8-K/Form 4 records, and Form N-PORT ETF holdings. |
| **Optional Market Data** | Live prices, beta, split history, and ex-dividend history via `yfinance` — gates work strictly from SEC filings even when market feeds are offline. |
| **Full Local Ownership** | 100% local SQLite database (`valuation.db`) and size-capped gzip SEC cache (`sec_cache/`). Your judgment reviews, manual overrides, and decision logs never leave your PC. |
| **Auditability** | Every gate verdict links to filing evidence; every manual override requires a source note and automatically expires (`UNVERIFIED`) when a newer filing arrives. |
| **Clean Codebase** | Pure Python domain engine strictly decoupled from Tkinter, small single-purpose functions (<= 35 lines), cohesive classes, strict `mypy` typing, `ruff` linting, and automated AST guardrails. |

---

## Core Investing Rules & Decision Pipeline

Every company passes through the same uncompromising decision precedence. A failed gate keeps a company out of contention at **any** price.

```mermaid
flowchart TD
    START["User Inputs Ticker or Starts Batch Run"] --> FETCH["Fetch SEC EDGAR Filings and Optional Market Price"]
    FETCH --> CLASSIFY["Classify Company Scope"]

    CLASSIFY -->|"Ordinary / Insurer / Financial"| G1_ORD["Gate 1: Debt / TTM FCF <= 4.0x and FCF > 0"]
    CLASSIFY -->|"Equity REIT"| G1_REIT["Gate 1: REIT Tests R1-R4"]
    CLASSIFY -->|"Mortgage / Lending REIT"| G1_MREIT["Gate 1: Ineligible Mortgage REIT"]
    CLASSIFY -->|"Bank"| G1_BANK["Gate 1: Bank Tests K1-K4"]

    G1_ORD --> G2["Gate 2: Governance Gate"]
    G1_REIT --> G2
    G1_MREIT --> G2
    G1_BANK --> G2

    G2 --> CHECK{"Mandatory Gate Outcomes"}
    CHECK -->|"Any Gate FAIL"| DNI["DO NOT INVEST - Buy Limit: NONE"]
    CHECK -->|"Any Gate UNVERIFIED"| DNIY["DO NOT INVEST YET - Reconcile Filings"]
    CHECK -->|"Both Gates PASS"| VAL["Run 10-Year DCF or DDM Valuation + Share-Count Verification"]

    VAL --> SHARES{"Share Basis & Price Valid?"}
    SHARES -->|"Uncertain Splits / Missing Price"| WATCH["WATCH-LIST - Verify Shares or Price"]
    SHARES -->|"Verified"| MOS{"Market Price <= Conditional MoS Price?"}

    MOS -->|"No"| WATCH
    MOS -->|"Yes"| CAND["CANDIDATE - Price Meets Policy"]

    CAND --> JCHECK{"Your Qualitative Review Has Any 1/5 Score?"}
    WATCH --> JCHECK
    JCHECK -->|"Yes (Fails B1/B2/B5/S1)"| JFAIL["DO NOT INVEST - YOUR JUDGMENT"]
    JCHECK -->|"No"| FINAL["Ranked & Ready for B1-B12 Checklist Export"]

    style DNI fill:#4a1d2a,stroke:#f7768e,color:#f7768e
    style JFAIL fill:#4a1d2a,stroke:#f7768e,color:#f7768e
    style DNIY fill:#4a3b1d,stroke:#e0af68,color:#e0af68
    style WATCH fill:#1e2d4a,stroke:#7aa2f7,color:#7aa2f7
    style CAND fill:#1d3d2a,stroke:#9ece6a,color:#9ece6a
```

### Enforced Rules & Screening Thresholds

| Rule / Check | Enforcement | Core Specification |
|---|---|---|
| **Financial-Strength Gate (Ordinary)** | **Binding** | `Total Debt / TTM FCF <= 4.0x` (unrounded) and `TTM FCF > 0`. Total debt = current borrowings + current maturities + non-current borrowings + finance leases (no cash netting, operating leases excluded). TTM FCF = FY + current YTD - prior YTD operating cash flow minus *all* cash capex (including capitalized software and intangibles). |
| **Financial-Strength Gate (Equity REITs)** | **Binding** | All 4 filing-verified tests required: **R1** Net Debt / EBITDAre <= 5.0x, **R2** Fixed-Charge Coverage >= 3.0x, **R3** Dividend / AFFO <= 80%, **R4** 12-month funding coverage >= 100% & stressed coverage >= 2.0x. Mortgage/lending REITs remain ineligible. |
| **Financial-Strength Gate (Banks)** | **Binding** | All 4 filing-verified tests required: **K1** CET1 >= 12% (+3pp headroom) & Tier 1 leverage >= 6%, **K2** LCR >= 120% & NSFR >= 110%, **K3** NPL <= 2% & Allowance/NPL >= 100%, **K4** documented severe-downside pass. |
| **Governance Gate** | **Binding** | **No dual-class / super-voting or controlled companies.** Scans 10-K cover share classes plus 10-K and DEF 14A proxy text for controlled-company status, super-voting/low-vote shares, board-election dominance, fixed voting blocks (20%-95%), and non-voting public share classes—filtering out negated, eliminated, blank-check preferred, and 5%-holder false positives. |
| **Manual Filing Overrides** | **Filing-Tied** | Any manual correction (debt/FCF reconciliation, REIT/bank tests, governance determination) requires a source note, is pinned to the filing accession checked against, and automatically expires to `UNVERIFIED` when a newer filing arrives. |
| **Margin-of-Safety Policy** | **Pre-Committed** | Policy chosen *before* price comparison: DCF Base `-25%`, `-30%`, `-40%` (default), `-50%`, or Phil Town `50%` of Sticker Price. Buy limit rounds **down** to the cent. |
| **Big Five, ROIC & Red Flags** | **Investigate** | Non-binding prompts recorded for explanation: 10/5/3/1-yr CAGR >= 10% (Sales, EPS, Equity/BVPS, FCF), ROIC >= 10%, Town LT Debt / Normalized FCF <= 3.0x, EBIT/Interest >= 8.0x, plus accruals, SBC > 15% CFO, goodwill > 40% assets, receivables/inventory divergence, share dilution, and debt-funded distributions. |

---

## Desktop Workstation Screens & User Experience

Focused Financial replaces a localhost Django browser interface with a **native, multi-tab Tkinter (`ttk`) desktop workstation** styled with a clean dark palette (`#1e1e2e` canvas, `#2a2a3e` cards, semantic green/red/amber/blue badges) and embedded **Matplotlib** charts.

```mermaid
flowchart LR
    APP["Focused Financial Desktop Window"] --> T1["Tab 1: Analyze Company"]
    APP --> T2["Tab 2: S&P 500 & Ranking"]
    APP --> T3["Tab 3: Dividend ETFs"]
    APP --> T4["Tab 4: Rules & Settings"]

    T1 --> A_TOP["Ticker Bar + Decision Banner + Stat Cards"]
    T1 --> A_GATES["Financial & Governance Gate Audit Panels + Manual Entry Dialogs"]
    T1 --> A_SUB["Company Detail Notebook"]
    A_SUB --> S1["Valuation (Editable DCF/DDM + Cross-Checks)"]
    A_SUB --> S2["Investability Score Breakdown"]
    A_SUB --> S3["Judgment & Management (1-5 Reviews + 8-K/Form 4/Proxy)"]
    A_SUB --> S4["Big Five & Red Flags"]
    A_SUB --> S5["10-Year Financial History Table"]
    A_SUB --> S6["Embedded Matplotlib Charts (6 Panels)"]
    A_SUB --> S7["Decision Audit Log + Export Markdown Worksheet"]

    T2 --> R_CTRL["Load/Refresh S&P 500 or Custom Tickers + Progress & Stop"]
    T2 --> R_FILT["Filter Bar (Decision, Sector, Commodity, Reviewed, Review Due)"]
    T2 --> R_TBL["Sortable Treeview + Why-Decision Inspector + Double-Click Open"]

    T3 --> D_CTRL["Refresh SCHD / VIG / VYM via SEC N-PORT + Min-Yield Slider"]
    T3 --> D_TBL["Ranked Dividend Table + Yield Breakdown & Unmatched Report"]

    T4 --> CFG["Active Threshold Reference + SEC Identity + Valuation Defaults + Cache Tools"]
```

### Highlighted Desktop Features

* **Single-Company Analyzer:** Instant search bar, refresh-from-SEC button, prominent semantic **Decision Banner**, summary KPI cards, side-by-side **Financial-Strength** and **Governance** audit panels with inline manual-entry modals, and 7 deep-dive sub-tabs.
* **Interactive Valuation Workbench:** Edit Bear / Base / Bull growth rates, terminal growth, cost of equity, share count overrides, and Margin-of-Safety policy live—instantly recalculating intrinsic values and conditional buy limits without re-downloading SEC filings.
* **Embedded 6-Chart Matplotlib Dashboard:** Native zoomable/exportable desktop charts for Revenue & Operating Income, Operating Cash Flow vs. Capex & FCF, Debt vs. Cash, 10-Year ROIC / ROE Trend, Per-Share EPS & FCF, and Price vs. Intrinsic Value / MoS bands.
* **Qualitative Judgment & Management Tab:** Record dated, **append-only** 1–5 reviews across 7 dimensions (*Understandable Business B1*, *Moat B2*, *Management Candor*, *Capital Allocation*, *Owner Orientation*, *CEO & Strategy B5*, and *Business Direction S1*), trend arrows (improving/stable/deteriorating), conviction level, thesis, **"I am wrong if"** triggers, and review-due reminders (triggered automatically by date, new 10-K/10-Q/proxy, 8-K CEO/CFO/auditor/restatement events, or a tripped trigger). Includes on-demand SEC loader for **5-year 8-K leadership/audit events**, **12-month Form 4 insider open-market trades** (separating planned 10b5-1 sales), and **proxy Pay-vs.-Performance tables**.
* **One-Click Markdown Worksheet Export:** Exports a clean, pre-filled one-page screening checklist (`.md`) combining automated SEC gate data, valuation scenarios, and your latest qualitative review into any folder via native Windows Save dialog.
* **S&P 500 & Custom Batch Screener:** Downloads S&P 500 constituents (Wikipedia -> SPY holdings fallback -> saved fallback) or accepts your own pasted ticker list. Processes chunks asynchronously with a live progress bar, ETA, **Stop** button, and automatic 24-hour / version-aware resumption.

---

## Valuation Engine & 100-Point Investability Score

### Valuation Methodology

* **Primary Model (10-Year FCFE DCF):**
  * Starting cash flow per share: `CF0 = (TTM Operating Cash Flow - All Cash Capex - Stock-Based Compensation) / Verified All-Class Shares`.
  * Explicit 10-year projection (Years 1–5 growth `g1`, Years 6–10 growth `g2`) plus terminal value (`CF10 * (1 + gT) / (k - gT)`), discounted at CAPM Cost of Equity (`max(8%, RiskFree + Beta * ERP)`). Debt is not double-subtracted because cash flows are already after interest and taxes.
  * Bear / Base / Bull scenarios generated mechanically as dated starting points, fully editable and savable per ticker.
* **Adapted Model (REITs, Banks & Insurers):** Dividend Discount Model (DDM) with conservative growth caps (`<= 5%`) and minimum discount rate (`>= 9%`).
* **Cross-Checks (Never Averaged):** Phil Town **Sticker Price** (15% MARR, 15% growth cap, 80th-percentile historical P/E), **Payback Time** (undiscounted years to recoup price), and **Reverse DCF** (implied 10-year growth baked into today's share price).
* **Share-Count & Cyclicality Safeguards:** Automatically reconciles stock splits and 1,000x/1,000,000x XBRL share-count tagging errors against `Net Income / Diluted EPS`. Flags uncertain share bases (blocking `CANDIDATE` until verified) and flags cyclical starting cash flow diverging by `> 25%` from its 3-year average.

### Investability Ranking Formula

Companies are ordered by **Decision Tier first** (`Candidate` -> `Watch-list` -> `Do not invest yet` -> `Do not invest`), and within each tier by a **0–100 score** where quality and balance-sheet strength outweigh cheapness:

```mermaid
xychart-beta
    title "Investability Score Weight Distribution (100 Points Max)"
    x-axis ["Quality & Moat", "Price & MoS", "Fin Strength", "Owner & Mgmt", "Big 5 Growth"]
    y-axis "Maximum Points" 0 --> 35
    bar [30, 25, 20, 15, 10]
```

| Pillar / Adjustment | Max Points | Inputs & Threshold Anchors |
|---|---:|---|
| **Business Quality & Moat** | **30** | 10-yr ROIC median (12 pts; ROE for financials), years with ROIC >= 10% (8 pts), 10-yr operating-margin stability (5 pts), 3-yr Capex/CFO capital lightness (5 pts). |
| **Price & Margin of Safety** | **25** | Discount to DCF/DDM base value (10 pts), owner-earnings or dividend yield (10 pts), reverse-DCF implied growth vs. historical growth (5 pts). |
| **Financial Strength** | **20** | Headroom below 4.0x Debt/FCF limit (12 pts; or REIT/Bank pass credit), EBIT / Interest coverage (4 pts), Town LT Debt / Normalized FCF (4 pts). |
| **Owner Earnings & Mgmt** | **15** | FCF / Net Income backing (4 pts), SBC / CFO discipline (4 pts), 5-yr share-count trend (4 pts), continuous profit record (3 pts). |
| **Growth (Big Five)** | **10** | Sales, EPS, Book Value/Share, and FCF across 10/5/3/1 years vs. 10% benchmark. |
| **Red-Flag Penalties** | **-10 max** | `-2` each for accruals, receivables/inventory outgrowing sales, goodwill > 40% of assets, or debt-funded distributions. |
| **Commodity Producer Penalty** | **-5** | Applied by SIC code (oil/gas, refining, mining, fertilizers, steel, aluminum, resins, pulp/paper) to reflect unpredictable 10-year commodity cycles. |
| **Missing Evidence Rule** | **0.3x weight** | Missing inputs never score neutral (`0.5`) or pass — uncertainty always carries a cost (`0.3` of component weight). |

---

## Dividend ETF Screening (SCHD, VIG, VYM)

Focused Financial includes a dedicated **Dividend ETF Screener** covering **SCHD**, **VIG**, and **VYM**:

* **SEC Form N-PORT Holdings Ingestion:** Pulls quarterly public N-PORT filings directly from SEC EDGAR (no fragile ETF-provider web scraping).
* **Price-Confirmed Ticker Resolution:** Matches issuer names & CUSIPs to SEC tickers and confirms every match against report-date market price (`Position Value / Shares` within 1% of split-adjusted close). Unconfirmed holdings are listed transparently rather than guessed.
* **Smart Annual Dividend & Yield Engine:**
  * Detects monthly, quarterly, semiannual, and annual schedules from payment date gaps.
  * Filters out one-off **special dividends** (`>= 1.5x` regular rate reverting afterward) and odd stray distributions.
  * Detects **variable-dividend payers** (summing trailing 12 months) and **suspended/ended dividends** (`> 2 months` overdue -> `$0`).
  * Cross-checks Yahoo ex-dividend history against 10-K dividends declared per share and flags `> 30%` discrepancies.

---

## System Architecture & Boundary Isolation

Focused Financial enforces a strict **two-layer architectural boundary** so every financial rule, parser, and valuation formula stays completely independent of Tkinter and 100% testable headlessly.

```mermaid
flowchart TB
    subgraph UI_LAYER["src/focused_financial/ui/ (Thin Tkinter Presentation Layer)"]
        MAINWIN["MainWindow & ttk.Notebook Navigation"]
        VIEWS["Focused Screen Frames (Analyze, Ranking, Dividends, Rules)"]
        CHARTS["Matplotlib FigureCanvasTkAgg Panels"]
        WORKER["WorkerController (ThreadPool + Queue + root.after)"]
    end

    subgraph ENTRY["src/focused_financial/app.py (Composition Root)"]
        PATHS["Frozen / Source Path Resolver (sys._MEIPASS vs Data Dir)"]
        CLI["CLI & --headless-smoke Entrypoint"]
    end

    subgraph ENGINE["src/focused_financial/engine/ (Pure Python Domain Core - ZERO Tkinter Imports)"]
        ORCH["AnalysisOrchestrator & BatchRunner"]
        SEC["SecClient (Rate Limiter + Gzip Cache) & MarketProvider"]
        PARSE["Statements R-Page, XBRL & Governance Scanners"]
        RULES["Classifier, Eligibility Gates & Decision Engine"]
        VAL["DCF / DDM Valuation, Big Five & Investability Scorer"]
        DIV["N-PORT ETF Universe & Dividend Rate Engine"]
        JUDG["Judgment Tracker, 8-K/Form 4 Mgmt & Worksheet Exporter"]
        STORE["SQLite Store (WAL Mode Repository)"]
    end

    subgraph EXTERNAL["External Data Feeds"]
        EDGAR["SEC EDGAR APIs & Filings"]
        YF["Yahoo Finance (Optional Prices & Dividends)"]
        IDX["Wikipedia / SPY Constituents"]
    end

    subgraph STORAGE["Local Persistent Storage"]
        DB["valuation.db (SQLite)"]
        CACHE["sec_cache/ (Gzip, 1.5 GB Cap)"]
        SETTINGS["settings.json"]
    end

    ENTRY --> UI_LAYER
    ENTRY --> ENGINE
    UI_LAYER -->|"Typed Requests & Frozen Dataclasses"| WORKER
    WORKER -->|"Background Execution"| ORCH
    ORCH --> SEC
    ORCH --> PARSE
    ORCH --> RULES
    ORCH --> VAL
    ORCH --> DIV
    ORCH --> JUDG
    ORCH --> STORE

    SEC --> EDGAR
    SEC --> YF
    ORCH --> IDX
    STORE --> DB
    SEC --> CACHE
    PATHS --> SETTINGS
```

### Target Repository Structure

```text
focusedFinancial/
├── AGENTS.md                         # Autonomous task protocol & Pythonic clean-code rules
├── CLAUDE.md                         # Claude Code directive (@AGENTS.md)
├── PROGRESS.md                       # Append-only architectural & interface log
├── README.md                         # Product specification & architecture blueprint
├── pyproject.toml                    # Dependencies, Ruff, Mypy & Pytest configuration
├── .github/
│   └── ISSUE_TEMPLATE/
│       └── agent-task.md             # Canonical machine-parseable GitHub Issue template
├── packaging/
│   ├── focused_financial.spec        # PyInstaller standalone Windows .exe spec
│   └── assets/                       # App icon & read-only bundled metadata
├── src/
│   └── focused_financial/
│       ├── __init__.py
│       ├── __main__.py               # `python -m focused_financial` launcher
│       ├── app.py                    # Composition root, frozen paths, --headless-smoke
│       ├── engine/                   # Pure Python domain core (NO tkinter imports)
│       │   ├── config.py             # Policy thresholds & runtime settings
│       │   ├── models.py             # Frozen dataclasses & domain Enums
│       │   ├── sec_client.py         # <= 10 req/s rate-limited HTTP client + gzip cache
│       │   ├── filings.py            # Submissions API & filing discovery
│       │   ├── xbrl.py               # CompanyFacts extraction & restatement handling
│       │   ├── statements.py         # SEC FilingSummary.xml & R-page table parser
│       │   ├── financials.py         # Debt, TTM FCF, split detection & annual history
│       │   ├── classification.py     # Ordinary / REIT / Bank / Insurer / Commodity
│       │   ├── governance.py         # Dual-class & controlled-company text detector
│       │   ├── gates.py              # Financial-strength & governance gate evaluators
│       │   ├── dcf.py                # 10-yr FCFE DCF, DDM, Sticker, Payback, Reverse DCF
│       │   ├── decision.py           # Strict decision precedence & what-would-change
│       │   ├── metrics.py            # Big Five, ROIC series & Section 14 red flags
│       │   ├── ranking.py            # 0-100 investability scoring & tier ordering
│       │   ├── market.py             # Optional yfinance quotes, beta & price history
│       │   ├── dividends.py          # Schedule, special/variable/suspended dividend engine
│       │   ├── dividend_universe.py  # Form N-PORT parser & price-confirmed matching
│       │   ├── index_members.py      # S&P 500 constituent loader with fallbacks
│       │   ├── judgment.py           # Dated reviews, direction metrics & review-due checks
│       │   ├── management.py         # 8-K events, Form 4 insider trades & proxy pay table
│       │   ├── explain.py            # Plain-English "Why this decision?" builder
│       │   ├── worksheet.py          # One-page Markdown checklist exporter
│       │   ├── batch.py              # Resumable multi-ticker chunked batch runner
│       │   ├── analysis.py           # Single-company end-to-end orchestrator
│       │   └── store.py              # SQLite WAL persistence repository
│       └── ui/                       # Thin Tkinter / ttk presentation layer
│           ├── theme.py              # Dark palette & ttk Style configuration
│           ├── worker.py             # Thread pool + Queue + root.after + Cancel Event
│           ├── main_window.py        # Root frame & primary Notebook shell
│           ├── analyze_view.py       # Single-company screen & detail sub-tabs
│           ├── gate_panels.py        # Financial/Governance audit cards & manual modals
│           ├── valuation_panel.py    # Editable DCF/DDM & MoS policy panel
│           ├── judgment_panel.py     # Qualitative review form, history & 8-K/Form 4 view
│           ├── charts_panel.py       # 6 embedded Matplotlib financial charts
│           ├── ranking_view.py       # S&P 500 & custom ticker ranked Treeview
│           ├── dividends_view.py     # SCHD/VIG/VYM screener & yield breakdown
│           ├── rules_settings_view.py# Live rules reference & SEC identity settings
│           └── dialogs.py            # "Why decision?" modal, progress & export dialogs
└── tests/
    ├── test_architecture_guardrails.py  # AST check: engine isolation, <=35-line functions
    ├── fixtures/                        # Offline SEC JSON/HTML/N-PORT test fixtures
    └── test_*.py                        # Deterministic unit & headless Tk smoke tests
```

---

## Non-Blocking Desktop Concurrency & SEC Rate Limiting

Tkinter requires all UI updates to happen strictly on the main thread, while screening 500 S&P 500 companies or 1,000+ ETF holdings requires sustained SEC EDGAR requests over 20–30 minutes. Focused Financial coordinates background threads with a thread-safe `queue.Queue` and `root.after(...)` polling so the window stays snappy and cancellable at all times.

```mermaid
sequenceDiagram
    actor User
    participant UI as Tkinter Main Thread
    participant CTRL as WorkerController
    participant POOL as Background Worker Thread
    participant SEC as Rate-Limited SecClient
    participant DB as SQLite Store (WAL)

    User->>UI: Click "Analyze Ticker" or "Screen S&P 500"
    UI->>CTRL: submit_job(task, cancel_event)
    CTRL->>POOL: Launch daemon worker thread
    UI->>UI: Start root.after(50ms) queue drain loop

    loop For each ticker or filing step
        POOL->>SEC: Request filing or XBRL JSON
        alt Cache Hit (valid TTL or immutable accession)
            SEC-->>POOL: Return gzip-cached response
        else Cache Miss
            SEC->>SEC: Acquire rate-limit slot (<= 10 req/s)
            SEC-->>POOL: Fetch from SEC EDGAR and cache
        end
        POOL->>DB: Save analysis, filing extraction & decision log
        POOL->>CTRL: Push ProgressEvent(done, total, current, eta) to Queue
        UI->>CTRL: Poll Queue on main thread via root.after
        UI->>User: Update ProgressBar, ETA label & live table
    end

    opt User clicks "Stop"
        User->>UI: Click Stop button
        UI->>CTRL: cancel_event.set()
        POOL->>CTRL: Push CancelledEvent(analyzed, reused, failed)
    end

    POOL->>CTRL: Push CompletedEvent(typed result) to Queue
    UI->>User: Render Decision Banner, Tabs & Charts
```

---

## Local SQLite Persistence Schema

All data lives locally in a single SQLite database (`WAL` journal mode for safe concurrent reads during batch screens). Manual entries pin to a filing `basis` so newer filings automatically expire stale reconciliations, while qualitative `JUDGMENTS` and `ANALYSIS_LOG` entries are strictly append-only.

```mermaid
erDiagram
    ANALYSES {
        TEXT ticker PK
        INTEGER cik
        TEXT name
        TEXT analyzed_at
        TEXT decision
        TEXT financial_status
        TEXT governance_status
        TEXT summary_json
        TEXT result_json
    }

    ANALYSIS_LOG {
        INTEGER id PK
        TEXT ticker FK
        TEXT analyzed_at
        TEXT decision
        TEXT financial_status
        TEXT governance_status
        REAL debt_to_fcf
        REAL price
        REAL base_value
        REAL mos_price
        TEXT policy
        TEXT basis
    }

    MANUAL_INPUTS {
        TEXT ticker PK
        TEXT section PK
        TEXT data_json
        TEXT entered_at
        TEXT basis
    }

    JUDGMENTS {
        INTEGER id PK
        TEXT ticker FK
        TEXT reviewed_at
        TEXT data_json
        TEXT basis
    }

    INDEX_MEMBERS {
        TEXT index_name PK
        TEXT ticker PK
        TEXT name
        TEXT sector
        TEXT sub_industry
        TEXT cik
        REAL weight
        TEXT source
        TEXT fetched_at
        TEXT data_json
    }

    DIVIDENDS {
        TEXT ticker PK
        TEXT data_json
        TEXT updated_at
    }

    FILING_CACHE {
        TEXT key PK
        TEXT data_json
        TEXT created_at
    }

    ANALYSES ||--o{ ANALYSIS_LOG : "records state transitions"
    ANALYSES ||--o{ MANUAL_INPUTS : "pins filing overrides"
    ANALYSES ||--o{ JUDGMENTS : "tracks append-only reviews"
    INDEX_MEMBERS }o--o| ANALYSES : "links screened constituents"
    INDEX_MEMBERS }o--o| DIVIDENDS : "joins dividend rates"
```

---

## Standalone Windows Executable (PyInstaller)

End users will **never need Python, pip, virtual environments, or a terminal** installed. Focused Financial packages into a standalone Windows executable using a version-controlled `packaging/focused_financial.spec` file.

```mermaid
flowchart LR
    SRC["Python Source + Lean Dependencies"] --> SPEC["packaging/focused_financial.spec"]
    ASSETS["Icons & Static Bundled Assets"] --> SPEC
    SPEC --> PYI["PyInstaller --onefile --windowed"]
    PYI --> EXE["dist/FocusedFinancial.exe"]

    EXE --> SMOKE["Automated CI Check: FocusedFinancial.exe --headless-smoke"]
    EXE --> RUN["End-User Double-Click (No Python Needed)"]

    RUN --> MEI["Read-Only Bundled Assets via sys._MEIPASS"]
    RUN --> DATA["Writable User Data Dir"]
    DATA --> PORT{"Portable Mode? (data/ beside .exe)"}
    PORT -->|"Yes"| SIB["./data/valuation.db + sec_cache/ + settings.json"]
    PORT -->|"No"| LOCAL["%LOCALAPPDATA%/FocusedFinancial/"]
```

### Running the Standalone Executable (End Users)

1. Download `FocusedFinancial.exe` (and optional `SHA256SUMS.txt`) from the repository's **GitHub Releases** page, or build it locally via `.venv\Scripts\python.exe packaging\build_exe.py`.
2. **Standard Mode (Default):** Double-click `FocusedFinancial.exe` from any folder. All writable data (`valuation.db`, `sec_cache/`, `settings.json`, `logs/focused_financial.log`) is stored cleanly under `%LOCALAPPDATA%\FocusedFinancial\`.
3. **Portable Mode (USB / Self-Contained Folder):** Create an empty `data/` folder right beside `FocusedFinancial.exe` before launching. Focused Financial automatically detects `./data/` and stores all runtime files inside it without touching `%LOCALAPPDATA%`.
4. **First-Time SEC EDGAR Setup:** Open **Tab 4: Rules & Settings**, enter your SEC fair-access identity (`Name email@domain.com`), and click **Save Settings**.

### Key PyInstaller Design Guarantees

* **Zero Python Prerequisite:** Bundles the Python runtime, Tcl/Tk (`tkinter`/`ttk`), SQLite, Matplotlib `TkAgg` backend, icon assets, and `certifi` TLS certificates inside `FocusedFinancial.exe` — verified under a stripped, Python-free `PATH`.
* **Safe Read-Only vs. Writable Paths:** Read-only UI assets load from `sys._MEIPASS`; mutable data (`valuation.db`, `sec_cache/`, `settings.json`, `logs/`) never touches temporary extraction folders—defaulting to `%LOCALAPPDATA%\FocusedFinancial\` (or a portable sibling `data/` directory if present, or `FOCUSED_FINANCIAL_DATA_DIR`).
* **Automated Executable Verification:** Running `dist\FocusedFinancial.exe --headless-smoke` verifies SQLite WAL tables, writable directories, bundled icon assets, and headless Tkinter + Matplotlib bootstrap/teardown, exiting `0`.

---

## Pythonic Clean Code & Engineering Standards

Instead of C/C++ safety dialects, Focused Financial enforces **idiomatic, high-discipline Python clean code** (PEP 8, PEP 20, PEP 257, PEP 484) verified mechanically on every pull request:

| Standard | Concrete Rule | Enforcement Mechanism |
|---|---|---|
| **Small Functions** | Hard maximum **35 lines of code** per function/method (target 10–25 lines); cyclomatic complexity <= 8; <= 5 parameters; <= 3 nesting levels. | `ruff` (`C901`, `PLR0913`, `PLR0912`) + AST guardrail test |
| **Small, Cohesive Classes** | Focused single-responsibility classes; `@dataclass(frozen=True)` for immutable domain models; `Enum` for states; `typing.Protocol` seams; modules <= 250 lines target (350 cap). | Code review + AST guardrail test |
| **Strict Static Typing** | `from __future__ import annotations` and full type annotations on every parameter, attribute, and return value. | `mypy src` |
| **Strict Boundary Isolation** | Zero `tkinter` / GUI imports inside `src/focused_financial/engine/`; zero investing rules or SQL queries inside `ui/`. | `tests/test_architecture_guardrails.py` |
| **Clean Formatting & Idioms** | Consistent formatting, sorted imports, bugbear checks, context managers for all I/O, no bare `except:`, no mutable default args. | `ruff check` & `ruff format --check` |
| **Clear Documentation** | Concise Google-style docstrings on every module/class/function, rationale comments on every financial threshold constant, and "why" comments on edge cases. | `ruff` (`D`) + PR verification |
| **Offline Deterministic Tests** | Every engine rule pinned to offline SEC fixtures and known worked answers; zero live network calls in unit tests. | `pytest -v` |

---

## Autonomous GitHub Development Workflow

All feature work is decomposed into small, atomic GitHub Issues governed by [`AGENTS.md`](AGENTS.md), [`PROGRESS.md`](PROGRESS.md), and [`.github/ISSUE_TEMPLATE/agent-task.md`](.github/ISSUE_TEMPLATE/agent-task.md).

```mermaid
stateDiagram-v2
    state "status:todo" as todo
    state "status:in-progress" as in_progress
    state "status:in-review" as in_review
    state "status:blocked" as blocked
    state "CLOSED (Merged)" as closed

    [*] --> todo : Planner creates atomic issue via gh issue create
    todo --> in_progress : Worker locks lowest ready issue (all depends_on CLOSED)
    in_progress --> in_review : Ruff, Mypy, Pytest and AST guardrails pass and PR opened
    in_progress --> blocked : External blocker or human decision needed
    blocked --> todo : Human resolves blocker and requeues
    in_review --> closed : Human reviews and merges PR (Closes #N)
    closed --> [*] : Unblocks downstream depends_on issues
```

---

## Implementation Roadmap (v0.1.0 Complete)

All six milestones have been delivered and verified via atomic GitHub Issues:

1. **Milestone 1 — Foundation & Clean-Code Guardrails (`epic:bootstrap-foundation`) — Complete**
   * `pyproject.toml` (Ruff, Mypy, Pytest config), package layout (`src/focused_financial/`), frozen-aware runtime path resolver, `models.py` / `config.py`, SQLite WAL `Store`, and `tests/test_architecture_guardrails.py`.
2. **Milestone 2 — SEC EDGAR Client, Parsers & Mandatory Gates (`epic:sec-gates`) — Complete**
   * Rate-limited `SecClient` + 1.5 GB gzip disk cache, submissions/filing index, XBRL `CompanyFacts`, SEC `FilingSummary.xml` R-page statement parser, Debt & TTM FCF calculator, split/share-count reconciler, company classifier, Governance dual-class/controlled scanner, and `gates.py` + `decision.py`.
3. **Milestone 3 — Valuation, Scoring, Judgment & Export (`epic:valuation-and-judgment`) — Complete**
   * 10-year FCFE DCF & DDM models, Town Sticker Price / Payback Time / Reverse DCF, Big Five & Section 14 red flags, 100-point investability ranking, plain-English decision explainer, append-only qualitative judgment tracker, 8-K/Form 4/proxy management loader, and Markdown worksheet exporter.
4. **Milestone 4 — Batch Screeners: S&P 500 & Dividend ETFs (`epic:batch-and-dividends`) — Complete**
   * Optional `yfinance` market provider, S&P 500 constituent loader, Form N-PORT ETF holdings parser & price-confirmed ticker matcher (SCHD, VIG, VYM), smart annual dividend/yield engine, and resumable chunked `BatchRunner`.
5. **Milestone 5 — Native Tkinter Desktop Workstation (`epic:tkinter-desktop-ui`) — Complete**
   * Dark `ttk` theme, thread-safe `WorkerController` (`queue.Queue` + `root.after`), `MainWindow`, Single-Company Analyzer (all 7 sub-tabs + manual override modals), 6-panel embedded Matplotlib chart suite, S&P 500 Ranking Treeview, Dividend ETFs view, and Rules & Settings screen.
6. **Milestone 6 — PyInstaller Standalone `.exe` & Release Polish (`epic:pyinstaller-release`) — Complete**
   * `packaging/focused_financial.spec`, app icon & Windows PE version metadata, rotating file logging & windowed-safe streams, `--headless-smoke` & `tests/test_exe_release.py` frozen binary verification (portable, `%LOCALAPPDATA%`, and zero-Python `PATH`), and Windows CI/Release GitHub Actions workflow.

---

## Developer Setup, Configuration & Limits

### SEC EDGAR Identity (Required by SEC Fair Access)

SEC EDGAR requires a contact identity (`Name email@domain.com`) in every HTTP `User-Agent` header. Focused Financial resolves it in order:
1. `EDGAR_IDENTITY` environment variable (e.g., `Jane Doe jane@example.com`).
2. `"edgar_identity"` in the app's `settings.json` (editable directly in the **Rules & Settings** tab).

### Development, Packaging & Release Commands (Windows PowerShell)

```powershell
# 1. Create and populate the development virtual environment
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 2. Run quality gates (lint, format, types, unit tests + AST guardrails)
.venv\Scripts\python.exe -m ruff check src tests packaging/entrypoint.py packaging/build_exe.py
.venv\Scripts\python.exe -m ruff format --check src tests packaging/entrypoint.py packaging/build_exe.py
.venv\Scripts\python.exe -m mypy src
.venv\Scripts\python.exe -m pytest -v

# 3. Launch desktop application from source
.venv\Scripts\python.exe -m focused_financial

# 4. Build, checksum, and smoke-test the standalone Windows executable
.venv\Scripts\python.exe packaging\build_exe.py
# Or invoke PyInstaller directly:
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean packaging/focused_financial.spec
dist\FocusedFinancial.exe --headless-smoke

# 5. Run full frozen-binary integration suite (portable, LocalAppData, zero-Python PATH)
$env:FOCUSED_FINANCIAL_TEST_EXE = (Resolve-Path dist\FocusedFinancial.exe).Path
.venv\Scripts\python.exe -m pytest tests\test_exe_release.py -v
```

### Known Scope & Analytical Limits

* **US-GAAP 10-K / 10-Q Filers Only:** Foreign private issuers filing Form 20-F / 40-F under IFRS are outside automated extraction scope.
* **Non-Automated Balance-Sheet Checks:** Debt maturity schedules, covenants, off-balance-sheet guarantees, one-off exceptional cash inflows, and post-balance-sheet financing remain human checklist items displayed explicitly inside each gate panel.
* **Pattern-Based Governance Verification:** Filing text scanning catches declared controlled companies, dual-class voting structures, and non-voting public classes; ambiguous multi-class structures stay `UNVERIFIED` until you record a dated determination.
* **Dated Mechanical Starting Assumptions:** Default DCF/DDM assumptions are transparent starting points, never forecasts. Always review cyclicality flags (`> 25%` off 3-year average FCF) and record your own normalized inputs and qualitative review before acting.
