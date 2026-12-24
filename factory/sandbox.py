"""Contains the code the Builder writes.

Running a test runs the Builder's code. Without a sandbox that code has all of
your permissions: it could read `.env` files or change this pipeline. It runs in
two places, and both are contained:

- When Python runs the checks: `wrap` puts them in the sandbox built into macOS.
- When the Builder runs them: `claude_settings` turns on Claude Code's sandbox.

In both, a check can read this repository except `.env` files, cannot read the
rest of your home folder, and cannot reach the internet. There is no fallback:
without a sandbox nothing runs.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import project

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
HOMES = Path.home().parent  # /Users
ENV_FILE = r"/\.env[^/]*$"


def available() -> bool:
    return sys.platform == "darwin" and Path(SANDBOX_EXEC).exists()


def node_folder() -> list[Path]:
    """The Node installation, if it is inside the home folder (nvm, for example)."""
    node = shutil.which("node")
    folder = Path(node).resolve().parent.parent if node else None
    inside_home = folder and folder != Path.home() and folder.is_relative_to(Path.home())
    return [folder] if inside_home else []


def _quote(path: Path | str) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def profile(repo: Path, temp: Path) -> str:
    """Rules for macOS. A later rule wins over an earlier one."""
    readable = " ".join(f"(subpath {_quote(p)})" for p in (repo, temp, *node_folder()))
    writable = " ".join(f"(subpath {_quote(p)})" for p in (temp, *(repo / p for p in project.CHECKS_WRITE)))
    return f"""(version 1)
(allow default)
(deny file-read-data (subpath {_quote(HOMES)}) (subpath "/Volumes") (subpath "/private/tmp") (subpath "/private/var/folders"))
(allow file-read-data {readable})
; Hidden completely, because Vite stops at a .env file it can see but not open.
(deny file-read-data file-read-metadata (regex #"{ENV_FILE}"))
(deny file-write*)
(allow file-write* {writable} (literal "/dev/null"))
(deny network*)
(allow network-bind network-inbound (local ip "*:*"))
(allow network-outbound (remote ip "localhost:*"))
; No keychain, and no asking other apps to do something.
(deny mach-lookup)
(deny appleevent-send)
"""


def wrap(command: list[str], repo: Path, temp: Path) -> list[str]:
    """The command, run in the sandbox. `temp` is an empty folder it may use."""
    if not available():
        raise RuntimeError("the checks only run in the macOS sandbox")
    return [SANDBOX_EXEC, "-p", profile(repo.resolve(), temp.resolve()), *command]


def check_env(temp: Path) -> dict[str, str]:
    """A small environment, so keys and tokens in your shell do not reach the checks."""
    return {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(temp),
        "TMPDIR": str(temp),
        "LANG": "en_US.UTF-8",
        "CI": "1",
    }


def protected(repo: Path) -> list[Path]:
    """Everything in the repository outside the folders the Builder may change."""
    allowed = [repo / p for p in (*project.IN_SCOPE, *project.CHECKS_WRITE)]
    found = []

    def visit(folder: Path) -> None:
        for path in sorted(folder.iterdir()):
            if path in allowed:
                continue
            if path.is_dir() and any(p.is_relative_to(path) for p in allowed):
                visit(path)
            else:
                found.append(path)

    visit(repo)
    return found


def claude_settings(repo: Path) -> dict:
    """Settings that keep an agent's shell commands in Claude Code's sandbox."""
    repo = repo.resolve()
    vitest = "~/Library/Application Support/vitest"  # Vitest does not start without its own token there
    nuxt = "~/.nuxtrc"  # Nuxt stops if it may not look for this file
    return {
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            "autoAllowBashIfSandboxed": False,
            "filesystem": {
                "denyRead": [str(HOMES), "/Volumes", *(f"{repo}/{pattern}" for pattern in project.HIDDEN)],
                "allowRead": [str(repo), vitest, nuxt, *map(str, node_folder())],
                "denyWrite": [str(path) for path in protected(repo)],
                "allowWrite": [vitest],
            },
            "network": {"allowedDomains": [], "strictAllowlist": True, "allowLocalBinding": True},
        }
    }
