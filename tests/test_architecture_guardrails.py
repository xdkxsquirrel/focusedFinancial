"""Automated AST architecture and Pythonic clean-code guardrails for src/."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = REPO_ROOT / "src" / "focused_financial"
ENGINE_ROOT = PACKAGE_ROOT / "engine"
UI_ROOT = PACKAGE_ROOT / "ui"

# AGENTS.md Section 5 hard cap on non-blank, non-comment, non-docstring body lines per function.
MAX_FUNCTION_LINES = 35
# AGENTS.md Section 5 hard ceiling on total lines per source module.
MAX_MODULE_LINES = 350

# Engine modules must remain pure headless Python with zero Tkinter or UI coupling.
FORBIDDEN_ENGINE_PREFIXES = (
    "tkinter",
    "_tkinter",
    "ttk",
    "matplotlib.backends.backend_tkagg",
    "focused_financial.ui",
)
# UI modules must delegate all SQLite persistence to focused_financial.engine.
FORBIDDEN_UI_PREFIXES = ("sqlite3",)

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


def iter_python_files(root: Path) -> list[Path]:
    """Return sorted Python source files under root."""
    if not root.exists():
        return []
    return sorted(root.rglob("*.py"))


def _matches_prefix(module_name: str, prefixes: tuple[str, ...]) -> bool:
    """Return True when module_name equals or descends from any forbidden prefix."""
    return any(module_name == prefix or module_name.startswith(f"{prefix}.") for prefix in prefixes)


def _imported_targets(node: ast.Import | ast.ImportFrom) -> list[tuple[str, bool]]:
    """Extract (target_name, is_relative) pairs from an AST import node."""
    if isinstance(node, ast.Import):
        return [(alias.name, False) for alias in node.names]
    is_relative = node.level > 0
    if node.module:
        targets = [(node.module, is_relative)]
        targets.extend((f"{node.module}.{alias.name}", is_relative) for alias in node.names)
        return targets
    return [(alias.name, is_relative) for alias in node.names]


def find_forbidden_imports(
    source: str,
    rel_path: str,
    forbidden_prefixes: tuple[str, ...],
    *,
    forbid_relative_ui: bool = False,
) -> list[str]:
    """Find forbidden imports inside a Python source string."""
    tree = ast.parse(source)
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for target, is_relative in _imported_targets(node):
            is_bad_abs = not is_relative and _matches_prefix(target, forbidden_prefixes)
            is_bad_rel = is_relative and forbid_relative_ui and _matches_prefix(target, ("ui",))
            if is_bad_abs or is_bad_rel:
                violations.append(f"{rel_path}:{node.lineno}: forbidden import '{target}'")
                break
    return violations


def _iter_functions(
    node: ast.AST,
    prefix: str = "",
) -> Iterator[tuple[str, FunctionNode]]:
    """Yield (qualified_name, function_node) for every function or method in node."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            class_prefix = f"{prefix}{child.name}."
            yield from _iter_functions(child, class_prefix)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualname = f"{prefix}{child.name}"
            yield qualname, child
            yield from _iter_functions(child, f"{qualname}.")


def _docstring_line_span(node: FunctionNode) -> set[int]:
    """Return 1-based line numbers occupied by a function's leading docstring."""
    if not node.body:
        return set()
    first = node.body[0]
    is_doc = (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    )
    if not is_doc or first.end_lineno is None:
        return set()
    return set(range(first.lineno, first.end_lineno + 1))


def count_function_code_lines(node: FunctionNode, source_lines: list[str]) -> int:
    """Count non-blank, non-comment, non-docstring body lines in a function."""
    if not node.body or node.end_lineno is None:
        return 0
    excluded = _docstring_line_span(node)
    start_line = node.body[0].lineno
    code_lines = 0
    for lineno in range(start_line, node.end_lineno + 1):
        if lineno in excluded:
            continue
        stripped = source_lines[lineno - 1].strip()
        if stripped and not stripped.startswith("#"):
            code_lines += 1
    return code_lines


def find_oversized_functions(
    source: str,
    rel_path: str,
    max_lines: int = MAX_FUNCTION_LINES,
) -> list[str]:
    """Return diagnostics for any function exceeding max_lines of executable code."""
    tree = ast.parse(source)
    source_lines = source.splitlines()
    violations: list[str] = []
    for qualname, fn_node in _iter_functions(tree):
        measured = count_function_code_lines(fn_node, source_lines)
        if measured > max_lines:
            violations.append(
                f"{rel_path}:{fn_node.lineno}: {qualname} has {measured} lines (max {max_lines})"
            )
    return violations


def check_module_size(
    source: str,
    rel_path: str,
    max_lines: int = MAX_MODULE_LINES,
) -> list[str]:
    """Return a diagnostic when a module exceeds the hard line-count budget."""
    total_lines = len(source.splitlines())
    if total_lines > max_lines:
        return [f"{rel_path}: module has {total_lines} lines (max {max_lines})"]
    return []


def has_future_annotations(source: str) -> bool:
    """Return True if source is empty or imports annotations from __future__."""
    if not source.strip():
        return True
    tree = ast.parse(source)
    for node in tree.body:
        if (
            isinstance(node, ast.ImportFrom)
            and node.level == 0
            and node.module == "__future__"
            and any(alias.name == "annotations" for alias in node.names)
        ):
            return True
    return False


# ---------------------------------------------------------------------------
# Live repository guardrails
# ---------------------------------------------------------------------------


def test_engine_has_no_gui_imports() -> None:
    """Verify src/focused_financial/engine/ contains zero Tkinter or UI imports."""
    files = iter_python_files(ENGINE_ROOT)
    assert files, f"Expected Python files under {ENGINE_ROOT}"
    violations: list[str] = []
    for path in files:
        rel = path.relative_to(REPO_ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        violations.extend(
            find_forbidden_imports(source, rel, FORBIDDEN_ENGINE_PREFIXES, forbid_relative_ui=True)
        )
    assert not violations, "Engine GUI isolation failed:\n" + "\n".join(violations)


def test_ui_has_no_direct_sqlite_imports() -> None:
    """Verify src/focused_financial/ui/ never imports sqlite3 directly."""
    files = iter_python_files(UI_ROOT)
    assert files, f"Expected Python files under {UI_ROOT}"
    violations: list[str] = []
    for path in files:
        rel = path.relative_to(REPO_ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        violations.extend(find_forbidden_imports(source, rel, FORBIDDEN_UI_PREFIXES))
    assert not violations, "UI persistence isolation failed:\n" + "\n".join(violations)


def test_src_functions_obey_line_cap() -> None:
    """Verify every function and method under src/focused_financial/ is <= 35 lines."""
    files = iter_python_files(PACKAGE_ROOT)
    assert files, f"Expected Python files under {PACKAGE_ROOT}"
    violations: list[str] = []
    for path in files:
        rel = path.relative_to(REPO_ROOT).as_posix()
        violations.extend(find_oversized_functions(path.read_text(encoding="utf-8"), rel))
    assert not violations, "Function size cap exceeded:\n" + "\n".join(violations)


def test_src_modules_obey_size_budget() -> None:
    """Verify every module under src/focused_financial/ is <= 350 lines."""
    files = iter_python_files(PACKAGE_ROOT)
    assert files, f"Expected Python files under {PACKAGE_ROOT}"
    violations: list[str] = []
    for path in files:
        rel = path.relative_to(REPO_ROOT).as_posix()
        violations.extend(check_module_size(path.read_text(encoding="utf-8"), rel))
    assert not violations, "Module size budget exceeded:\n" + "\n".join(violations)


def test_src_modules_enable_future_annotations() -> None:
    """Verify every non-empty module under src/focused_financial/ imports annotations."""
    files = iter_python_files(PACKAGE_ROOT)
    assert files, f"Expected Python files under {PACKAGE_ROOT}"
    violations: list[str] = []
    for path in files:
        rel = path.relative_to(REPO_ROOT).as_posix()
        if not has_future_annotations(path.read_text(encoding="utf-8")):
            violations.append(f"{rel}: missing 'from __future__ import annotations'")
    assert not violations, "Future annotations check failed:\n" + "\n".join(violations)


# ---------------------------------------------------------------------------
# Synthetic self-tests proving each guardrail catches regressions
# ---------------------------------------------------------------------------


def test_guardrail_catches_forbidden_engine_imports() -> None:
    """Verify synthetic engine GUI imports (absolute and relative) are flagged."""
    snippet = (
        "import tkinter as tk\n"
        "from matplotlib.backends import backend_tkagg\n"
        "from ..ui import theme\n"
    )
    violations = find_forbidden_imports(
        snippet,
        "engine/bad.py",
        FORBIDDEN_ENGINE_PREFIXES,
        forbid_relative_ui=True,
    )
    assert len(violations) == 3
    assert "tkinter" in violations[0]
    assert "backend_tkagg" in violations[1]
    assert "ui" in violations[2]


def test_guardrail_catches_forbidden_ui_sqlite_import() -> None:
    """Verify synthetic sqlite3 imports inside UI modules are flagged."""
    snippet = "from sqlite3 import connect\n"
    violations = find_forbidden_imports(snippet, "ui/bad.py", FORBIDDEN_UI_PREFIXES)
    assert len(violations) == 1
    assert "sqlite3" in violations[0]


def test_guardrail_function_line_cap_excludes_docstrings_and_blanks() -> None:
    """Verify a 35-line body with docstring/comments passes while 36 lines fails."""
    docstring = '    """Line 1.\n\n    Line 2.\n    Line 3.\n    """\n'
    body_35 = "\n".join(f"    x = {i}" for i in range(MAX_FUNCTION_LINES))
    valid_source = f"def ok() -> int:\n{docstring}\n    # Comment\n{body_35}\n"
    assert find_oversized_functions(valid_source, "sample.py") == []

    oversized_source = valid_source + "    return x\n"
    violations = find_oversized_functions(oversized_source, "sample.py")
    assert len(violations) == 1
    assert "ok has 36 lines" in violations[0]


def test_guardrail_catches_oversized_module_and_missing_future_import() -> None:
    """Verify synthetic 351-line modules and missing future imports are caught."""
    ok_module = "\n".join(["x = 1"] * MAX_MODULE_LINES) + "\n"
    too_long = "\n".join(["x = 1"] * (MAX_MODULE_LINES + 1)) + "\n"
    assert check_module_size(ok_module, "ok.py") == []
    assert len(check_module_size(too_long, "big.py")) == 1
    assert has_future_annotations("from __future__ import annotations\nx = 1\n") is True
    assert has_future_annotations("x = 1\n") is False
