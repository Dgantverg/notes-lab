"""Quality score and metrics for one run, computed only from state.json.

Most points come from facts Python measured (tests, which tests were added or
changed, rounds). One component, acceptance criteria met, is the Reviewer's
judgement, and the report labels it as such.
"""

from __future__ import annotations

import re
from collections import defaultdict

# Matches a test name but not a test file name: "test_cli" in "test_cli.py" is skipped.
_TEST_NAME = re.compile(r"\b(test_\w+)\b(?!\.py)")


def test_name(text: str) -> str | None:
    """The first test function name in a plan entry like 'tests/x.py::test_y: does z'."""
    match = _TEST_NAME.search(text)
    return match.group(1) if match else None


def _short(qualified: str) -> str:
    return qualified.rsplit("::", 1)[-1]


def compute_metrics(state: dict) -> dict:
    plan = state["plans"][-1]["plan"] if state["plans"] else {}
    guard = state.get("guardrails") or {}
    agents = state.get("agents", [])
    approved = bool(state.get("approval")) and state["approval"]["decision"] == "approved"

    # Facts measured by Python.
    tests = state.get("final_tests") or {}
    tests_passed = bool(tests.get("passed"))

    planned = {n for n in (test_name(t) for t in plan.get("tests_to_add", [])) if n}
    added = {_short(t) for t in guard.get("added_tests", [])}
    missing_planned = sorted(planned - added)

    allowed_changes = {n for n in (test_name(t["test"]) for t in plan.get("existing_tests_to_change", [])) if n}
    unplanned_edits = sorted(t for t in guard.get("changed_tests", []) if _short(t) not in allowed_changes)

    build_rounds = sum(1 for a in agents if a["role"] == "builder")
    violation_rounds = sum(
        1 for t in state.get("timeline", []) if t["step"].startswith("checks") and ";" in t["detail"]
    )

    # The Reviewer's judgement (last review).
    reviews = [a for a in agents if a["role"] == "reviewer" and a.get("structured")]
    criteria = reviews[-1]["structured"]["criteria"] if reviews else []
    met = sum(1 for c in criteria if c["met"])

    cost_by_role: dict[str, float] = defaultdict(float)
    for a in agents:
        cost_by_role[a["role"]] += a["cost_usd"]
    total_cost = sum(cost_by_role.values())
    total_tokens = sum(
        a["input_tokens"] + a["output_tokens"] + a["cache_read_tokens"] + a["cache_write_tokens"] for a in agents
    )

    round_points = {1: 10, 2: 5}.get(build_rounds, 0)
    components = [
        {"name": "Final tests pass", "points": 30 if tests_passed else 0, "max": 30,
         "source": "measured by Python", "detail": "pass" if tests_passed else "fail or not run"},
        {"name": "Acceptance criteria met", "points": round(30 * met / len(criteria)) if criteria else 0, "max": 30,
         "source": "judged by the Reviewer", "detail": f"{met}/{len(criteria)}"},
        {"name": "Planned tests exist", "points": round(15 * (len(planned) - len(missing_planned)) / len(planned))
         if planned else 15, "max": 15, "source": "measured by Python",
         "detail": f"{len(planned) - len(missing_planned)}/{len(planned)}"
         + (f"; missing: {', '.join(missing_planned)}" if missing_planned else "")},
        {"name": "No unplanned edits to existing tests", "points": 0 if unplanned_edits else 15, "max": 15,
         "source": "measured by Python", "detail": ", ".join(unplanned_edits) or "none"},
        {"name": "Accepted in round 1", "points": round_points, "max": 10,
         "source": "measured by Python", "detail": f"{build_rounds} build round(s)"},
    ]

    scored = approved and state["status"] == "done"
    return {
        "ticket": state["ticket"],
        "status": state["status"],
        "approved_by_human": approved,
        "score": sum(c["points"] for c in components) if scored else 0,
        "score_note": None if scored else f"score is 0 because the run is '{state['status']}'",
        "components": components,
        "plan_versions": len(state["plans"]),
        "build_rounds": build_rounds,
        "rounds_with_violations": violation_rounds,
        "criteria_met": met,
        "criteria_total": len(criteria),
        "missing_planned_tests": missing_planned,
        "unplanned_test_edits": unplanned_edits,
        "total_cost_usd": round(total_cost, 4),
        "cost_by_role_usd": {k: round(v, 4) for k, v in cost_by_role.items()},
        "cost_per_criterion_met_usd": round(total_cost / met, 4) if met else None,
        "total_tokens": total_tokens,
        "total_time_s": round(sum(a["duration_s"] for a in agents), 1),
        "agent_calls": len(agents),
    }


def render_metrics(m: dict) -> str:
    rows = "\n".join(
        f"| {c['name']} | {c['points']}/{c['max']} | {c['detail']} | {c['source']} |" for c in m["components"]
    )
    roles = ", ".join(f"{k} ${v:.2f}" for k, v in m["cost_by_role_usd"].items())
    per_criterion = f"${m['cost_per_criterion_met_usd']:.2f}" if m["cost_per_criterion_met_usd"] else "n/a"
    return f"""**Score: {m['score']}/100**{f" ({m['score_note']})" if m['score_note'] else ""}

| Component | Points | Detail | Source |
| --- | ---: | --- | --- |
{rows}

- Plan versions: {m['plan_versions']}, build rounds: {m['build_rounds']}, rounds with check violations: {m['rounds_with_violations']}
- Cost: ${m['total_cost_usd']:.2f} ({roles}), {m['total_tokens']:,} tokens, {m['total_time_s']:.0f} s in {m['agent_calls']} agent calls
- Cost per acceptance criterion met: {per_criterion}
"""
