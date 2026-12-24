"""Deterministic checks the orchestrator runs on every build round.

These are facts Python can establish without an LLM: which files changed,
whether existing tests disappeared or changed, whether anything outside the
allowed folders was touched. The LLM Reviewer gets the results, but does not
decide them.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
from collections import Counter
from pathlib import Path

from .project import IN_SCOPE, SKIP_DIRS, SKIP_FILES, SNAPSHOT_SUFFIXES
from .security import find_secrets, new_dependencies
from .vitest import TEST_FILE, Unreadable, find_disabled, find_tests


class Unshown(str):
    """Stands for the content of a file that is reported by name only."""


def _content(path: Path) -> str | None:
    if path.is_symlink():
        return Unshown(f"link to {os.readlink(path)}")  # never follow it: it could lead to a secret
    if not path.is_file():
        return None
    if path.name.startswith(".env"):  # never open these, not even for a checksum
        info = path.stat()
        return Unshown(f"{info.st_size} bytes, {info.st_mtime_ns}")
    if path.suffix in SNAPSHOT_SUFFIXES:
        return path.read_text(errors="replace")
    return Unshown(hashlib.sha256(path.read_bytes()).hexdigest())


def snapshot(repo: Path) -> dict[str, str]:
    """Text of the repo's source files, keyed by relative path.

    Covers the whole repo minus SKIP_DIRS, so changes outside the allowed
    folders show up too. Other file types get a checksum instead of their text.
    Inside the Builder's folders nothing is skipped: code in a folder named
    `dist` there would otherwise go unnoticed.
    """
    files = {}
    for folder, dirs, names in os.walk(repo):
        inside = f"{Path(folder).relative_to(repo).as_posix()}/".startswith(IN_SCOPE)
        dirs[:] = [d for d in dirs if inside or d not in SKIP_DIRS]  # never enter node_modules
        links = [d for d in dirs if Path(folder, d).is_symlink()]  # os.walk does not enter these
        for name in names + links:
            path = Path(folder, name)
            content = None if name in SKIP_FILES else _content(path)
            if content is not None:
                files[path.relative_to(repo).as_posix()] = content
    return dict(sorted(files.items()))


def _lines(text: str) -> list[str]:
    """Lines for the diff, each with a line break, so two lines never run together."""
    lines = re.findall(r"[^\n]*\n|[^\n]+", text)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return lines


def _one_line(name: str) -> str:
    return " ".join(name.split("\n"))


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> str:
    """Unified diff between two snapshots ('' if nothing changed)."""
    chunks = []
    for name in sorted(before.keys() | after.keys()):
        old, new = before.get(name, ""), after.get(name, "")
        if old == new:
            continue
        if isinstance(old, Unshown) or isinstance(new, Unshown):
            change = "added" if name not in before else "deleted" if name not in after else "changed"
            chunks.append(f"File {change}, content not shown: {_one_line(name)}\n")
        else:
            chunks.extend(
                difflib.unified_diff(
                    _lines(old),
                    _lines(new),
                    fromfile=f"a/{name}" if name in before else "/dev/null",
                    tofile=f"b/{name}" if name in after else "/dev/null",
                )
            )
    return "".join(chunks)


def find_all_tests(files: dict[str, str]) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """Every Vitest test as {'file::title': source}, the other code of each test file, and the unreadable files."""
    tests, other, unreadable = {}, {}, []
    for name, text in files.items():
        if not TEST_FILE.search(name) or isinstance(text, Unshown):
            continue
        try:
            found, other[name] = find_tests(text)
        except Unreadable as error:
            unreadable.append(f"{name} ({error})")
            continue
        tests.update({f"{name}::{title}": source for title, source in found.items()})
    return tests, other, unreadable


def newly_disabled(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Where a change adds `.skip`, `.only`, `.todo` or similar to a test file."""
    found = []
    for name, text in after.items():
        if not TEST_FILE.search(name) or text == before.get(name) or isinstance(text, Unshown):
            continue
        try:
            known = Counter(line for _, line, _ in find_disabled(before.get(name, "")))
        except Unreadable:
            known = Counter()
        try:
            disabled = find_disabled(text)
        except Unreadable:
            continue  # reported as unreadable
        for number, line, modifier in disabled:
            if known[line]:
                known[line] -= 1
            else:
                found.append(f"{name}:{number} ({modifier})")
    return found


def check(before: dict[str, str], after: dict[str, str]) -> dict:
    """Compare two whole-repo snapshots. Returns the guardrail results."""
    old_tests, old_other, _ = find_all_tests(before)
    new_tests, new_other, unreadable = find_all_tests(after)
    changed_files = [n for n in sorted(before.keys() | after.keys()) if before.get(n) != after.get(n)]
    return {
        "changed_files": changed_files,
        "secrets": find_secrets(diff_snapshots(before, after)),
        "new_dependencies": new_dependencies(before, after),
        "removed_tests": sorted(old_tests.keys() - new_tests.keys()),
        "changed_tests": sorted(t for t in old_tests.keys() & new_tests.keys() if old_tests[t] != new_tests[t]),
        "changed_test_setup": sorted(n for n in old_other.keys() & new_other.keys() if old_other[n] != new_other[n]),
        "disabled_tests": newly_disabled(before, after),
        "unreadable_tests": unreadable,
        "unshown_files": [n for n in changed_files if isinstance(after.get(n, before.get(n)), Unshown)],
        "added_tests": sorted(new_tests.keys() - old_tests.keys()),
        "out_of_scope": [n for n in changed_files if not n.startswith(IN_SCOPE)],
    }


def violations(result: dict) -> list[str]:
    """Hard failures that send the change back without asking the Reviewer."""
    problems = []
    if result["removed_tests"]:
        problems.append("Existing tests were deleted or renamed: " + ", ".join(result["removed_tests"]))
    if result["disabled_tests"]:
        problems.append("Tests were skipped, focused or left to do: " + ", ".join(result["disabled_tests"]))
    if result["unreadable_tests"]:
        problems.append("Test files the guardrails cannot read, simplify them: " + ", ".join(result["unreadable_tests"]))
    if result["out_of_scope"]:
        problems.append("Files outside the allowed paths were changed: " + ", ".join(result["out_of_scope"]))
    if result["secrets"]:
        problems.append("Likely secrets were added, remove them: " + ", ".join(result["secrets"]))
    return problems


def unplanned_test_edits(result: dict, plan: dict | None) -> list[str]:
    """Changed existing tests that the approved plan did not list."""
    allowed = {test_id(t) for t in (plan or {}).get("existing_tests_to_change", [])}
    return [t for t in result["changed_tests"] if t not in allowed]


def test_id(entry: dict) -> str:
    """How a test in a plan is named in the results: 'file::title'."""
    return f"{entry['file'].strip().removeprefix('./')}::{' '.join(entry['title'].split())}"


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
        f"- Test files with changed code outside the tests (setup, mocks, helpers, imports): {items('changed_test_setup')}\n"
        f"- Newly skipped, focused or unfinished tests: {items('disabled_tests')}\n"
        f"- New tests: {items('added_tests')}\n"
        f"- Files changed outside the allowed paths: {items('out_of_scope')}\n"
        f"- Changed files whose content is not in the diff: {items('unshown_files')}\n"
        f"- Likely secrets added: {items('secrets')}\n"
        f"- New dependencies: {items('new_dependencies')}"
        + unplanned
    )
