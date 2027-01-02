"""Validation tests for the Windows CI/Release workflow and v0.1.0 release documentation."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci-release.yml"
README_PATH = REPO_ROOT / "README.md"


def test_ci_release_workflow_covers_quality_gates_exe_smoke_and_tag_release() -> None:
    """Windows CI/Release workflow runs all mandatory checks, frozen .exe tests, and tag publish."""
    assert WORKFLOW_PATH.is_file(), f"Missing CI/Release workflow: {WORKFLOW_PATH}"
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "\t" not in text, "YAML workflow must use spaces, never hard tabs."

    required_tokens = (
        "windows-latest",
        "pull_request:",
        'tags: ["v*"]',
        "ruff check",
        "ruff format --check",
        "mypy src",
        "pytest -v",
        "PyInstaller --noconfirm --clean packaging/focused_financial.spec",
        "--headless-smoke",
        "FOCUSED_FINANCIAL_TEST_EXE",
        "tests/test_exe_release.py",
        "SHA256SUMS.txt",
        "upload-artifact@v4",
        "contents: write",
        "gh release create",
    )
    for token in required_tokens:
        assert token in text, f"Missing required CI/Release workflow token: {token}"


def test_readme_documents_v010_exe_usage_build_and_retires_stale_notes() -> None:
    """README.md reflects v0.1.0 release instructions and omits stale pre-Milestone-1 notes."""
    text = README_PATH.read_text(encoding="utf-8")
    required_docs = (
        "FocusedFinancial.exe",
        "packaging/focused_financial.spec",
        "packaging/build_exe.py",
        "--headless-smoke",
        "FOCUSED_FINANCIAL_TEST_EXE",
        r"%LOCALAPPDATA%\FocusedFinancial",
        "data/",
    )
    for token in required_docs:
        assert token in text, f"README.md missing expected release instruction: {token}"

    for stale in ("Legacy Prototype Notice", "Planned Development Commands"):
        assert stale not in text, f"README.md still contains stale pre-release text: {stale}"
