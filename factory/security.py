"""The parts of the security step that do not depend on an agent.

Python scans the change for secrets and decides whether the Security Reviewer
runs. An agent can raise the risk level, but never lower it.
"""

from __future__ import annotations

import json
import re
from fnmatch import fnmatch
from pathlib import Path

from . import project

RISKS = ("low", "medium", "high")

# (name, pattern). When a pattern has a group, the group is the secret.
SECRETS = tuple((name, re.compile(pattern)) for name, pattern in (
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("AWS access key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    ("API key", r"\bsk-[A-Za-z0-9_-]{20,}"),
    ("Slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("signed token (JWT)", r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    # A long value with letters and digits, assigned to a name that sounds secret.
    ("hard-coded secret",
     r"(?i)(?:secret|passw(?:or)?d|token|api_?key|credential)\w*[\"']?\s*[:=]\s*[\"'`]?"
     r"((?=[A-Za-z0-9+/=_-]*[0-9])(?=[A-Za-z0-9+/=_-]*[A-Za-z])[A-Za-z0-9+/=_-]{20,})"),
))


def redact(value):
    """Replace secrets in text, or in every text inside a list or dict."""
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if not isinstance(value, str):
        return value
    for name, pattern in SECRETS:
        value = pattern.sub(
            lambda m: m.group(0).replace(m.group(1), f"[{name} removed]") if m.lastindex else f"[{name} removed]", value
        )
    return value


def added_lines(diff: str) -> list[tuple[str, int, str]]:
    """(file, line number, text) of every line a unified diff adds."""
    lines, name, number = [], "", 0
    in_hunk = False
    for line in diff.split("\n"):  # splitlines() would also split at rarer characters
        if line.startswith("--- ") and not in_hunk:
            continue
        if line.startswith("+++ ") and not in_hunk:
            name = line[6:] if line.startswith("+++ b/") else ""
            continue
        hunk = re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if hunk and not in_hunk:
            old_left = int(hunk[1] or 1)
            number, new_left = int(hunk[2]), int(hunk[3] or 1)
            in_hunk = old_left + new_left > 0
            continue
        if not in_hunk:
            continue
        if line.startswith("+"):
            lines.append((name, number, line[1:]))
            number, new_left = number + 1, new_left - 1
        elif line.startswith("-"):
            old_left -= 1
        else:
            number, new_left, old_left = number + 1, new_left - 1, old_left - 1
        in_hunk = old_left > 0 or new_left > 0
    return lines


def find_secrets(diff: str) -> list[str]:
    """Where the change adds a likely secret. Never contains the secret itself."""
    return [
        f"{name}:{number} ({kind})"
        for name, number, text in added_lines(diff)
        for kind, pattern in SECRETS
        if pattern.search(text)
    ]


def new_dependencies(before: dict[str, str], after: dict[str, str]) -> list[str]:
    def packages(files: dict[str, str], name: str) -> dict:
        try:
            data = json.loads(files.get(name) or "{}")
        except json.JSONDecodeError:
            return {}
        return {**data.get("dependencies", {}), **data.get("devDependencies", {})}

    return [
        f"{name}: {package}"
        for name in sorted(after)
        if Path(name).name == "package.json"
        for package in sorted(packages(after, name).keys() - packages(before, name).keys())
    ]


def ticket_risk(text: str) -> str | None:
    """The risk level in the ticket's Security section, or None if it has none."""
    section = re.search(r"^## Security\s*$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    risk = section and re.search(r"^\*\*Risk:\*\*\s*(low|medium|high)\b", section[1], re.MULTILINE | re.IGNORECASE)
    return risk[1].lower() if risk else None


def review_reason(ticket_text: str, plan: dict, changed_files: list[str], diff: str) -> str | None:
    """Why the Security Reviewer must run, or None if it can be skipped."""
    reasons = []
    # An unknown level counts as high.
    levels = {"ticket": ticket_risk(ticket_text) or "high", "plan": plan.get("security", {}).get("risk", "high")}
    reasons += [f"the {source} says {risk} risk" for source, risk in levels.items() if risk != "low"]
    sensitive = [f for f in changed_files if any(fnmatch(f, pattern) for pattern in project.SENSITIVE)]
    if sensitive:
        reasons.append("sensitive files changed: " + ", ".join(sensitive))
    risky = sorted({f"{name}:{number}" for name, number, text in added_lines(diff) if re.search(project.RISKY_CODE, text)})
    if risky:
        reasons.append("risky code added: " + ", ".join(risky))
    return "; ".join(reasons) or None


def is_blocked(review: dict) -> bool:
    """A high finding blocks the change, whatever verdict the agent gives."""
    return review["verdict"] != "approve" or any(f["severity"] == "high" for f in review["findings"])


def checklist(path: Path) -> str:
    """The numbered checks in tickets/SECURITY.md, so people and agents use the same list."""
    items = re.findall(r"^\d+\. .+$", path.read_text(), re.MULTILINE)
    if not items:
        raise ValueError(f"no checklist found in {path}")
    return "\n".join(items)
