"""Deterministic checks the orchestrator runs on every build round.

These are facts Python can establish without an LLM: which files changed,
whether existing tests disappeared or changed, whether anything outside the
allowed folders was touched. The LLM Reviewer gets the results, but does not
decide them.
"""

from __future__ import annotations

import ast
import difflib
import os
import re
from pathlib import Path

from .project import IN_SCOPE, SKIP_DIRS, SNAPSHOT_SUFFIXES
from .security import find_secrets, new_dependencies


def snapshot(repo: Path) -> dict[str, str]:
    """Text of the repo's source files, keyed by relative path.

    Covers the whole repo minus SKIP_DIRS, so changes outside the allowed
    folders show up too.
    """
    files = {}
    for folder, dirs, names in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]  # never enter node_modules
        for name in names:
            path = Path(folder, name)
            if path.suffix in SNAPSHOT_SUFFIXES and path.is_file():
                files[path.relative_to(repo).as_posix()] = path.read_text(errors="replace")
    return dict(sorted(files.items()))


def _lines(text: str) -> list[str]:
    """Lines for the diff, each with a line break, so two lines never run together."""
    lines = re.findall(r"[^\n]*\n|[^\n]+", text)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return lines


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> str:
    """Unified diff between two snapshots ('' if nothing changed)."""
    chunks = []
    for name in sorted(before.keys() | after.keys()):
        old, new = before.get(name, ""), after.get(name, "")
        if old != new:
            chunks.extend(
                difflib.unified_diff(
                    _lines(old),
                    _lines(new),
                    fromfile=f"a/{name}" if name in before else "/dev/null",
                    tofile=f"b/{name}" if name in after else "/dev/null",
                )
            )
    return "".join(chunks)


def test_functions(files: dict[str, str]) -> dict[str, str]:
    """Source of every test function in Python test files, keyed by 'file::name'.

    NL-3 replaces this with Vitest tests.

    A file that does not parse yields no tests, so its tests count as removed
    and the guardrail fails loudly instead of crashing.
    """
    tests = {}
    for name, text in files.items():
        if not (Path(name).name.startswith("test_") and name.endswith(".py")):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                tests[f"{name}::{node.name}"] = ast.get_source_segment(text, node) or ""
    return tests


def check(before: dict[str, str], after: dict[str, str]) -> dict:
    """Compare two whole-repo snapshots. Returns the guardrail results."""
    old_tests, new_tests = test_functions(before), test_functions(after)
    changed_files = [n for n in sorted(before.keys() | after.keys()) if before.get(n) != after.get(n)]
    return {
        "changed_files": changed_files,
        "secrets": find_secrets(diff_snapshots(before, after)),
        "new_dependencies": new_dependencies(before, after),
        "removed_tests": sorted(old_tests.keys() - new_tests.keys()),
        "changed_tests": sorted(t for t in old_tests.keys() & new_tests.keys() if old_tests[t] != new_tests[t]),
        "added_tests": sorted(new_tests.keys() - old_tests.keys()),
        "out_of_scope": [n for n in changed_files if not n.startswith(IN_SCOPE)],
    }


def violations(result: dict) -> list[str]:
    """Hard failures that send the change back without asking the Reviewer."""
    problems = []
    if result["removed_tests"]:
        problems.append("Existing tests were deleted or renamed: " + ", ".join(result["removed_tests"]))
    if result["out_of_scope"]:
        problems.append("Files outside the allowed paths were changed: " + ", ".join(result["out_of_scope"]))
    if result["secrets"]:
        problems.append("Likely secrets were added, remove them: " + ", ".join(result["secrets"]))
    return problems


def unplanned_test_edits(result: dict, plan: dict | None) -> list[str]:
    """Changed existing tests that the approved plan did not list."""
    from .metrics import test_name

    allowed = {test_name(t["test"]) for t in (plan or {}).get("existing_tests_to_change", [])}
    return [t for t in result["changed_tests"] if t.rsplit("::", 1)[-1] not in allowed]


def format_result(result: dict, plan: dict | None = None) -> str:
    def items(key: str) -> str:
        return ", ".join(result[key]) or "none"

    unplanned = ""
    if plan is not None:
        unplanned = "\n- Changed existing tests NOT listed in the approved plan: " + (
            ", ".join(unplanned_test_edits(result, plan)) or "none"
        )
    return (
        f"- Deleted or renamed existing tests: {items('removed_tests')}\n"
        f"- Changed existing tests: {items('changed_tests')}\n"
        f"- New tests: {items('added_tests')}\n"
        f"- Files changed outside the allowed paths: {items('out_of_scope')}\n"
        f"- Likely secrets added: {items('secrets')}\n"
        f"- New dependencies: {items('new_dependencies')}"
        + unplanned
    )
