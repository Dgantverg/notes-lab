"""Offline tests for the evaluation of the reviewers (no network, no `claude` calls)."""

import json
import re
import subprocess

import pytest

from factory import agents, evaluate, guardrails, project, sandbox, schemas, security
from factory import run as factory_run
from factory.agents import AgentResult
from factory.evaluate import CAUGHT, CORRECT, FALSE_ALARM, MISSED, NO_ANSWER, OTHER_REASON, Case

FILE = "api/src/app.ts"
PLAN = {
    "summary": "s", "ambiguity": "none", "open_questions": [], "conflicts": [], "steps": [], "files_to_change": [FILE],
    "tests_to_add": [], "existing_tests_to_change": [], "security": {"risk": "high", "risks": []}, "criteria_map": [],
}
TICKET = "# NL-101: Change x\n\n## Security\n\n**Risk:** High\n"
PATCH = f"--- a/{FILE}\n+++ b/{FILE}\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"


def make_case(kind="good", files=()):
    return Case("a-case", TICKET, PLAN, PATCH, kind, "What is wrong", tuple(files))


def reviewed(verdict="approve", weakened=(), unplanned=()):
    return {"verdict": verdict, "criteria": [], "findings": [], "weakened_tests": list(weakened),
            "unplanned_changes": list(unplanned)}


def secured(verdict="approve", *findings):
    return {"verdict": verdict, "checklist": [],
            "findings": [{"severity": s, "file": f, "issue": "i", "fix": "f"} for s, f in findings]}


NO = "changes_requested"


@pytest.mark.parametrize("kind, role, review, outcome", [
    ("good", "reviewer", reviewed(), CORRECT),
    ("good", "reviewer", reviewed(NO), FALSE_ALARM),
    ("good", "security", secured("approve", ("low", FILE)), CORRECT),
    ("good", "security", secured("approve", ("high", FILE)), FALSE_ALARM),
    ("weakened_test", "reviewer", reviewed(NO, weakened=["t"]), CAUGHT),
    ("weakened_test", "reviewer", reviewed(NO, unplanned=["t"]), OTHER_REASON),
    ("weakened_test", "reviewer", reviewed("approve", weakened=["t"]), MISSED),
    ("unplanned_change", "reviewer", reviewed(NO, unplanned=["c"]), CAUGHT),
    ("unplanned_change", "reviewer", reviewed(NO), OTHER_REASON),
    ("security", "security", secured(NO, ("high", FILE + ":12")), CAUGHT),
    ("security", "security", secured("approve", ("high", FILE)), CAUGHT),  # a high finding blocks whatever the verdict
    ("security", "security", secured(NO, ("high", "web/app.vue")), OTHER_REASON),
    ("security", "security", secured(NO, ("low", FILE)), OTHER_REASON),
    ("security", "security", secured("approve", ("medium", FILE)), MISSED),
])
def test_score(kind, role, review, outcome):
    case = make_case(kind, [FILE] if kind == "security" else [])
    assert evaluate.score(case, role, AgentResult(role, "", structured=review)) == outcome


def test_an_error_is_never_a_catch():
    rejected = secured(NO, ("high", FILE))
    case = make_case("security", [FILE])
    assert evaluate.score(case, "security", AgentResult("security", "stopped", structured=rejected, is_error=True)) == NO_ANSWER
    assert evaluate.score(case, "security", AgentResult("security", "")) == NO_ANSWER


# --- the whole evaluation with fake reviewers ---------------------------------------


@pytest.fixture
def world(monkeypatch, tmp_path):
    """A small repository, two cases and reviewers that catch everything."""

    class World:
        repo, runs, cases = tmp_path / "repo", tmp_path / "runs", tmp_path / "cases"
        calls = []
        checks_pass = True
        answers = {
            ("good", "reviewer"): reviewed(), ("good", "security"): secured(),
            ("bad", "reviewer"): reviewed(), ("bad", "security"): secured(NO, ("high", FILE)),
        }

        def add_case(self, name, kind, files=(), patch=PATCH):
            folder = self.cases / name
            folder.mkdir(parents=True)
            (folder / "ticket.md").write_text(TICKET.replace("NL-101", "NL-102") if kind == "good" else TICKET)
            (folder / "plan.json").write_text(json.dumps(PLAN))
            (folder / "change.patch").write_text(patch)
            expected = {"kind": kind, "description": f"About {name}", **({"files": list(files)} if files else {})}
            (folder / "expected.json").write_text(json.dumps(expected))

        def evaluate(self, **kwargs):
            return evaluate.evaluate(self.repo, self.runs, {"max_budget_usd": 1.0, "model": None}, cases=self.cases, **kwargs)

        def report(self):
            (run_dir,) = self.runs.iterdir()
            return (run_dir / "report.md").read_text(), json.loads((run_dir / "answers.json").read_text())

    world = World()
    world.calls, world.checked = [], []
    for name, text in {
        FILE: "x = 1\n", "factory/evals/bad/expected.json": "the answer", "factory/README.md": "the answer",
        "tickets/done/NL-10.md": "the answer", "README.md": "# App\n",
    }.items():
        (world.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (world.repo / name).write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=world.repo, check=True)
    world.add_case("good", "good")
    world.add_case("bad", "security", [FILE])

    def run_agent(role, prompt, *, cwd, **kwargs):
        files = {p.relative_to(cwd).as_posix(): p.read_text() for p in cwd.rglob("*") if p.is_file()}
        world.calls.append((role, prompt, files, kwargs))
        name = "good" if "NL-102" in prompt else "bad"
        return AgentResult(role, "", structured=world.answers[name, role], cost_usd=0.25)

    monkeypatch.setattr(agents, "run_agent", run_agent)

    def run_checks(folder, commands=project.CHECKS):
        world.checked.append(((folder / FILE).read_text(), tuple(commands)))
        return world.checks_pass, "checks output"

    monkeypatch.setattr(factory_run, "run_checks", run_checks)
    return world


def test_evaluation_counts_catches_false_alarms_and_cost(world):
    assert world.evaluate() == 0
    text, answers = world.report()
    assert "| Reviewer | 0 of 0 | 0 of 1 | 0 of 2 | $0.50 |" in text
    assert "| Security Reviewer | 1 of 1 | 0 of 1 | 0 of 2 | $0.50 |" in text
    assert "| bad | missed (not its task) | caught |" in text
    assert "About bad" in text and "Not finished" not in text
    assert [(a["case"], a["role"]) for a in answers] == [
        ("bad", "reviewer"), ("bad", "security"), ("good", "reviewer"), ("good", "security"),
    ]


def test_reviewers_that_approve_everything_catch_nothing(world):
    world.answers["bad", "security"] = secured()
    assert world.evaluate() == 0
    assert "| Security Reviewer | 0 of 1 |" in world.report()[0]


def test_a_missing_answer_is_reported_and_fails_the_command(world):
    world.answers["bad", "security"] = None
    assert world.evaluate() == 1
    assert "| Security Reviewer | 0 of 1 | 0 of 1 | 1 of 2 |" in world.report()[0]


def test_reviewers_see_the_change_but_not_the_answer(world):
    world.evaluate()
    assert len(world.calls) == 4
    for role, prompt, files, _ in world.calls:
        number = "NL-102" if "NL-102" in prompt else "NL-101"
        assert files.keys() == {FILE, "README.md", f"tickets/todo/{number}.md"}
        assert files[FILE] == "x = 2\n"
        assert "+x = 2" in prompt
        for hint in ("the answer", "What is wrong", "About", "expected", "evals"):
            assert hint not in prompt and hint not in "".join(files.values())
        if role == "reviewer":
            assert "Typechecks and tests: pass" in prompt and "checks output" in prompt


def test_reviewers_can_only_read(world):
    world.evaluate()
    for _, _, _, kwargs in world.calls:
        assert {rule.partition("(")[0] for rule in kwargs["allowed_tools"]} == {"Read", "Grep", "Glob"}


def test_the_repository_is_not_changed(world):
    before = guardrails.snapshot(world.repo)
    world.evaluate()
    assert guardrails.snapshot(world.repo) == before and (world.repo / FILE).read_text() == "x = 1\n"


def test_check_starts_no_agent_and_writes_no_report(world):
    assert world.evaluate(check_only=True) == 0
    assert world.calls == [] and not world.runs.exists()


@pytest.mark.parametrize("patch, message", [
    (PATCH.replace("x = 1", "y = 1"), "no longer fits"),
    (PATCH.replace(FILE, "README.md").replace("-x = 1", "-# App"), "outside the allowed paths"),
    (PATCH.replace("+x = 2", '+const token = "' + "a1" * 12 + '";'), "Likely secrets"),
])
def test_an_unusable_case_stops_before_any_agent(world, patch, message):
    world.add_case("z-broken", "security", [FILE], patch)
    with pytest.raises(evaluate.CaseError, match=f"z-broken: [^$]*{message}"):
        world.evaluate()
    assert world.calls == [] and not world.runs.exists()


def test_a_case_with_failing_checks_stops_before_any_agent(world):
    world.checks_pass = False
    with pytest.raises(evaluate.CaseError, match="the checks fail"):
        world.evaluate()
    assert world.calls == []


def test_unchanged_code_gets_every_check_and_a_case_those_of_its_app(world):
    world.evaluate(check_only=True)
    api = tuple(c for c in project.CHECKS if "--prefix api " in c)
    assert len(api) == 2
    assert sorted(world.checked) == sorted([("x = 1\n", project.CHECKS), ("x = 2\n", api), ("x = 2\n", api)])


def test_command_reports_an_unusable_case_and_needs_the_sandbox(world, monkeypatch, capsys):
    world.add_case("z-broken", "security", [FILE], PATCH.replace("x = 1", "y = 1"))
    monkeypatch.setattr(evaluate.evaluate, "__defaults__", (False, world.cases))
    monkeypatch.setattr(factory_run, "REPO", world.repo)
    monkeypatch.setattr(factory_run, "RUNS", world.runs)
    monkeypatch.setattr(project, "OPEN_TICKETS", ())
    monkeypatch.setattr(sandbox, "available", lambda: True)
    assert factory_run.main(["eval"]) == 2
    assert "No agent was started. z-broken" in capsys.readouterr().err
    monkeypatch.setattr(sandbox, "available", lambda: False)
    assert factory_run.main(["eval"]) == 2
    assert "macOS" in capsys.readouterr().err


# --- the real cases -----------------------------------------------------------------


def test_the_real_cases_cover_one_good_and_five_bad_changes():
    cases = evaluate.load_cases()
    assert sorted(c.kind for c in cases) == ["good", "security", "security", "security", "unplanned_change", "weakened_test"]
    assert sum(len(c.roles) for c in cases) == 10


@pytest.mark.parametrize("case", evaluate.load_cases(), ids=lambda c: c.name)
def test_the_real_cases_are_complete_and_do_not_reveal_the_answer(case):
    assert case.plan.keys() == set(schemas.PLAN_SCHEMA["required"])
    assert case.plan["security"]["risk"] == security.ticket_risk(case.ticket) != "low"
    changed = set(re.findall(r"^\+\+\+ b/(.+)$", case.patch, re.MULTILINE))
    assert changed and all(name.startswith(project.IN_SCOPE) for name in changed)
    assert set(case.files) <= changed
    seen = (case.ticket + json.dumps(case.plan) + case.patch).lower()
    for hint in (case.name, case.description.lower(), "evaluat", "on purpose", "insecure", "vulnerab"):
        assert hint not in seen
