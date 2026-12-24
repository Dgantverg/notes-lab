"""Markdown rendering: the plan shown to the human, and the run report."""

from __future__ import annotations

from pathlib import Path

from .agents import AgentResult
from .guardrails import test_id
from .metrics import compute_metrics, render_metrics
from .security import redact
from .state import agent_results, current_plan


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items) or "- none"


def render_plan(plan: dict, version: int) -> str:
    conflicts = "\n".join(
        f"- **{c['with']}**: {c['why']}\n  - Proposal: {c['proposal']}" for c in plan["conflicts"]
    ) or "- none"
    changed_tests = "\n".join(
        f"- `{test_id(t)}`: {t['why']}" for t in plan["existing_tests_to_change"]
    ) or "- none"
    risks = "\n".join(f"- {r['risk']}\n  - Covered by: {r['covered_by']}" for r in plan["security"]["risks"]) or "- none"
    criteria = "\n".join(
        f"| {c['criterion']} | {c['how_verified']} |" for c in plan["criteria_map"]
    )
    return f"""## Plan v{version}

{plan['summary']}

**Ambiguity:** {plan['ambiguity']}

### Open questions for the human
{_bullets(plan['open_questions'])}

### Conflicts
{conflicts}

### Security (risk: {plan['security']['risk']})
{risks}

### Steps
{_bullets(plan['steps'])}

### Files to change
{_bullets(plan['files_to_change'])}

### Tests to add
{_bullets([f'`{test_id(t)}`' for t in plan['tests_to_add']])}

### Existing tests to change
{changed_tests}

### Acceptance criteria and how they are verified
| Criterion | How verified |
| --- | --- |
{criteria}
"""


def render_review(review: dict) -> str:
    criteria = "\n".join(
        f"| {'yes' if c['met'] else '**no**'} | {c['criterion']} | {c['evidence']} |"
        for c in review["criteria"]
    )
    findings = "\n".join(
        f"- **{f['severity']}** `{f['file']}`: {f['issue']}" for f in review["findings"]
    ) or "- none"
    return f"""**Verdict: {review['verdict']}**

| Met | Criterion | Evidence |
| --- | --- | --- |
{criteria}

Findings:
{findings}

Unplanned changes: {', '.join(review['unplanned_changes']) or 'none'}
Weakened tests: {', '.join(review['weakened_tests']) or 'none'}
"""


def render_security(review: dict) -> str:
    checks = "\n".join(f"| {c['result']} | {c['check']} | {c['evidence']} |" for c in review["checklist"])
    findings = "\n".join(
        f"- **{f['severity']}** `{f['file']}`: {f['issue']}\n  - Fix: {f['fix']}" for f in review["findings"]
    ) or "- none"
    return f"""**Verdict: {review['verdict']}**

| Result | Check | Evidence |
| --- | --- | --- |
{checks}

Findings:
{findings}
"""


def _security_section(state: dict) -> str:
    security = state.get("security")
    if not security:
        return "Not reached: the last build round was not accepted before this step."
    if not security["reason"]:
        return "Skipped: the ticket and the plan say low risk, and no sensitive file or risky code changed."
    review = render_security(security["review"]) if security["review"] else "The Security Reviewer gave no verdict."
    return f"Reviewed because {security['reason']}.\n\n{review}"


def format_cost_table(results: list[AgentResult]) -> str:
    rows = [
        "| Agent | Turns | Input | Output | Cache read | Cache write | Cost (USD) | Time (s) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        rows.append(
            f"| {r.role} | {r.num_turns} | {r.input_tokens:,} | {r.output_tokens:,} | "
            f"{r.cache_read_tokens:,} | {r.cache_write_tokens:,} | {r.cost_usd:.4f} | {r.duration_s:.0f} |"
        )
    total_cost = sum(r.cost_usd for r in results)
    total_time = sum(r.duration_s for r in results)
    rows.append(f"| **Total** | | | | | | **{total_cost:.4f}** | {total_time:.0f} |")
    return "\n".join(rows)


def write_report(run_dir: Path, state: dict, files: str = "(no changes)") -> Path:
    approval = state["approval"]
    if approval is None:
        approval_text = "Not decided yet: the run is waiting for a human."
    else:
        approval_text = (
            f"- **Decision:** {approval['decision']}\n"
            f"- **By:** {approval['by']}\n"
            f"- **When:** {approval['time']}\n"
            f"- **Plan version:** v{approval['plan_version']}\n"
            f"- **Note:** {approval.get('note') or '(none)'}"
        )

    history = ""
    for entry in state["plans"][:-1]:
        history += f"- v{entry['version']}: feedback from the human: {entry.get('feedback_after') or '(none)'}\n"

    plan = current_plan(state)
    plan_text = render_plan(plan, state["plans"][-1]["version"]) if plan else "(no plan)"

    timeline = "\n".join(
        f"| {t['time'][11:]} | {t['step']} | {t['detail']} |" for t in state["timeline"]
    )

    tests = state.get("final_tests")
    tests_text = (
        f"Result: **{'pass' if tests['passed'] else 'fail'}**\n\n```\n{tests['output']}\n```"
        if tests
        else "Not run (no code was built)."
    )

    report = f"""# Run report: {state['ticket']}

- **Started:** {state['created']}
- **Status:** {state['status']}{f" ({state['failure_reason']})" if state.get('failure_reason') else ""}
- **Plan approved by a human:** {"yes" if approval and approval['decision'] == 'approved' else "no"}

## Quality score

{render_metrics(compute_metrics(state))}

## Ticket

{state['ticket_text'].strip()}

## Human approval

{approval_text}

{"### Earlier plan versions" + chr(10) + history if history else ""}
{plan_text}

## What each agent did

| Time | Step | Detail |
| --- | --- | --- |
{timeline}

{_agent_sections(state)}

## Security review

{_security_section(state)}

## Final checks (run by Python, not an agent)

{tests_text}

## Automatic checks (last round)

{state.get('guardrails_text') or 'Not run.'}

## Files changed

```
{files}
```

Full diff: `changes.diff` in this folder.

## Cost and tokens

{format_cost_table(agent_results(state))}
"""
    out = run_dir / "report.md"
    out.write_text(redact(report))
    return out


def _agent_sections(state: dict) -> str:
    """The Builder's summaries and the Reviewer's verdicts, in order."""
    parts = []
    for data in state["agents"]:
        label = data.get("label", data["role"])
        if data["role"] == "builder":
            parts.append(f"### {label}\n\n{data['text'].strip() or '(no answer)'}")
        elif data["role"] == "reviewer" and data.get("structured"):
            parts.append(f"### {label}\n\n{render_review(data['structured'])}")
    return "\n\n".join(parts)
