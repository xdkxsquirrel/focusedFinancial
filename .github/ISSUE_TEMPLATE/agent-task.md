---
name: Agent Task
about: Atomic, machine-parseable engineering task governed by AGENTS.md
title: ""
labels: ["agent-task", "status:todo"]
assignees: ""
---

## Task Metadata
```yaml
priority: high # high | medium | low
depends_on: [] # e.g., [1, 2] (exact GitHub Issue numbers)
verify_cmd: "<exact command(s) exiting 0 on pass; include ruff check, mypy, and pytest>"
context_files:
  - "AGENTS.md"
  - "PROGRESS.md"
  - "pyproject.toml"
```

## Dependencies
<!-- List exact issue links (e.g., - #1) or "None" -->
None

## User Story
As a <role>, I want <capability> so that <outcome>.

## Technical Specification
* Concrete implementation details, module paths, class/dataclass signatures, and public methods.
* Clean-code constraints (keep functions <= 35 lines, cohesive classes, strict type annotations, boundary isolation).
* Edge cases to handle.

## Acceptance Criteria
- [ ] Criterion 1 (mapped to automated pytest test)
- [ ] Criterion 2 (mapped to automated pytest test)
- [ ] Code passes `ruff check`, `ruff format --check`, `mypy`, `pytest`, and architectural guardrails with zero errors
