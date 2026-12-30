# AGENTS.md — Autonomous Task & Repository Protocol

This file governs all AI coding agents (Antigravity, Claude Code, and local sub-agents) operating in this repository. Follow every rule strictly.

---

## 1. Repository Layout & State Files

* `AGENTS.md` — System rules, lint/test/build commands, clean-code standards, and agent workflow protocol (`CLAUDE.md` imports this file for Claude Code).
* `README.md` — Product specification, investing rulebook, desktop architecture blueprint, and PyInstaller distribution overview.
* **GitHub Issues (`xdkxsquirrel/focusedFinancial`)** — Source of truth for all work items, managed via GitHub CLI (`gh issue`) and labeled `agent-task`.
* `.github/ISSUE_TEMPLATE/agent-task.md` — Canonical machine-parseable schema for new work items.
* `PROGRESS.md` — Append-only architectural and interface log read by downstream tasks.

### GitHub Issue Label Taxonomy
* **Type:** `agent-task` (required on all agent-executable issues).
* **Workflow Status (mutually exclusive while open):**
  * `status:todo` — Queued work item not yet started.
  * `status:in-progress` — Locked and actively being implemented by an agent.
  * `status:in-review` — Implementation complete; Pull Request open awaiting human review/merge.
  * `status:blocked` — Blocked on an external dependency or human decision.
  * *(When a Pull Request merges and closes the issue, GitHub's `CLOSED` state is the authoritative `done` signal for downstream `depends_on` checks.)*
* **Priority:** `priority:high` | `priority:medium` | `priority:low`
* **Agent Lock:** `agent:antigravity` | `agent:claude-code`
* **Epic (optional):** `epic:<slug>` (e.g., `epic:bootstrap-foundation`, `epic:sec-valuation-engine`, `epic:tkinter-desktop-ui`, `epic:pyinstaller-release`)

---

## 2. Environment, Lint, Test, and Packaging Commands

* **Create Virtual Environment:** `python -m venv .venv`
* **Install Editable Package & Dev Tools:** `.venv\Scripts\python.exe -m pip install -e ".[dev]"`
* **Lint & Complexity Check:** `.venv\Scripts\python.exe -m ruff check src tests`
* **Format Check:** `.venv\Scripts\python.exe -m ruff format --check src tests`
* **Static Type Check:** `.venv\Scripts\python.exe -m mypy src`
* **Unit Test (Single):** `.venv\Scripts\python.exe -m pytest tests/<test_file>.py -v`
* **Full Test Suite (incl. Clean-Code & Boundary Guardrails):** `.venv\Scripts\python.exe -m pytest -v`
* **Run Desktop App (From Source):** `.venv\Scripts\python.exe -m focused_financial`
* **Build Standalone Windows `.exe` (PyInstaller):** `.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean packaging/focused_financial.spec`
* **Smoke Test Standalone `.exe`:** `dist\FocusedFinancial.exe --headless-smoke`
* **GitHub CLI Auth:** Authenticate `gh` via a repo-scoped fine-grained PAT in `GH_TOKEN` (minimum permissions: `Metadata: Read-only`, `Issues: Read and write`, `Pull requests: Read and write`; add `Contents: Read and write` if pushing via the token).
* **Windows PowerShell 5.1 Note:** Do not chain commands with `&&` in Windows PowerShell 5.1; execute each command sequentially and verify `$LASTEXITCODE -eq 0`.

---

## 3. Planner Mode: Creating Tasks

When asked to plan an epic, feature, or roadmap, **do not write implementation code**. Instead, decompose the work into atomic GitHub Issues via `gh issue create`:

1. **Canonical Schema & Labels:** Format every issue body using `.github/ISSUE_TEMPLATE/agent-task.md` (`## Task Metadata` YAML block, `## Dependencies`, `## User Story`, `## Technical Specification`, `## Acceptance Criteria`). Apply `agent-task`, `status:todo`, `priority:<high|medium|low>`, and an optional `epic:<slug>` label.
2. **Atomicity Rule:** Every issue must be small enough to complete in a single context window (1–3 files modified, ~150–300 lines changed max). If a story is larger, split it.
3. **Explicit Dependencies (Topological Creation Order):** Create prerequisite issues first so their exact GitHub Issue numbers exist before creating dependent issues. Record dependencies as integer issue numbers inside `## Task Metadata` (`depends_on: [1, 2]`) and as clickable references under `## Dependencies` (`- #1`, `- #2`). Never create circular dependencies.
4. **Testable Acceptance Criteria:** Every issue MUST include a concrete `verify_cmd` in `## Task Metadata` that exits `0` only when the feature works (and MUST include `ruff check`, `mypy`, and `pytest`—including architectural guardrail checks—on every Python code task). Never create issues whose verification is "manual inspection."
5. **Review Gate:** Report the created issue numbers, titles, links, and dependency order to the user and stop for human review before beginning implementation.

---

## 4. Worker Mode: Executing a Single Task

When invoked to work on the backlog (or a specific issue `#N`), process **strictly ONE issue per session** so context stays clean:

### Step 1: Select & Lock
1. Read `PROGRESS.md` to understand recent architectural changes and available Python packages, classes, and test fixtures.
2. Sync local `main`:
   ```powershell
   git checkout main
   git pull --ff-only
   ```
3. Query open `agent-task` issues labeled `status:todo`:
   ```powershell
   gh issue list --state open --label "agent-task" --label "status:todo" --json number,title,body,labels --limit 100
   ```
4. Select the **lowest-numbered** issue (or the specific issue `#N` requested by the user) where **every** issue ID in `depends_on` has state `CLOSED` (verify each dependency with `gh issue view <dep> --json state --jq .state`).
   * If no issue qualifies, report `NO_READY_TASKS` and exit immediately.
5. Immediately lock the selected issue `#N` on GitHub before writing code:
   ```powershell
   gh issue edit <N> --remove-label "status:todo" --add-label "status:in-progress" --add-label "agent:<antigravity|claude-code>"
   ```
6. Create and switch to an isolated branch from `main`:
   ```powershell
   git checkout -b feat/issue-<N>-<slug>
   ```

### Step 2: Implement & Verify
1. Implement strictly within the issue's Technical Specification and Section 5 Architecture & Pythonic Clean Code Standards.
2. Run every command in the issue's `verify_cmd` and confirm exit code `0` with zero warnings, linter violations, type errors, or guardrail failures.
3. Verify `ruff check src tests`, `ruff format --check src tests`, `mypy src`, and `pytest -v` all pass cleanly.

### Step 3: Document, Push & Open Pull Request
1. Append a concise summary entry for Issue `#N` to `PROGRESS.md` (date, changes, public classes/functions/modules added).
2. Commit all changes on `feat/issue-<N>-<slug>` with a conventional commit message referencing `#N` (e.g., `feat(engine): add financial strength gate (#4)`).
3. Push the feature branch and open a Pull Request targeting `main` with `Closes #<N>` in the PR body (so GitHub automatically closes Issue `#N` when the PR merges):
   ```powershell
   git push -u origin feat/issue-<N>-<slug>
   gh pr create --base main --head feat/issue-<N>-<slug> --title "<type>(<scope>): <summary> (#<N>)" --body "Closes #<N> ..."
   ```
4. Post an **Execution Log** comment on Issue `#N` via `gh issue comment <N>` recording the timestamp, agent name, branch, commit SHA, PR URL, and verification results.
5. Update the issue status label from `status:in-progress` to `status:in-review`:
   ```powershell
   gh issue edit <N> --remove-label "status:in-progress" --add-label "status:in-review"
   ```
6. Stop and report the PR URL to the user for review/merge. Never push directly to `main` or self-merge a PR without explicit user instruction.

### Handling Blockers
* If an unresolvable blocker occurs, post the blocker details in a comment on Issue `#N`, swap `status:in-progress` to `status:blocked` (`gh issue edit <N> --remove-label "status:in-progress" --add-label "status:blocked"`), and report the block to the user.

---

## 5. Architecture, Pythonic Clean Code & Packaging Standards

### Boundary Isolation (Domain Engine vs. Tkinter Desktop UI)
* **`src/focused_financial/engine/` (Pure Python Domain Core):** SEC EDGAR client, filing/XBRL/R-page parsers, company classification, mandatory eligibility gates, DCF/DDM valuation, investability scoring, dividend ETF screening, qualitative judgment tracking, Markdown worksheet export, and SQLite persistence.
  * **FORBIDDEN:** Never import `tkinter`, `ttk`, `matplotlib.backends.backend_tkagg`, or any GUI/windowing library inside `src/focused_financial/engine/`.
  * **Data Flow:** UI views dispatch commands to background workers that call pure `engine` services and return immutable `@dataclass(frozen=True)` result objects. Every engine workflow MUST run headlessly and deterministically in `pytest` with injected fixtures (no live network calls in unit tests).
* **`src/focused_financial/ui/` (Thin Tkinter / `ttk` Presentation Layer):** Main application shell, navigation tabs, dialogs, sortable `ttk.Treeview` tables, embedded Matplotlib chart frames, and background task orchestration.
  * **FORBIDDEN:** Keep investing rules, financial math, SEC HTML/XBRL parsing, and raw SQL queries strictly OUT of `src/focused_financial/ui/`.
  * **Main-Thread Rule:** Tkinter widgets and `tk.Variable` instances MUST ONLY be created or mutated on the main UI thread. Long-running SEC/batch work runs in background threads and delivers progress/results through a thread-safe `queue.Queue` drained via `root.after(...)`.
* **`src/focused_financial/app.py` (Composition Root & Entrypoint):** Resolves frozen vs. source runtime paths, wires configuration/store/client instances, handles CLI flags (`--headless-smoke`), and launches the Tkinter application.

### Mandatory Pythonic Clean Code Standards
Follow PEP 8, PEP 20 (*The Zen of Python*), PEP 257, and PEP 484. Code MUST stay small, readable, modular, and directly to the point:

1. **Small, Single-Purpose Functions & Methods:**
   * Hard maximum of **35 lines of code** per function or method (excluding docstrings and blank lines); aim for **10–25 lines**.
   * Maximum cyclomatic complexity **≤ 8** (enforced via Ruff `C901`), maximum **5 parameters** per function/method (enforced via Ruff `PLR0913`; group related arguments into typed `@dataclass` objects), and maximum **3 nesting levels**.
   * Use guard clauses (early returns), small private helpers, and dictionary/enum dispatch tables to avoid deep `if/elif/else` pyramids.
2. **Cohesive, Right-Sized Classes & Data Models:**
   * Use `@dataclass(frozen=True)` for immutable domain records, gate results, valuation scenarios, and UI view-models; use `Enum` for finite domain states (`DecisionCode`, `GateStatus`, `CompanyKind`).
   * Keep classes focused on a single responsibility and modules concise (target **≤ 250 lines**, hard cap **≤ 350 lines** per module). Never create monolithic "God classes" or cram an entire screen into one Tkinter `Frame`—decompose screens into focused widget components and presenter/controller classes.
   * Prefer composition and `typing.Protocol` interfaces over deep inheritance hierarchies (except minimal, idiomatic `ttk.Frame` / `ttk.Toplevel` subclassing in `ui/`).
3. **Complete Static Typing (`mypy`):**
   * Include `from __future__ import annotations` at the top of every module.
   * Annotate all function parameters, return types, and class attributes. Avoid bare `Any` except at untyped JSON ingestion edges (validate and convert into typed dataclasses immediately).
4. **Explicit Error Handling & Resource Safety:**
   * Raise narrow, domain-specific exception types (`SecClientError`, `AnalysisError`, `ValuationError`, `ValidationError`). Never write bare `except:` or silently swallow errors.
   * Always use `with` context managers for file I/O, SQLite connections, HTTP sessions, and locks. Never use mutable default arguments (`def f(items=[])`).
5. **No Hidden Global State:**
   * Avoid mutable module-level singletons inside `engine/`. Inject dependencies (`AppConfig`, `Store`, `SecClient`, `today: date`) explicitly so every component is deterministic and easy to unit-test offline.
6. **Automated Quality & Architectural Guardrails:**
   * Every PR touching Python code MUST pass:
     * `ruff check src tests` (style, imports, bugbear, pyupgrade, simplify, complexity `C901`, argument/branch/statement limits `PLR`, docstrings `D`)
     * `ruff format --check src tests`
     * `mypy src`
     * `pytest -v`, including an automated AST guardrail test (`tests/test_architecture_guardrails.py`) that verifies zero GUI imports in `engine/`, enforces the **35-line** function/method cap across `src/`, and checks module size budgets.

### Documentation & Commenting Standards (Pythonic)
1. **Concise Google-Style Docstrings (PEP 257):** Every module, public class, and function/method MUST include a concise docstring explaining its intent, `Args:`, `Returns:`, and `Raises:` where relevant (do not duplicate type annotations already in the signature).
2. **Domain Constant Rationales:** Every financial rule threshold, policy default, scoring weight, rate-limit constant, or tolerance MUST include a short inline comment explaining **why** that exact number was chosen (e.g., `# Section 7.7 binding limit: total debt / TTM FCF <= 4.0x`).
3. **Why-Focused Inline Comments:** Place brief comments above non-trivial edge cases, accounting reconciliations, split adjustments, or concurrency boundaries explaining **why** the branch exists. Avoid narrating obvious Python syntax.

### Standalone Executable (PyInstaller) Standards
1. **Zero-Python Target Machine:** The release artifact is a standalone Windows `.exe` built via `packaging/focused_financial.spec` (`PyInstaller --onefile --windowed`) so end users never need Python installed.
2. **Frozen Path Separation:** Read-only bundled resources (icons, static metadata) resolve via `sys._MEIPASS` when `getattr(sys, "frozen", False)` is true; writable runtime data (`valuation.db`, `sec_cache/`, `settings.json`, logs) MUST ALWAYS live in a user-writable directory (`%LOCALAPPDATA%\FocusedFinancial\` or a portable `data/` folder beside the `.exe`, overridable via `FOCUSED_FINANCIAL_DATA_DIR`). Never write inside `sys._MEIPASS`.
3. **Lean Dependency Footprint:** Prefer Python's standard library (`tkinter`, `sqlite3`, `urllib`/`requests`, `threading`, `queue`, `dataclasses`, `pathlib`, `gzip`) plus lean, PyInstaller-friendly packages (`requests`, `yfinance`, `matplotlib`). Never pull in web server frameworks (Django, Flask, Dash).
4. **Automated Smoke Verification:** The application entrypoint MUST support `--headless-smoke` so both source runs and the compiled `dist\FocusedFinancial.exe` can be verified automatically in CI/local checks with exit code `0`.
