"""Bootstrap verification tests for package layout and repository state files."""

from __future__ import annotations

import re
from pathlib import Path

import focused_financial

REPO_ROOT = Path(__file__).resolve().parents[1]

# Semantic version pattern (MAJOR.MINOR.PATCH) enforced on package metadata.
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")

REQUIRED_STATE_FILES = (
    "AGENTS.md",
    "PROGRESS.md",
    "README.md",
    ".github/ISSUE_TEMPLATE/agent-task.md",
)

RETIRED_PROTOTYPE_PATHS = (
    "main.py",
    "get_data.py",
    "process_data.py",
    "graph.py",
    "edgarScraper",
    "graphDisplay",
    "notes.txt",
    "requirements.txt",
)


def test_package_version_is_valid_semver() -> None:
    """Verify focused_financial exports a non-empty semantic version string."""
    assert isinstance(focused_financial.__version__, str)
    assert SEMVER_RE.match(focused_financial.__version__) is not None


def test_required_workflow_state_files_exist() -> None:
    """Verify autonomous workflow protocol and specification files are present."""
    for rel_path in REQUIRED_STATE_FILES:
        target = REPO_ROOT / rel_path
        assert target.is_file(), f"Missing required workflow file: {rel_path}"


def test_legacy_prototype_files_are_retired() -> None:
    """Verify legacy Dash/Excel prototype files have been removed from repo root."""
    for rel_path in RETIRED_PROTOTYPE_PATHS:
        target = REPO_ROOT / rel_path
        assert not target.exists(), f"Legacy prototype path still exists: {rel_path}"
