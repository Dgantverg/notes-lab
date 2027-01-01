"""Measure the Planner: do its plans cover what a human once had to add?

Each folder in `planner_evals/` is one past run: the ticket as it was planned, the
commit it started from, the first plan, and the corrections the human made
(points). The Planner plans the ticket again in a copy of the old code, and a
judge without tools compares the new plan with the points. Python checks the
judge's quotes. Nothing from an old commit is installed or run.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import project, roles, security, workspace
from . import run as pipeline
from .agents import AgentResult
from .evaluate import PARALLEL_REVIEWS, CaseError
from .report import render_plan
from .schemas import PLAN_SCHEMA

CASES = Path(__file__).resolve().parent / "planner_evals"
REPEAT = 3

COVERED, ASKED, MISSED = "covered", "asked", "missed"
NO_ANSWER = "no valid answer"
MIN_QUOTE = 15  # a shorter quote, such as "the", is in every plan


@dataclass(frozen=True)
class Point:
    text: str
    first_plan: str  # what the first plan of the real run did about it: missed, or asked


@dataclass(frozen=True, eq=False)
class Case:
    name: str
    ticket_path: str
    ticket: str
    commit: str
    held_out: bool
    points: tuple[Point, ...]  # none: a control, to see whether simple plans get worse
    first_plan: dict
    covering_plan: dict | None  # written by hand, covers every point


@dataclass(frozen=True)
class Verdict:
    """What the judge says about one point, after Python has checked it."""

    outcome: str
    quote: str = ""
    problem: str = ""


@dataclass
class Planned:
    """One new plan for a case, and the judge's answers about it."""

    case: Case
    repeat: int
    result: AgentResult
    judged: AgentResult | None = None
    verdicts: list[Verdict] = field(default_factory=list)

    @property
    def plan(self) -> dict | None:
        return usable_plan(self.result)


@dataclass
class JudgeTest:
    """One answer of the judge about a plan whose correct answers are known."""

    case: Case
    kind: str
    repeat: int
    expected: list[str]
    judged: AgentResult
    verdicts: list[Verdict]


# --- cases ------------------------------------------------------------------------


def load_cases(folder: Path = CASES) -> list[Case]:
    cases = []
    for path in sorted(p for p in folder.iterdir() if p.is_dir()):
        data = json.loads((path / "case.json").read_text())
        points = tuple(Point(p["text"], p.get("first_plan", MISSED)) for p in data["points"])
        covering = path / "covering_plan.json"
        case = Case(
            name=path.name,
            ticket_path=data["ticket_path"],
            ticket=(path / "ticket.md").read_text(),
            commit=data["commit"],
            held_out=data["held_out"],
            points=points,
            first_plan=json.loads((path / "first_plan.json").read_text()),
            covering_plan=json.loads(covering.read_text()) if covering.exists() else None,
        )
        if not re.fullmatch(r"[0-9a-f]{40}", case.commit):
            raise CaseError(f"{case.name}: commit must be the full hash")
        if not re.fullmatch(r"tickets/(?:\w+/)?NL-\d+\.md", case.ticket_path):
            raise CaseError(f"{case.name}: ticket_path must be a ticket, such as tickets/todo/NL-1.md")
        if any(p.first_plan not in (MISSED, ASKED) for p in points):
            raise CaseError(f"{case.name}: a point is something the first plan missed or only asked")
        if bool(points) != bool(case.covering_plan):
            raise CaseError(f"{case.name}: a case with points, and only such a case, needs covering_plan.json")
        cases.append(case)
    return cases


def cases_hash(cases: list[Case]) -> str:
    """Identifies what was asked. Reports with another hash cannot be compared."""
    content = [[c.name, c.ticket_path, c.ticket, c.commit, c.held_out, [p.text for p in c.points]] for c in cases]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()[:12]


@contextmanager
def prepared(case: Case, repo: Path) -> Iterator[Path]:
    """A copy of the code at the case's commit, without anything that could give the Planner the answers."""
    archive = subprocess.run(["git", "archive", "--format=tar", case.commit], cwd=repo, capture_output=True)
    if archive.returncode != 0:
        raise CaseError(f"{case.name}: commit {case.commit[:7]} is not in this repository. Is it a shallow clone?")
    with tempfile.TemporaryDirectory(prefix="factory-", ignore_cleanup_errors=True) as temp:
        folder = Path(temp).resolve()
        subprocess.run(["tar", "-xf", "-", "-C", str(folder)], input=archive.stdout, check=True, capture_output=True)
        hide_answers(folder, case)
        yield folder


def hide_answers(folder: Path, case: Case) -> None:
    checklist = folder / project.SECURITY_CHECKLIST
    if not checklist.is_file():
        raise CaseError(f"{case.name}: the commit has no {project.SECURITY_CHECKLIST}, which the Planner needs")
    text = checklist.read_text()
    for name in ("factory", "tickets"):
        shutil.rmtree(folder / name, ignore_errors=True)
    for path in folder.rglob(".env*"):
        path.unlink()
    for path, content in ((checklist, text), (folder / case.ticket_path, case.ticket)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


# --- the judge ----------------------------------------------------------------------


def _texts(value) -> Iterator[str]:
    """Every text in a plan, with single spaces."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _texts(item)
    elif isinstance(value, str):
        yield _spaces(value)


def _spaces(text: str) -> str:
    return " ".join(text.split())


def check_quote(outcome: str, quote: str, plan: dict) -> str:
    """Why this quote does not prove the answer, or an empty text."""
    quote = _spaces(quote.replace('\\"', '"'))  # the judge sees the plan as JSON
    if len(quote) < MIN_QUOTE:
        return "the quote is missing or too short"
    if not any(quote in text for text in _texts(plan)):
        return "the quote is not in the plan"
    if outcome == ASKED and not any(quote in text for text in _texts(plan["open_questions"])):
        return "the quote is not from an open question"
    return ""


def verdicts(points: tuple[Point, ...], plan: dict, judged: AgentResult) -> list[Verdict]:
    """One checked answer per point. Anything else than one clear answer with a real quote is no answer."""
    if judged.is_error or not judged.structured:
        return [Verdict(NO_ANSWER, problem=f"the judge failed: {judged.text[:200]}")] * len(points)
    checked = []
    for number in range(1, len(points) + 1):
        answers = [a for a in judged.structured.get("answers", []) if a["point"] == number]
        if len(answers) != 1:
            checked.append(Verdict(NO_ANSWER, problem=f"{len(answers)} answers for this point"))
            continue
        outcome, quote = answers[0]["outcome"], answers[0]["quote"]
        if outcome not in (COVERED, ASKED, MISSED):
            checked.append(Verdict(NO_ANSWER, quote, "unknown answer"))
            continue
        problem = "" if outcome == MISSED else check_quote(outcome, quote, plan)
        checked.append(Verdict(NO_ANSWER if problem else outcome, quote, f"{outcome}: {problem}" if problem else ""))
    return checked


def ask_judge(case: Case, plan: dict, opts: dict) -> tuple[AgentResult, list[Verdict]]:
    judged = roles.judge(case.ticket, [p.text for p in case.points], plan, **opts)
    return judged, verdicts(case.points, plan, judged)


# --- measuring ------------------------------------------------------------------------


def usable_plan(result: AgentResult) -> dict | None:
    """The plan, or None. Another model server may return one without all its parts."""
    plan = result.structured
    return plan if not result.is_error and plan and set(PLAN_SCHEMA["required"]) <= plan.keys() else None


def plan_case(case: Case, folder: Path, repeat: int, opts: dict, template: str | None = None) -> Planned:
    """The same call as the first one of a real run, then the judge. `template` is a proposed Planner's prompt."""
    planned = Planned(case, repeat, roles.plan(case.ticket_path, case.ticket, [], cwd=folder, template=template, **opts))
    if planned.plan and case.points:
        planned.judged, planned.verdicts = ask_judge(case, planned.plan, opts)
    return planned


def judge_known_plan(case: Case, kind: str, repeat: int, opts: dict) -> JudgeTest:
    first = kind == "first plan"
    plan = case.first_plan if first else case.covering_plan
    expected = [p.first_plan if first else COVERED for p in case.points]
    return JudgeTest(case, kind, repeat, expected, *ask_judge(case, plan, opts))


def count(items: list[Verdict], outcome: str) -> int:
    return sum(v.outcome == outcome for v in items)


def planner_row(name: str, mine: list[Planned], repeat: int) -> str:
    points = [v for p in mine for v in p.verdicts]
    plans = [p.plan for p in mine if p.plan]
    # Covered per repeat, of the points that were judged in it.
    spread = []
    for number in range(1, repeat + 1):
        judged = [v for p in mine if p.repeat == number for v in p.verdicts if v.outcome != NO_ANSWER]
        spread.append(f"{count(judged, COVERED)}/{len(judged)}" if judged else "–")
    questions = f"{sum(len(p['open_questions']) for p in plans) / len(plans):.1f}" if plans else "–"
    cells = [
        name, *(str(count(points, outcome)) for outcome in (COVERED, ASKED, MISSED)), ", ".join(spread), questions,
        f"{sum(p['ambiguity'] == 'blocking' for p in plans)} of {len(plans)}",
        f"{len(mine) - len(plans)} of {len(mine)}", f"{count(points, NO_ANSWER)} of {len(points)}",
        f"${sum(p.result.cost_usd for p in mine):.2f}",
        f"${sum(p.judged.cost_usd for p in mine if p.judged):.2f}",
    ]
    return f"| {' | '.join(cells)} |"


def planner_summary(answers: list[Planned], repeat: int) -> str:
    rows = [
        "| Case | Covered | Asked | Missed | Covered per repeat | Open questions per plan | Blocking | Failed plans "
        "| Failed judgements | Cost of plans | Cost of judge |",
        "|" + " --- |" * 11,
    ]
    for case in dict.fromkeys(a.case for a in sorted(answers, key=lambda a: (a.case.held_out, a.case.name))):
        label = case.name + (" (held out)" if case.held_out else "" if case.points else " (control)")
        rows.append(planner_row(label, [a for a in answers if a.case is case], repeat))
    for label, mine in (
        ("**All but held out**", [a for a in answers if not a.case.held_out]),
        ("**Held out**", [a for a in answers if a.case.held_out]),
        ("**Total**", answers),
    ):
        rows.append(planner_row(label, mine, repeat))
    return "\n".join(rows)


def point_table(answers: list[Planned]) -> str:
    rows = ["| Case | Point | Answers |", "| --- | --- | --- |"]
    for case in dict.fromkeys(a.case for a in answers):
        for number, point in enumerate(case.points):
            found = [a.verdicts[number].outcome if a.verdicts else "no plan" for a in answers if a.case is case]
            rows.append(f"| {case.name} | {point.text} | {', '.join(found)} |")
    return "\n".join(rows)


def verdict_list(case: Case, items: list[Verdict]) -> str:
    return "\n".join(
        f"- **{v.outcome}**: {p.text}" + (f"\n  - Quote: {_spaces(v.quote)}" if v.quote else "")
        + (f"\n  - Rejected: {v.problem}" if v.problem else "")
        for p, v in zip(case.points, items)
    )


def render_planner(answers: list[Planned], head: str, expected: int, repeat: int) -> str:
    details = []
    for a in answers:
        plan = render_plan(a.plan, 1).replace("\n## ", "\n### ") if a.plan else f"No plan: {a.result.text[:500]}"
        details.append(f"## {a.case.name}, repeat {a.repeat}\n\n{verdict_list(a.case, a.verdicts)}\n\n{plan}")
    return f"""# Evaluation of the Planner

{head}{unfinished(len(answers), expected, 'plans')}
{planner_summary(answers, repeat)}

{point_table(answers)}

A few cases are a first signal, not proof. Compare two reports only if the cases, the judge's prompt and the
model are the same, and look at the spread between repeats first: a smaller difference says nothing. Do not write a prompt for
the held-out cases.

""" + "\n\n".join(details) + "\n"


def judge_summary(answers: list[JudgeTest]) -> str:
    rows = ["| Plans | Points | Right | Wrong | No valid answer | Cost |", "|" + " --- |" * 6]
    for label, mine in (
        ("First plans of the real runs", [a for a in answers if a.kind == "first plan"]),
        ("Written plans that cover everything", [a for a in answers if a.kind != "first plan"]),
        ("**Total**", answers),
    ):
        pairs = [(e, v.outcome) for a in mine for e, v in zip(a.expected, a.verdicts)]
        failed = sum(got == NO_ANSWER for _, got in pairs)
        right = sum(expected == got for expected, got in pairs)
        rows.append(f"| {label} | {len(pairs)} | {right} | {len(pairs) - right - failed} | {failed} "
                    f"| ${sum(a.judged.cost_usd for a in mine):.2f} |")
    return "\n".join(rows)


def render_judge(answers: list[JudgeTest], head: str, expected: int, repeat: int) -> str:
    wrong = [
        f"- {a.case.name}, {a.kind}, repeat {a.repeat}: expected **{e}**, got **{v.outcome}**. {p.text}"
        + (f"\n  - Quote: {_spaces(v.quote)}" if v.quote else "") + (f"\n  - Rejected: {v.problem}" if v.problem else "")
        for a in answers for p, e, v in zip(a.case.points, a.expected, a.verdicts) if e != v.outcome
    ]
    return f"""# Test of the judge

{head}{unfinished(len(answers), expected, 'answers')}
{judge_summary(answers)}

## Wrong or without a valid answer

{chr(10).join(wrong) or '- none'}
"""


def unfinished(done: int, expected: int, what: str) -> str:
    return "" if done == expected else f"\n**Not finished:** {done} of {expected} {what}.\n"


def model_names(results: list[AgentResult], opts: dict) -> str:
    return ", ".join(sorted({name for r in results for name in (r.raw.get("modelUsage") or {})})) \
        or opts.get("model") or "unknown"


def header(results: list[AgentResult], cases: list[Case], version: dict, opts: dict, repeat: int) -> str:
    changes = " with uncommitted changes" if version["uncommitted_changes"] else ""
    return f"""- **Date:** {datetime.now():%Y-%m-%d %H:%M}
- **Factory:** {(version['commit'] or 'unknown')[:7]}{changes}
- **Models:** {model_names(results, opts)}
- **Planner's prompt:** {roles.prompt_hash('planner')}
- **Judge's prompt:** {roles.prompt_hash('judge')}
- **Cases:** {cases_hash(cases)}
- **Repeats:** {repeat}
"""


def as_data(answer: Planned | JudgeTest) -> dict:
    data = {
        "case": answer.case.name, "repeat": answer.repeat,
        "points": [{"point": p.text, "outcome": v.outcome, "quote": v.quote, "problem": v.problem}
                   for p, v in zip(answer.case.points, answer.verdicts)],
        "judge_cost_usd": answer.judged.cost_usd if answer.judged else 0.0,
    }
    if isinstance(answer, JudgeTest):
        return {**data, "kind": answer.kind, "expected": answer.expected}
    return {**data, "held_out": answer.case.held_out, "plan": answer.result.structured, "text": answer.result.text,
            "failed": answer.plan is None,
            "plan_cost_usd": answer.result.cost_usd, "duration_s": answer.result.duration_s}


def ask_all(jobs: list[Callable[[], Planned | JudgeTest]], save: Callable[[list], None],
            show_answers: bool = True) -> list:
    """Run the jobs at the same time, and save after each one: it is paid for."""
    answers: list = []
    with ThreadPoolExecutor(PARALLEL_REVIEWS) as pool:
        for done in as_completed([pool.submit(job) for job in jobs]):
            answer = done.result()
            answers.append(answer)
            answers.sort(key=lambda a: (a.case.name, getattr(a, "kind", ""), a.repeat))
            what = "no plan" if isinstance(answer, Planned) and not answer.plan else (
                show_answers and ", ".join(v.outcome for v in answer.verdicts) or "planned")
            print(f"[{getattr(answer, 'kind', 'planner')}] {answer.case.name} #{answer.repeat}: {what}", flush=True)
            save(answers)
    return answers


def evaluate(repo: Path, runs: Path, opts: dict, repeat: int = REPEAT, judge_only: bool = False,
             check_only: bool = False, cases: Path = CASES) -> int:
    with ExitStack() as copies:
        # All cases before the first agent, which costs money.
        items = [(case, copies.enter_context(prepared(case, repo))) for case in load_cases(cases)]
        if check_only:
            print(f"All {len(items)} cases can be used. No agent was started.")
            return 0

        repeats = range(1, repeat + 1)
        if judge_only:
            jobs = [lambda c=case, k=kind, n=n: judge_known_plan(c, k, n, opts)
                    for case, _ in items if case.points for kind in ("first plan", "written plan") for n in repeats]
        else:
            jobs = [lambda c=case, f=folder, n=n: plan_case(c, f, n, opts) for case, folder in items for n in repeats]
        version = workspace.code_version(repo)
        run_dir = runs / f"eval_{'judge' if judge_only else 'planner'}_{datetime.now():%Y%m%d-%H%M%S}"
        run_dir.mkdir(parents=True)
        render = render_judge if judge_only else render_planner

        def save(answers: list) -> None:
            results = [r for a in answers for r in (getattr(a, "result", None), a.judged) if r]
            head = header(results, [case for case, _ in items], version, opts, repeat)
            (run_dir / "report.md").write_text(security.redact(render(answers, head, len(jobs), repeat)))
            (run_dir / "answers.json").write_text(json.dumps(security.redact([as_data(a) for a in answers]), indent=2))

        answers = ask_all(jobs, save)
    print(f"\n{judge_summary(answers) if judge_only else planner_summary(answers, repeat)}\n\n"
          f"Report: {pipeline.rel(run_dir / 'report.md')}")
    failed = any(v.outcome == NO_ANSWER for a in answers for v in a.verdicts)
    return 1 if failed or any(isinstance(a, Planned) and not a.plan for a in answers) else 0
