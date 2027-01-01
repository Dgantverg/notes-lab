"""Propose a better prompt for the Planner, and measure whether it is better.

The Improver, an agent without tools, reads what past plans missed and writes a few
general rules. Python adds them to the Planner's prompt and measures this candidate
against a saved baseline: first on the cases the rules were written from, then on the
held-out cases, which the Improver never sees.

Nothing outside `factory/runs/` changes. A person reads the diff and applies it.
"""

from __future__ import annotations

import difflib
import json
import re
import textwrap
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import evaluate_planner as ep
from . import roles, security
from . import run as pipeline
from .agents import AgentResult
from .evaluate import CaseError
from .evaluate_planner import ASKED, CASES, COVERED, NO_ANSWER, REPEAT, Case, Planned, Verdict
from .schemas import PLAN_SCHEMA

PROMPT = "factory/prompts/planner.md"
MAX_RULES = 4
MAX_ADDED = 1500  # characters, more than half of today's prompt: a long list of rules is not followed
MIN_CASES = 2  # a rule from one case only repeats its answer
MAX_MORE_QUESTIONS = 2  # per plan

BETTER, NOT_BETTER = "better", "not better"
ONLY_EXAMPLES, NOT_MEASURABLE = "only better on its own examples", "not measurable"


@dataclass(frozen=True)
class Rule:
    text: str
    points: tuple[int, ...]  # numbers in the list the Improver got
    why: str
    problem: str = ""  # why Python rejected it


@dataclass(frozen=True)
class Baseline:
    folder: Path
    models: set[str]
    answers: list[Planned]


@dataclass
class Attempt:
    """One proposal and everything measured about it."""

    baseline: Baseline
    examples: list[Case]
    template: str
    proposal: AgentResult | None = None
    rules: list[Rule] = field(default_factory=list)
    candidate: str = ""
    improvement: list[Planned] = field(default_factory=list)
    held_out: list[Planned] = field(default_factory=list)
    verdict: str = ""
    reasons: list[str] = field(default_factory=list)


# --- the baseline -----------------------------------------------------------------


def usable(answers: list[Planned], cases: list[Case]) -> bool:
    """Every case was planned in every repeat, and every point has a valid answer."""
    expected = sorted((c.name, n) for c in cases for n in range(1, REPEAT + 1))
    return sorted((a.case.name, a.repeat) for a in answers) == expected and not failures(answers)


def failures(answers: list[Planned]) -> int:
    return sum(
        not a.plan or len(a.verdicts) != len(a.case.points) or any(v.outcome == NO_ANSWER for v in a.verdicts)
        for a in answers
    )


def saved_answers(data: list[dict], cases: list[Case]) -> list[Planned]:
    by_name = {c.name: c for c in cases}
    return [
        Planned(
            by_name[item["case"]], item["repeat"],
            AgentResult("planner", item["text"], item["plan"], is_error=item.get("failed", False),
                        cost_usd=item["plan_cost_usd"]),
            AgentResult("judge", "", cost_usd=item["judge_cost_usd"]),
            [Verdict(p["outcome"], p["quote"], p["problem"]) for p in item["points"]],
        )
        for item in data
    ]


def find_baseline(runs: Path, cases: list[Case], model: str | None) -> Baseline:
    """The newest complete report that asked the same. Anything else cannot be compared."""
    wanted = {
        "Planner's prompt": roles.prompt_hash("planner"), "Judge's prompt": roles.prompt_hash("judge"),
        "Cases": ep.cases_hash(cases), "Repeats": str(REPEAT),
    }
    others: set[str] = set()
    for folder in sorted(runs.glob("eval_planner_*"), reverse=True):
        try:
            head = (folder / "report.md").read_text().partition("\n| ")[0]  # plans further down may look the same
            data = json.loads((folder / "answers.json").read_text())
        except (OSError, json.JSONDecodeError):
            continue  # a stopped run
        facts = dict(re.findall(r"^- \*\*(.+?):\*\* (.+)$", head, re.MULTILINE))
        if any(facts.get(name) != value for name, value in wanted.items()):
            continue
        models = set(facts.get("Models", "").split(", "))
        answers = saved_answers(data, cases)
        if not usable(answers, cases):
            continue
        if not model or model in models:
            return Baseline(folder, models, answers)
        others |= models
    if others:  # a short name such as "opus" is not in a report
        raise CaseError(f"The baselines used {', '.join(sorted(others))}, not {model}. Give --model that full name, "
                        "or make a baseline with another model first.")
    raise CaseError(
        "There is no complete baseline with this Planner's prompt, judge's prompt, "
        f"{f'model ({model}), ' if model else ''}these cases and {REPEAT} repeats. "
        f"Make one with the same options: {pipeline.COMMAND}{f' --model {model}' if model else ''} eval planner"
    )


# --- the proposal -------------------------------------------------------------------


def numbered_points(examples: list[Case]) -> list[tuple[Case, int]]:
    """The points the Improver gets, in order: (case, index in the case). Never from a held-out case."""
    if any(c.held_out for c in examples):
        raise ValueError("a held-out case must not reach the Improver")
    return [(case, index) for case in examples for index in range(len(case.points))]


def answers_for(answers: list[Planned], case: Case, index: int) -> list[Verdict]:
    return [a.verdicts[index] for a in answers if a.case.name == case.name and a.verdicts]


def describe_points(examples: list[Case], baseline: Baseline) -> str:
    lines = []
    for number, (case, index) in enumerate(numbered_points(examples), 1):
        lines.append(f"{number}. ({case.name}) {case.points[index].text}")
        for v in answers_for(baseline.answers, case, index):
            quote = f": {json.dumps(ep._spaces(v.quote), ensure_ascii=False)}" if v.quote else ""
            lines.append(f"   - {v.outcome}{quote}")
    return "\n".join(lines)


# What looks like a name from code: before a bracket, a path, a file, camelCase or snake_case.
CODE_NAME = re.compile(
    r"([A-Za-z_$][\w$.]*)\(|([\w.@-]+(?:/[\w.@-]+)+)|([\w.@-]*\.[a-z]{2,8}\b)"
    r"|(\b[A-Za-z]+[a-z0-9][A-Z]\w*)|(\b[A-Za-z0-9]+_\w+)"
)
FILE_PATH = re.compile(r"[\w.@-]+(?:/[\w.@-]+)*\.[a-z]{2,8}\b")


def code_names(text: str) -> list[str]:
    """Everything in backticks, and every name that looks like code, in backticks or not."""
    found = [next(filter(None, groups)).strip(".") for groups in CODE_NAME.findall(text.replace("`", " "))]
    return [name for name in [*(quoted.strip() for quoted in re.findall(r"`([^`]+)`", text)), *found] if name]


def case_text(cases: list[Case]) -> str:
    return "\n".join(text for c in cases for text in
                     (c.ticket, *(p.text for p in c.points), *ep._texts([c.first_plan, c.covering_plan])))


def rule_problem(text: str, points: list[int], numbered: list[tuple[Case, int]], known: str, template: str) -> str:
    """Why this rule cannot be used, or an empty text. `known` is all text of the cases."""
    if not text:
        return "it is empty"
    if "{" in text or "}" in text:
        return "it has curly brackets, which the prompt uses for its placeholders"
    if any(not 1 <= n <= len(numbered) for n in points):
        return "it names a point that does not exist"
    if len({numbered[n - 1][0].name for n in points}) < MIN_CASES:
        return f"it is based on fewer than {MIN_CASES} cases"
    if re.search(r"\bNL-\d+", text, re.IGNORECASE):
        return "it names a ticket"
    # Not the filled-in prompt: its description of the code names files, which are also in the cases.
    paths = "\n".join(FILE_PATH.findall(known))
    allowed = template + " ".join(PLAN_SCHEMA["required"])
    for name in code_names(text):
        whole = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
        # "login/logout" is no path, so a name with a slash must be part of a file's path.
        if whole.search(paths if "/" in name else known) and not whole.search(allowed):
            return f"it names `{name}`, which is from a case"
    return ""


def check_rules(raw: list[dict], template: str, examples: list[Case], cases: list[Case]) -> list[Rule]:
    """All proposed rules, each with the reason if it is rejected."""
    numbered, known = numbered_points(examples), case_text(cases)
    checked: list[Rule] = []
    for item in raw:
        text = ep._spaces(item["text"])
        problem = rule_problem(text, item["points"], numbered, known, template)
        accepted = [r.text for r in checked if not r.problem]
        if not problem and len(accepted) == MAX_RULES:
            problem = f"there are already {MAX_RULES} rules"
        if not problem and len(add_rules(template, [*accepted, text])) - len(template) > MAX_ADDED:
            problem = f"the added text would be longer than {MAX_ADDED} characters"
        checked.append(Rule(text, tuple(item["points"]), ep._spaces(item["why"]), problem))
    return checked


def add_rules(template: str, rules: list[str]) -> str:
    """The prompt with the rules at the end of its numbered list. No existing character changes."""
    items = list(re.finditer(r"^(\d+)\. .*\n(?:   .*\n)*", template, re.MULTILINE))
    if not items:
        raise CaseError(f"{PROMPT} has no numbered list to add rules to")
    end, last = items[-1].end(), int(items[-1][1])
    added = "".join(
        textwrap.fill(rule, 80, initial_indent=f"{number}. ", subsequent_indent="   ",
                      break_long_words=False, break_on_hyphens=False) + "\n"
        for number, rule in enumerate(rules, last + 1)
    )
    return template[:end] + added + template[end:]


def prompt_diff(old: str, new: str) -> str:
    return "".join(difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True), f"a/{PROMPT}", f"b/{PROMPT}"
    ))


# --- the verdict --------------------------------------------------------------------


def covered_per_repeat(answers: list[Planned]) -> list[int]:
    return [sum(ep.count(a.verdicts, COVERED) for a in answers if a.repeat == n) for n in range(1, REPEAT + 1)]


def questions(answers: list[Planned]) -> int:
    return sum(len(a.plan["open_questions"]) for a in answers if a.plan)


def improvement_problems(before: list[Planned], after: list[Planned]) -> list[str]:
    """Why the candidate is not better on the cases that are not held out."""
    problems = []
    best, worst = max(covered_per_repeat(before)), min(covered_per_repeat(after))
    if worst <= best:
        problems.append(f"its worst repeat covers {worst} points, and the best repeat of the baseline {best}")
    if any(a.plan["ambiguity"] == "blocking" for a in after if not a.case.points):
        problems.append("a plan for the control is now `blocking`")
    if questions(after) - questions(before) > MAX_MORE_QUESTIONS * len(after):
        problems.append(f"plans ask more than {MAX_MORE_QUESTIONS} questions more on average")
    return problems


def models_used(answers: list[Planned]) -> set[str]:
    return {name for a in answers for r in (a.result, a.judged) if r for name in (r.raw.get("modelUsage") or {})}


def measurement_problems(answers: list[Planned], baseline: Baseline) -> list[str]:
    failed, other = failures(answers), models_used(answers) - baseline.models
    return ([f"{failed} plans or their judgements failed"] if failed else []) + (
        [other_model(other, baseline)] if other else [])


def other_model(other: set[str], baseline: Baseline) -> str:
    return (f"the model is {', '.join(sorted(other))}, and the baseline used {', '.join(sorted(baseline.models))}. "
            "Choose the same one with --model, or make a new baseline")


# --- the report ---------------------------------------------------------------------


def point_changes(attempt: Attempt) -> str:
    """Each improvement point before and after, the ones that got worse first."""
    changes = []
    for case, index in numbered_points(attempt.examples):
        old, new = (answers_for(a, case, index) for a in (attempt.baseline.answers, attempt.improvement))
        changes.append((ep.count(new, COVERED) - ep.count(old, COVERED), case, index, old, new))
    changes.sort(key=lambda change: change[0])
    rows = ["| Case | Point | Covered before | Covered after | |", "| --- | --- | --- | --- | --- |"]
    quotes = []
    for difference, case, index, old, new in changes:
        text = case.points[index].text
        label = "**worse**" if difference < 0 else "better" if difference else ""
        rows.append(f"| {case.name} | {text} | {ep.count(old, COVERED)} of {len(old)} "
                    f"| {ep.count(new, COVERED)} of {len(new)} | {label} |")
        found = [f"  - {when}, {v.outcome}: {ep._spaces(v.quote)}" for when, items in (("before", old), ("after", new))
                 for v in items if v.outcome in (COVERED, ASKED)]
        if found:
            quotes.append(f"- {case.name}: {text}\n" + "\n".join(found))
    return "\n".join(rows) + "\n\n### The judge's quotes\n\n" + ("\n".join(quotes) or "- none")


def conditions(before: list[Planned], after: list[Planned]) -> str:
    def control(answers: list[Planned]) -> str:
        mine = [a.plan for a in answers if a.plan and not a.case.points]
        return f"{sum(p['ambiguity'] == 'blocking' for p in mine)} of {len(mine)}"

    def average(answers: list[Planned]) -> str:
        plans = sum(bool(a.plan) for a in answers)
        return f"{questions(answers) / plans:.1f}" if plans else "–"

    def spread(answers: list[Planned]) -> str:
        return ", ".join(map(str, covered_per_repeat(answers)))

    return "\n".join([
        "| | Baseline | Candidate | Needed |", "| --- | --- | --- | --- |",
        f"| Points covered per repeat | {spread(before)} | {spread(after)} | worst repeat above {max(covered_per_repeat(before))} |",
        f"| Control plans that are `blocking` | {control(before)} | {control(after)} | 0 |",
        f"| Open questions per plan | {average(before)} | {average(after)} | at most {MAX_MORE_QUESTIONS} more |",
    ])


def cost_table(attempt: Attempt) -> tuple[str, float]:
    parts = [("Proposal", [attempt.proposal])] + [
        (name, [r for a in answers for r in (a.result, a.judged)])
        for name, answers in (("Improvement cases and control", attempt.improvement), ("Held-out cases", attempt.held_out))
    ]
    costs = [(name, sum(r.cost_usd for r in results if r)) for name, results in parts]
    total = sum(cost for _, cost in costs)
    rows = [f"| {name} | ${cost:.2f} |" for name, cost in (*costs, ("**Total**", total))]
    return "\n".join(["| Cost | |", "| --- | --- |", *rows]), total


def split(answers: list[Planned], held_out: bool) -> list[Planned]:
    return [a for a in answers if a.case.held_out == held_out]


def held_out_totals(attempt: Attempt) -> dict:
    before = split(attempt.baseline.answers, True)
    return {
        "answers": sum(len(a.verdicts) for a in before),
        "covered_before": sum(covered_per_repeat(before)),
        "covered_after": sum(covered_per_repeat(attempt.held_out)),
        "plans": len(attempt.held_out),
        "failed": failures(attempt.held_out),
    }


def render(attempt: Attempt) -> str:
    numbered = numbered_points(attempt.examples)
    rules = []
    for rule in attempt.rules:
        sources = ", ".join(f"{numbered[n - 1][0].name} point {numbered[n - 1][1] + 1}" if 1 <= n <= len(numbered)
                            else f"unknown point {n}" for n in rule.points)
        rules.append(f"- {'**Rejected**, ' + rule.problem + ': ' if rule.problem else ''}{rule.text}\n"
                     f"  - Based on: {sources or 'nothing'}\n  - Why: {rule.why}")
    parts = [
        "# Proposal for the Planner's prompt",
        f"**Verdict: {attempt.verdict or 'not finished'}**" + "".join(f"\n- {reason}" for reason in attempt.reasons),
        "\n".join([
            f"- **Baseline:** {pipeline.rel(attempt.baseline.folder)}",
            f"- **Models:** {', '.join(sorted(attempt.baseline.models))}",
            f"- **Planner's prompt:** {roles.prompt_hash('planner', attempt.template)}, "
            f"candidate {roles.prompt_hash('planner', attempt.candidate) if attempt.candidate else 'none'}",
            f"- **Judge's prompt:** {roles.prompt_hash('judge')}",
        ]),
        "Nothing was changed. If you agree with the rules and the quotes, apply `planner.diff` yourself.",
        "## Rules\n\n" + ("\n".join(rules) or "- none"),
    ]
    if attempt.improvement:
        parts += ["## Improvement cases and control", conditions(split(attempt.baseline.answers, False), attempt.improvement),
                  point_changes(attempt)]
    if attempt.held_out:
        totals = held_out_totals(attempt)
        failed = f" ({totals['failed']} plans or their judgements failed)" if totals["failed"] else ""
        parts += ["## Held-out cases",
                  f"Covered: {totals['covered_before']} of {totals['answers']} before, {totals['covered_after']} of "
                  f"{totals['answers']} after{failed}. "
                  "Only totals are shown, so that nobody writes the next rule from these cases."]
    return "\n\n".join([*parts, "## Cost", cost_table(attempt)[0]]) + "\n"


def save(run_dir: Path, attempt: Attempt) -> None:
    rules = [{"text": r.text, "points": list(r.points), "why": r.why, "rejected": r.problem} for r in attempt.rules]
    data = {"improvement": [ep.as_data(a) for a in attempt.improvement],
            "held_out": held_out_totals(attempt) if attempt.held_out else None}
    for name, content in (("rules.json", rules), ("answers.json", data)):
        (run_dir / name).write_text(json.dumps(security.redact(content), indent=2, ensure_ascii=False) + "\n")
    diff = prompt_diff(attempt.template, attempt.candidate) if attempt.candidate else ""
    (run_dir / "planner.diff").write_text(security.redact(diff))
    (run_dir / "report.md").write_text(security.redact(render(attempt)))


# --- the command --------------------------------------------------------------------


def propose(attempt: Attempt, cases: list[Case], opts: dict) -> list[str]:
    """Ask for rules and build the candidate. Returns why there is nothing to measure."""
    attempt.proposal = roles.improve(describe_points(attempt.examples, attempt.baseline), MAX_RULES, MAX_ADDED, **opts)
    raw = (attempt.proposal.structured or {}).get("rules", [])
    complete = all({"text", "points", "why"} <= rule.keys() for rule in raw)  # another model server may leave parts out
    if attempt.proposal.is_error or not attempt.proposal.structured or not complete:
        return [f"the Improver failed: {attempt.proposal.text[:200]}"]
    attempt.rules = check_rules(raw, attempt.template, attempt.examples, cases)
    accepted = [r.text for r in attempt.rules if not r.problem]
    if not accepted:
        return ["there is no rule to measure"]
    attempt.candidate = add_rules(attempt.template, accepted)
    other = set(attempt.proposal.raw.get("modelUsage") or {}) - attempt.baseline.models
    return [other_model(other, attempt.baseline)] if other else []  # before the expensive part


def improve(repo: Path, runs: Path, opts: dict, cases_folder: Path = CASES) -> int:
    cases = ep.load_cases(cases_folder)
    baseline = find_baseline(runs, cases, opts.get("model"))
    template = (roles.PROMPTS / "planner.md").read_text()
    add_rules(template, [])  # stops now if the prompt has no place for rules
    attempt = Attempt(baseline, [c for c in cases if c.points and not c.held_out], template)

    with ExitStack() as copies:
        # All cases before the first agent, which costs money.
        folders = {c.name: copies.enter_context(ep.prepared(c, repo)) for c in cases}
        run_dir = runs / f"improve_{datetime.now():%Y%m%d-%H%M%S}"
        run_dir.mkdir(parents=True)

        def measure(held_out: bool) -> list[Planned]:
            def store(answers: list) -> None:
                setattr(attempt, "held_out" if held_out else "improvement", list(answers))
                save(run_dir, attempt)

            jobs = [lambda c=case, n=n: ep.plan_case(c, folders[c.name], n, opts, attempt.candidate)
                    for case in cases if case.held_out == held_out for n in range(1, REPEAT + 1)]
            return ep.ask_all(jobs, store, show_answers=not held_out)

        def decide() -> tuple[str, list[str]]:
            print("[improver] writing rules ...", flush=True)
            problems = propose(attempt, cases, opts)
            save(run_dir, attempt)
            if problems:
                return NOT_MEASURABLE, problems
            print(f"[improver] {sum(not r.problem for r in attempt.rules)} of {len(attempt.rules)} rules can be used")
            answers = measure(held_out=False)
            if problems := measurement_problems(answers, baseline):
                return NOT_MEASURABLE, problems
            if problems := improvement_problems(split(baseline.answers, False), answers):
                return NOT_BETTER, problems
            print("[improver] better on its examples; now the held-out cases", flush=True)
            if problems := measurement_problems(measure(held_out=True), baseline):
                return NOT_MEASURABLE, problems
            totals = held_out_totals(attempt)
            if totals["covered_after"] < totals["covered_before"]:
                return ONLY_EXAMPLES, ["it covers fewer points of the held-out cases than the baseline"]
            return BETTER, []

        attempt.verdict, attempt.reasons = decide()
        save(run_dir, attempt)
    print(f"\nVerdict: {attempt.verdict}" + "".join(f"\n- {security.redact(r)}" for r in attempt.reasons)
          + f"\nCost: ${cost_table(attempt)[1]:.2f}\nReport: {pipeline.rel(run_dir / 'report.md')}")
    return 1 if attempt.verdict == NOT_MEASURABLE else 0
