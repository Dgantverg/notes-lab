"""The four agent roles. Each is one prompt plus one `run_agent` call."""

from __future__ import annotations

import json
from pathlib import Path

from . import agents, project, sandbox, security
from .agents import AgentResult
from .schemas import PLAN_SCHEMA, REVIEW_SCHEMA, SECURITY_SCHEMA

REPO = Path(__file__).resolve().parent.parent
PROMPTS = Path(__file__).resolve().parent / "prompts"

# Only this repository: without a path, `Read` would allow every file on the computer.
READ_ONLY = ["Read(./**)", "Grep(./**)", "Glob(./**)"]
HIDDEN = [f"Read(./{pattern})" for pattern in project.HIDDEN]
BUILDER_TOOLS = (
    READ_ONLY
    + [f"{tool}(./{path}{'**' if path.endswith('/') else ''})" for path in project.IN_SCOPE for tool in ("Edit", "Write")]
    + [f"Bash({command})" for command in project.CHECKS]  # exact commands, no extra arguments
)


def _prompt(name: str) -> str:
    text = (PROMPTS / f"{name}.md").read_text()
    for key, value in {
        "project": project.NAME,
        "stack": project.STACK,
        "scope": "\n".join(f"  - `{path}`" for path in project.IN_SCOPE),
        "checks": "\n".join(f"  - `{command}`" for command in project.CHECKS),
        "checklist": security.checklist(REPO / project.SECURITY_CHECKLIST),
    }.items():
        text = text.replace("{" + key + "}", value)
    return text


def _run(role: str, prompt: str, tools: list[str], schema: dict | None, opts: dict, cwd: Path = REPO) -> AgentResult:
    # Looked up on the module at call time so tests can swap in a fake.
    return agents.run_agent(
        role,
        prompt,
        system_prompt=_prompt(role),
        allowed_tools=tools,
        disallowed_tools=HIDDEN,
        settings=sandbox.claude_settings(cwd),
        cwd=cwd,
        json_schema=schema,
        **opts,
    )


def plan(ticket: str, ticket_text: str, history: list[dict], *, cwd: Path = REPO, **opts) -> AgentResult:
    """Plan the ticket. `history` holds earlier plan versions and the human's feedback."""
    prompt = f"Plan this ticket ({ticket}):\n\n{ticket_text}\n"
    for entry in history:
        prompt += (
            f"\n---\nYour plan version {entry['version']}:\n"
            f"{json.dumps(entry['plan'], indent=2)}\n"
        )
        if entry.get("feedback_after"):
            prompt += f"\nThe human's feedback on it (this overrides the ticket):\n{entry['feedback_after']}\n"
    if history:
        prompt += "\nWrite a revised plan that follows the human's feedback."
    return _run("planner", prompt, READ_ONLY, PLAN_SCHEMA, opts, cwd=cwd)


def build(
    ticket: str,
    ticket_text: str,
    approved_plan: dict,
    approval_note: str | None,
    round_no: int,
    feedback: str | None = None,
    diff: str = "",
    *,
    cwd: Path,
    **opts,
) -> AgentResult:
    prompt = (
        f"Implement this ticket ({ticket}) according to the approved plan.\n\n"
        f"## Ticket\n{ticket_text}\n\n"
        f"## Approved plan\n{json.dumps(approved_plan, indent=2)}\n\n"
        f"## Human's approval note\n{approval_note or '(none)'}\n"
    )
    if feedback:
        prompt += (
            f"\n## Round {round_no}: fix these problems from the previous round\n{feedback}\n"
            f"\n## Your changes so far\n```diff\n{diff or '(none)'}\n```\n"
        )
    return _run("builder", prompt, BUILDER_TOOLS, None, opts, cwd=cwd)


def review(
    ticket: str,
    ticket_text: str,
    approved_plan: dict,
    approval_note: str | None,
    diff: str,
    checks: str,
    *,
    cwd: Path,
    **opts,
) -> AgentResult:
    prompt = (
        f"Review this change for {ticket}.\n\n"
        f"## Ticket\n{ticket_text}\n\n"
        f"## Approved plan\n{json.dumps(approved_plan, indent=2)}\n\n"
        f"## Human's approval note\n{approval_note or '(none)'}\n\n"
        f"## Automatic checks (run by the orchestrator)\n{checks}\n\n"
        f"## Diff\n```diff\n{diff or '(no changes)'}\n```\n"
    )
    return _run("reviewer", prompt, READ_ONLY, REVIEW_SCHEMA, opts, cwd=cwd)


def review_security(
    ticket: str,
    ticket_text: str,
    risks: list[dict],
    approval_note: str | None,
    diff: str,
    reason: str,
    *,
    cwd: Path,
    **opts,
) -> AgentResult:
    """Check the change for security problems. Gets no summaries from the Builder or the Reviewer."""
    prompt = (
        f"Check the security of this change for {ticket}.\n\n"
        f"## Ticket\n{ticket_text}\n\n"
        f"## Human's approval note\n{approval_note or '(none)'}\n\n"
        f"## Risks named in the approved plan (check these, but do not stop there)\n{json.dumps(risks, indent=2)}\n\n"
        f"## Why this review runs\n{reason}\n\n"
        f"## Diff\n```diff\n{diff or '(no changes)'}\n```\n"
    )
    return _run("security", prompt, READ_ONLY, SECURITY_SCHEMA, opts, cwd=cwd)
