"""Run state, kept in factory/runs/<run>/state.json.

Persisting state lets a run pause at the human approval gate and resume later
in another process (`factory approve RUN_DIR`), and gives the report a full
record of what happened.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .agents import AgentResult
from .security import redact

# planning -> awaiting_approval -> (approved -> building -> done | failed) | rejected
STATUSES = {"planning", "awaiting_approval", "approved", "rejected", "building", "done", "failed"}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def new_state(ticket: str, ticket_text: str) -> dict:
    return {
        "ticket": ticket,
        "ticket_text": ticket_text,
        "commit": None,  # the code the run started from; runs before NL-29 do not have these two
        "uncommitted_changes": None,
        "status": "planning",
        "plans": [],  # [{version, plan, feedback_before}]
        "approval": None,  # {decision, by, note, time, plan_version}
        "agents": [],  # AgentResult dicts, in call order
        "timeline": [],  # [{time, step, detail}]
        "guardrails": None,
        "security": None,  # {reason, review}: reason is None when the review was skipped
        "final_tests": None,  # {passed, output}
        "failure_reason": None,
        "created": now(),
    }


def path(run_dir: Path) -> Path:
    return run_dir / "state.json"


def load(run_dir: Path) -> dict:
    return json.loads(path(run_dir).read_text())


def save(run_dir: Path, state: dict) -> None:
    path(run_dir).write_text(json.dumps(redact(state), indent=2))


def set_status(state: dict, status: str) -> None:
    assert status in STATUSES, status
    state["status"] = status


def log(state: dict, step: str, detail: str = "") -> None:
    state["timeline"].append({"time": now(), "step": step, "detail": detail})


def add_agent(state: dict, result: AgentResult, label: str) -> None:
    data = asdict(result)
    data.pop("raw", None)
    data["label"] = label
    state["agents"].append(data)


def agent_results(state: dict) -> list[AgentResult]:
    results = []
    for data in state["agents"]:
        fields = {k: v for k, v in data.items() if k != "label"}
        result = AgentResult(**fields)
        result.role = data.get("label", result.role)
        results.append(result)
    return results


def current_plan(state: dict) -> dict | None:
    return state["plans"][-1]["plan"] if state["plans"] else None
