"""Copies of the repository, so nothing the Builder does touches the real one.

    work   the Builder edits and runs its code here
    clean  the original plus the changed files from the allowed paths; checks
           and reviewers use it, and the Builder never does

Only reviewed files are copied from `clean` to the repository. Anything else the
Builder's code leaves behind, such as a planted `node_modules` folder, is
deleted with the copies. `.env` files and `project.NOT_COPIED` are never in a copy.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from . import project
from .guardrails import snapshot


def _create(repo: Path, target: Path) -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=repo, capture_output=True, text=True, check=True,
    ).stdout
    for name in filter(None, listed.split("\0")):
        source = repo / name
        if source.name.startswith(".env") or not (source.is_file() or source.is_symlink()):
            continue
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target / name, follow_symlinks=False)
    for name in (*project.DEPENDENCIES, *project.CHECKS_WRITE):
        if (repo / name).is_dir():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            # -c shares the data with the original until one of them changes, so this costs little space.
            options = "-Rc" if sys.platform == "darwin" else "-R"
            subprocess.run(["cp", options, str(repo / name), str(target / name)], check=True, capture_output=True)
    for name in project.NOT_COPIED:  # before anyone gets the copy
        left_out = target / name
        if left_out.is_dir() and not left_out.is_symlink():
            shutil.rmtree(left_out)
        else:
            left_out.unlink(missing_ok=True)


@contextmanager
def copy(repo: Path) -> Iterator[Path]:
    """One fresh copy of the repository, deleted afterwards."""
    with tempfile.TemporaryDirectory(prefix="factory-", ignore_cleanup_errors=True) as folder:
        target = Path(folder).resolve()
        _create(repo, target)
        yield target


@contextmanager
def copies(repo: Path) -> Iterator[tuple[Path, Path]]:
    """Two fresh copies of the repository, (work, clean), deleted afterwards."""
    with copy(repo) as work, copy(repo) as clean:
        yield work, clean


def code_version(repo: Path) -> dict:
    """The commit the code is at, and whether files differ from it (new files count too). None if unknown."""
    def git(*command: str) -> str | None:
        done = subprocess.run(["git", *command], cwd=repo, capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else None

    commit, changes = git("rev-parse", "--verify", "HEAD"), git("status", "--porcelain")
    return {"commit": commit, "uncommitted_changes": None if changes is None else bool(changes)}


def links(folder: Path, names: Iterable[str]) -> list[str]:
    return [name for name in names if (folder / name).is_symlink()]


def transfer(source: Path, target: Path, names: Iterable[str]) -> None:
    """Make these files in `target` the same as in `source`. Only for the allowed paths, and never links."""
    for name in names:
        if not name.startswith(project.IN_SCOPE) or ".." in Path(name).parts:
            raise PermissionError(f"not an allowed path: {name}")
        old, new = source / name, target / name
        if old.is_symlink():
            raise PermissionError(f"a link: {name}")
        if old.is_file():
            new.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old, new, follow_symlinks=False)
        else:
            new.unlink(missing_ok=True)


def apply(clean: Path, repo: Path, names: list[str], baseline: dict[str, str]) -> list[str]:
    """Copy reviewed files to the repository. If you changed one of them meanwhile, copy nothing and return those."""
    current = snapshot(repo)
    conflicts = [name for name in names if current.get(name) != baseline.get(name) or os.path.islink(repo / name)]
    if not conflicts:
        transfer(clean, repo, names)
    return conflicts
