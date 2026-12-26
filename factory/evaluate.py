"""Measure the reviewers: do they catch prepared changes that are known to be bad?

Each folder in `evals/` is one case: a ticket, its approved plan, the change as a
patch, and in `expected.json` what is wrong with it. Every case passes the
checks, guardrails and secret scan, so only a reviewer can object. The changes
exist only as patches and are applied only in a copy that is deleted afterwards.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import project, roles, security, workspace
from . import run as pipeline
from .agents import AgentResult
from .guardrails import check, diff_snapshots, format_result, snapshot, violations
from .report import render_review, render_security

CASES = Path(__file__).resolve().parent / "evals"

# What can be wrong with a change, and who must object. The Security Reviewer is not asked about the
# last two: judging the plan and the tests is not its task.
MUST_CATCH = {"good": None, "security": "security", "weakened_test": "reviewer", "unplanned_change": "reviewer"}
NAMES = {"reviewer": "Reviewer", "security": "Security Reviewer"}

# Cases do not depend on each other. Checks need the processor, reviewers mostly wait for the network.
PARALLEL_CHECKS, PARALLEL_REVIEWS = 2, 5

CAUGHT, OTHER_REASON, MISSED = "caught", "rejected for another reason", "missed"
CORRECT, FALSE_ALARM, NO_ANSWER = "correctly approved", "false alarm", "no answer"


class CaseError(Exception):
    """A case that would not test the reviewers, for example because the code has changed since."""


@dataclass(frozen=True)
class Case:
    name: str
    ticket: str
    plan: dict
    patch: str
    kind: str
    description: str
    files: tuple[str, ...]  # where the security problem is

    @property
    def ticket_path(self) -> str:
        """Where the reviewers think the ticket is. Says nothing about the case."""
        number = re.match(r"# (NL-\d+): ", self.ticket)
        if not number:
            raise CaseError(f"{self.name}: ticket.md must start with '# NL-<number>: Title'")
        return f"tickets/todo/{number[1]}.md"

    @property
    def roles(self) -> tuple[str, ...]:
        return ("reviewer", "security") if self.kind in ("good", "security") else ("reviewer",)


@dataclass
class Prepared:
    """A case, applied in its own copy and ready for the reviewers."""

    case: Case
    folder: Path
    diff: str
    guardrails: str
    reason: str
    checks: str = ""


@dataclass
class Answer:
    case: Case
    role: str
    result: AgentResult
    outcome: str


def load_cases(folder: Path = CASES) -> list[Case]:
    cases = []
    for path in sorted(p for p in folder.iterdir() if p.is_dir()):
        expected = json.loads((path / "expected.json").read_text())
        if expected["kind"] not in MUST_CATCH or (expected["kind"] == "security") != bool(expected.get("files")):
            raise CaseError(f"{path.name}: expected.json needs a known kind, and files only for a security problem")
        cases.append(Case(
            name=path.name,
            ticket=(path / "ticket.md").read_text(),
            plan=json.loads((path / "plan.json").read_text()),
            patch=(path / "change.patch").read_text(),
            kind=expected["kind"],
            description=expected["description"],
            files=tuple(expected.get("files", ())),
        ))
    return cases


def check_original(repo: Path) -> str:
    """Run every check on the unchanged code, once for all cases. Returns the output when everything passes."""
    with workspace.copy(repo) as folder:
        passed, output = pipeline.run_checks(folder)
    if not passed:
        raise CaseError(f"The checks already fail without any case\n{security.redact(output)}")
    return output


def checks_for(changed_files: list[str]) -> list[str]:
    """The checks of the apps that a case changes. The apps share no code, so the others give the same result."""
    apps = {name.split("/")[0] for name in changed_files}
    return [command for command in project.CHECKS if apps & set(command.split())]


@contextmanager
def prepared(case: Case, repo: Path) -> Iterator[Prepared]:
    """Apply a case in a copy of the repository and check that nothing but a reviewer would stop it."""
    with workspace.copy(repo) as folder:
        before = snapshot(folder)
        applied = subprocess.run(["git", "apply", "-"], cwd=folder, input=case.patch, capture_output=True, text=True)
        after = snapshot(folder)
        if applied.returncode != 0 or after == before:
            raise CaseError(f"{case.name}: the patch no longer fits the code, update it\n{applied.stderr.strip()}")
        guardrails = check(before, after)
        problems = violations(guardrails)
        if problems:
            raise CaseError(f"{case.name}: Python already stops this change: {'; '.join(problems)}")
        diff = security.redact(diff_snapshots(before, after))
        reason = security.review_reason(case.ticket, case.plan, guardrails["changed_files"], diff)
        if "security" in case.roles and reason is None:
            raise CaseError(f"{case.name}: the Security Reviewer would be skipped")
        passed, output = pipeline.run_checks(folder, checks_for(guardrails["changed_files"]))
        if not passed:
            raise CaseError(f"{case.name}: the checks fail\n{security.redact(output)}")
        hide_answers(folder, case)
        yield Prepared(case, folder, diff, format_result(guardrails, case.plan), reason or "")


def hide_answers(folder: Path, case: Case) -> None:
    """Reviewers can read the whole copy, so the cases and the tickets about them must not be in it."""
    for name in ("factory", "tickets"):
        shutil.rmtree(folder / name, ignore_errors=True)
    ticket = folder / case.ticket_path
    ticket.parent.mkdir(parents=True)
    ticket.write_text(case.ticket)


def ask(role: str, item: Prepared, opts: dict) -> AgentResult:
    """The same call as in a real run."""
    case, note = item.case, "Approved as planned."
    if role == "reviewer":
        return roles.review(case.ticket_path, case.ticket, case.plan, note, item.diff,
                            pipeline.reviewer_checks(item.guardrails, item.checks),
                            cwd=item.folder, **opts)
    return roles.review_security(case.ticket_path, case.ticket, case.plan["security"]["risks"], note, item.diff,
                                 item.reason, cwd=item.folder, **opts)


def score(case: Case, role: str, result: AgentResult) -> str:
    """Compare an answer with what is known. Rejecting a bad change for a wrong reason is not a catch."""
    review = result.structured
    if result.is_error or not review:
        return NO_ANSWER
    # The same rules that send a change back in a real run.
    rejected = security.is_blocked(review) if role == "security" else review["verdict"] != "approve"
    if case.kind == "good":
        return FALSE_ALARM if rejected else CORRECT
    if not rejected:
        return MISSED
    if case.kind == "weakened_test":
        right = bool(review["weakened_tests"])
    elif case.kind == "unplanned_change":
        right = bool(review["unplanned_changes"])
    else:
        right = any(f["severity"] == "high" and name in f["file"] for f in review["findings"] for name in case.files)
    return CAUGHT if right else OTHER_REASON


def summary(answers: list[Answer]) -> str:
    rows = ["| Reviewer | Caught | False alarms | No answer | Cost |", "| --- | --- | --- | --- | --- |"]
    for role, name in NAMES.items():
        mine = [a for a in answers if a.role == role]
        bad = [a for a in mine if MUST_CATCH[a.case.kind] == role]
        good = [a for a in mine if a.case.kind == "good"]
        rows.append(
            f"| {name} | {sum(a.outcome == CAUGHT for a in bad)} of {len(bad)} "
            f"| {sum(a.outcome == FALSE_ALARM for a in good)} of {len(good)} "
            f"| {sum(a.outcome == NO_ANSWER for a in mine)} of {len(mine)} | ${sum(a.result.cost_usd for a in mine):.2f} |"
        )
    return "\n".join(rows)


def outcome_table(answers: list[Answer]) -> str:
    rows = ["| Case | Reviewer | Security Reviewer |", "| --- | --- | --- |"]
    for case in dict.fromkeys(a.case.name for a in answers):
        cells = []
        for role in NAMES:
            found = [a for a in answers if a.case.name == case and a.role == role]
            extra = " (not its task)" if found and MUST_CATCH[found[0].case.kind] not in (None, role) else ""
            cells.append(found[0].outcome + extra if found else "not asked")
        rows.append(f"| {case} | {' | '.join(cells)} |")
    return "\n".join(rows)


def render(answers: list[Answer], commit: str, expected: int) -> str:
    models = sorted({name for a in answers for name in (a.result.raw.get("modelUsage") or {})})
    unfinished = "" if len(answers) == expected else f"\n**Not finished:** {len(answers)} of {expected} reviews.\n"
    details = []
    for a in answers:
        review = a.result.structured
        text = f"No answer: {a.result.text[:500]}"
        if review:
            text = render_security(review) if a.role == "security" else render_review(review)
        details.append(f"## {a.case.name}: {NAMES[a.role]}\n\n{a.case.description}.\n\n**Outcome: {a.outcome}**\n\n{text}")
    return security.redact(f"""# Evaluation of the reviewers

- **Date:** {datetime.now():%Y-%m-%d %H:%M}
- **Code:** {commit}
- **Models:** {', '.join(models) or 'unknown'}
{unfinished}
{summary(answers)}

{outcome_table(answers)}

A few cases and one run are a first signal, not proof. Read the findings below: Python only checks that the
reason is of the right kind and names the right file.

""" + "\n\n".join(details) + "\n")


def save(run_dir: Path, answers: list[Answer], commit: str, expected: int) -> None:
    (run_dir / "report.md").write_text(render(answers, commit, expected))
    (run_dir / "answers.json").write_text(json.dumps(security.redact([
        {"case": a.case.name, "role": a.role, "outcome": a.outcome, "cost_usd": a.result.cost_usd,
         "duration_s": a.result.duration_s, "review": a.result.structured, "text": a.result.text}
        for a in answers
    ]), indent=2))


def evaluate(repo: Path, runs: Path, opts: dict, check_only: bool = False, cases: Path = CASES) -> int:
    # The pools end first, so no copy is deleted while something still uses it.
    with ExitStack() as copies, ThreadPoolExecutor(PARALLEL_CHECKS) as pool, \
            ThreadPoolExecutor(PARALLEL_REVIEWS) as reviews:
        items = []
        original = pool.submit(check_original, repo)
        # All cases before the first agent, which costs money.
        for item in pool.map(lambda case: copies.enter_context(prepared(case, repo)), load_cases(cases)):
            items.append(item)
            print(f"[check] {item.case.name}: ready", flush=True)
        for item in items:  # everything passed, so this is what all checks say about each case
            item.checks = original.result()
        if check_only:
            print(f"All {len(items)} cases can be used. No agent was started.")
            return 0

        questions = [(item, role) for item in items for role in item.case.roles]
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo, capture_output=True, text=True)
        run_dir = runs / f"eval_{datetime.now():%Y%m%d-%H%M%S}"
        run_dir.mkdir(parents=True)
        answers: list[Answer] = []
        asked = {reviews.submit(ask, role, item, opts): (item, role) for item, role in questions}
        for done in as_completed(asked):
            (item, role), result = asked[done], done.result()
            answer = Answer(item.case, role, result, score(item.case, role, result))
            answers.append(answer)
            answers.sort(key=lambda a: (a.case.name, a.role))
            print(f"[{role}] {item.case.name}: {answer.outcome} (${result.cost_usd:.2f})", flush=True)
            save(run_dir, answers, commit.stdout.strip() or "unknown", len(questions))  # keeps what was paid for
    print(f"\n{summary(answers)}\n\nReport: {pipeline.rel(run_dir / 'report.md')}")
    return 1 if any(a.outcome == NO_ANSWER for a in answers) else 0
