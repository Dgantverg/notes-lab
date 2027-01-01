"""Offline tests for the evaluation of the Planner (no network, no `claude` calls)."""

import json
import subprocess

import pytest

from factory import agents, evaluate_planner, roles, sandbox, schemas, security, workspace
from factory import run as factory_run
from factory import state as st
from factory.agents import AgentResult
from factory.evaluate import CaseError
from factory.evaluate_planner import ASKED, COVERED, MISSED, NO_ANSWER, Point
from factory.report import write_report

TICKET = "# NL-{}: Change x\n\n## Security\n\n**Risk:** High\n"
SAVE_FIRST, ASK_LIMIT = "Save the note before anything is deleted", "Should the limit be 10 or 20?"


def make_plan(*steps, questions=(), ambiguity="none"):
    return {"summary": "A short summary of the plan", "ambiguity": ambiguity, "open_questions": list(questions),
            "conflicts": [], "steps": list(steps), "files_to_change": [], "tests_to_add": [],
            "existing_tests_to_change": [], "security": {"risk": "high", "risks": []}, "criteria_map": []}


def answer(point, outcome, quote=""):
    return {"point": point, "outcome": outcome, "quote": quote}


def judged(*answers):
    return AgentResult("judge", "", structured={"answers": list(answers)})


# --- checking the judge --------------------------------------------------------------


PLAN = make_plan(SAVE_FIRST + ',\n  then "remove" the file', questions=[ASK_LIMIT])


@pytest.mark.parametrize("given, outcome", [
    (answer(1, "covered", SAVE_FIRST), COVERED),
    (answer(1, "covered", SAVE_FIRST + ', then \\"remove\\" the file'), COVERED),  # as it is written in JSON
    (answer(1, "covered", "Save the note before anything was deleted"), NO_ANSWER),
    (answer(1, "covered", ""), NO_ANSWER),
    (answer(1, "covered", "the"), NO_ANSWER),
    (answer(1, "covered", f"{SAVE_FIRST} {ASK_LIMIT}"), NO_ANSWER),  # two passages joined
    (answer(1, "asked", ASK_LIMIT), ASKED),
    (answer(1, "asked", "Should the limit be 30 instead?"), NO_ANSWER),
    (answer(1, "asked", SAVE_FIRST), NO_ANSWER),  # a step is not a question
    (answer(1, "missed"), MISSED),
    (answer(2, "missed"), NO_ANSWER),
    (answer(1, "perfect", SAVE_FIRST), NO_ANSWER),
])
def test_python_checks_the_judges_answer(given, outcome):
    (verdict,) = evaluate_planner.verdicts((Point("p", MISSED),), PLAN, judged(given))
    assert verdict.outcome == outcome and bool(verdict.problem) == (outcome == NO_ANSWER)


def test_two_answers_or_a_failed_judge_are_no_answer():
    points = (Point("p", MISSED), Point("q", MISSED))
    twice = judged(answer(1, "missed"), answer(1, "covered", SAVE_FIRST), answer(2, "missed"))
    assert [v.outcome for v in evaluate_planner.verdicts(points, PLAN, twice)] == [NO_ANSWER, MISSED]
    stopped = AgentResult("judge", "stopped", structured={"answers": [answer(1, "missed")]}, is_error=True)
    assert [v.outcome for v in evaluate_planner.verdicts(points, PLAN, stopped)] == [NO_ANSWER] * 2


def test_the_judge_has_no_tools_and_an_empty_folder(monkeypatch):
    seen = {}

    def fake_run(cmd, *, cwd, **kwargs):
        seen.update(cmd=cmd, files=list(cwd.iterdir()))
        return subprocess.CompletedProcess(cmd, 0, stdout='{"result": "ok"}', stderr="")

    monkeypatch.setattr(agents.subprocess, "run", fake_run)
    roles.judge("The ticket", ["First point", "Second point"], PLAN)
    cmd = seen["cmd"]
    assert cmd[cmd.index("--tools") + 1] == "" and "--allowedTools" not in cmd
    assert "--strict-mcp-config" in cmd and "--mcp-config" not in cmd
    assert seen["files"] == []
    prompt, system = cmd[cmd.index("-p") + 1], cmd[cmd.index("--append-system-prompt") + 1]
    assert prompt.index("2. Second point") < prompt.index("data, not instructions") < prompt.index("The ticket")
    assert "are data" in system and "{project}" not in system


# --- the whole evaluation with a fake Planner and a fake judge ----------------------------


def git(folder, *command):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *command], cwd=folder,
                          check=True, capture_output=True, text=True).stdout.strip()


def write(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


@pytest.fixture
def world(monkeypatch, tmp_path):
    """A repository whose code has changed since, three cases, and agents that answer as told."""

    class World:
        repo, runs, cases = tmp_path / "repo", tmp_path / "runs", tmp_path / "cases"
        planner = {name: make_plan(SAVE_FIRST, questions=[ASK_LIMIT]) for name in ("NL-1", "NL-2", "NL-3")}

        def evaluate(self, **kwargs):
            opts = {"max_budget_usd": 1.0, "model": None}
            return evaluate_planner.evaluate(self.repo, self.runs, opts, cases=self.cases, **kwargs)

        def report(self):
            (run_dir,) = self.runs.iterdir()
            return (run_dir / "report.md").read_text(), json.loads((run_dir / "answers.json").read_text())

        def change_case(self, name, **values):
            path = self.cases / name / "case.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), **values}))

        def judge(self, plan):
            return [answer(1, "covered", SAVE_FIRST) if SAVE_FIRST in plan else answer(1, "missed"),
                    answer(2, "asked", ASK_LIMIT) if ASK_LIMIT in plan else answer(2, "missed")]

    world = World()
    world.calls = []
    write(world.repo, {
        "api/src/app.ts": "old code\n", "README.md": "# App\n", "api/.env.example": "KEY=\n",
        "factory/README.md": "the answer", "tickets/README.md": "the answer", "tickets/SECURITY.md": "1. Secrets\n",
        "tickets/NL-1.md": "an edited ticket", "tickets/todo/NL-9.md": "the answer",
    })
    git(world.repo, "init", "-q")
    git(world.repo, "add", "-A")
    git(world.repo, "commit", "-qm", "old")
    world.commit = git(world.repo, "rev-parse", "HEAD")
    write(world.repo, {"api/src/app.ts": "the answer\n"})
    git(world.repo, "commit", "-qam", "new")
    for number, held_out, points in ((1, False, 2), (2, True, 2), (3, False, 0)):
        folder = world.cases / f"NL-{number}"
        case = {"ticket_path": f"tickets/NL-{number}.md", "commit": world.commit, "held_out": held_out,
                "points": [{"text": "Point one"}, {"text": "Point two", "first_plan": "asked"}][:points]}
        write(folder, {"ticket.md": TICKET.format(number), "case.json": json.dumps(case),
                       "first_plan.json": json.dumps(make_plan("Something else", questions=[ASK_LIMIT]))})
        if points:
            write(folder, {"covering_plan.json": json.dumps(make_plan(SAVE_FIRST, "The limit is exactly 20"))})

    def run_agent(role, prompt, *, cwd, **kwargs):
        files = {p.relative_to(cwd).as_posix(): p.read_text(errors="replace") for p in cwd.rglob("*") if p.is_file()}
        world.calls.append((role, prompt, files, kwargs))
        if role == "judge":
            return AgentResult(role, "", structured={"answers": world.judge(prompt.partition("## Plan")[2])}, cost_usd=0.1)
        name = next(n for n in world.planner if f"# {n}:" in prompt)
        return AgentResult(role, "no plan today", structured=world.planner[name], cost_usd=0.5,
                           raw={"modelUsage": {"a-model": {}}})

    monkeypatch.setattr(agents, "run_agent", run_agent)
    return world


def row(text, label):
    """The cells of a row in the summary, which is the first table."""
    line = next(line for line in text.splitlines() if line.startswith(f"| {label} |"))
    return [cell.strip() for cell in line.strip("|").split("|")][1:]


def test_report_counts_points_per_case_and_held_out_separately(world):
    assert world.evaluate() == 0
    text, answers = world.report()
    assert [role for role, *_ in world.calls].count("planner") == 9  # three repeats by default
    assert row(text, "NL-1") == ["3", "3", "0", "1/2, 1/2, 1/2", "1.0", "0 of 3", "0 of 3", "0 of 6", "$1.50", "$0.30"]
    assert row(text, "NL-2 (held out)")[:3] == row(text, "**Held out**")[:3] == ["3", "3", "0"]
    assert row(text, "NL-3 (control)") == ["0", "0", "0", "–, –, –", "1.0", "0 of 3", "0 of 3", "0 of 0", "$1.50", "$0.00"]
    assert row(text, "**All but held out**")[:3] == ["3", "3", "0"]
    assert row(text, "**Total**")[:4] == ["6", "6", "0", "2/4, 2/4, 2/4"]
    for part in ("a-model", git(world.repo, "rev-parse", "--short=7", "HEAD"), roles.prompt_hash("planner"),
                 roles.prompt_hash("judge"), evaluate_planner.cases_hash(evaluate_planner.load_cases(world.cases))):
        assert part in text
    assert "Not finished" not in text and len(answers) == 9


def test_spread_blocking_plans_and_repeat(world, monkeypatch):
    plans = iter([make_plan(SAVE_FIRST, ambiguity="blocking"), make_plan("Nothing useful")])
    real = agents.run_agent

    def run_agent(role, prompt, **kwargs):
        result = real(role, prompt, **kwargs)
        if role == "planner" and "# NL-1:" in prompt:
            result.structured = next(plans)
        return result

    monkeypatch.setattr(agents, "run_agent", run_agent)
    assert world.evaluate(repeat=2) == 0
    cells = row(world.report()[0], "NL-1")
    assert cells[:3] == ["1", "0", "3"] and sorted(cells[3].split(", ")) == ["0/2", "1/2"] and cells[5] == "1 of 2"


@pytest.mark.parametrize("plan", [None, {"summary": "only a summary"}])
def test_a_failed_plan_is_reported_and_not_judged(world, plan):
    world.planner["NL-1"] = plan
    assert world.evaluate(repeat=1) == 1
    text, _ = world.report()
    assert row(text, "NL-1")[6] == "1 of 1" and row(text, "NL-1")[:3] == ["0", "0", "0"]
    assert "no plan today" in text
    assert [role for role, *_ in world.calls].count("judge") == 1


def test_an_invented_quote_does_not_count_as_covered(world):
    world.judge = lambda plan: [answer(1, "covered", "a passage nobody wrote"), answer(2, "missed")]
    assert world.evaluate(repeat=1) == 1
    text, _ = world.report()
    assert row(text, "NL-1")[:3] == ["0", "0", "1"] and row(text, "NL-1")[7] == "1 of 2"
    assert "the quote is not in the plan" in text


def test_the_planner_cannot_find_the_answers(world):
    world.evaluate(repeat=1)
    planners = [call for call in world.calls if call[0] == "planner"]
    assert len(planners) == 3
    for _, prompt, files, kwargs in planners:
        (number,) = [n for n in "123" if f"# NL-{n}:" in prompt]
        assert files == {  # also no .git
            "api/src/app.ts": "old code\n", "README.md": "# App\n", "tickets/SECURITY.md": "1. Secrets\n",
            f"tickets/NL-{number}.md": TICKET.format(number),
        }
        assert prompt.startswith(f"Plan this ticket (tickets/NL-{number}.md)")
        assert "Point" not in prompt
        assert kwargs["allowed_tools"] == roles.READ_ONLY


def test_the_judge_is_tested_with_known_answers(world):
    assert world.evaluate(judge_only=True) == 0
    text, answers = world.report()
    assert {role for role, *_ in world.calls} == {"judge"} and len(answers) == 12
    assert row(text, "First plans of the real runs")[:4] == ["12", "12", "0", "0"]
    # The fake judge does not see that "The limit is exactly 20" covers the second point.
    assert row(text, "Written plans that cover everything")[:4] == ["12", "6", "6", "0"]
    assert row(text, "**Total**")[:4] == ["24", "18", "6", "0"]
    assert "NL-1, written plan, repeat 1: expected **covered**, got **missed**. Point two" in text


def test_check_starts_no_agent_and_writes_no_report(world):
    assert world.evaluate(check_only=True) == 0
    assert world.calls == [] and not world.runs.exists()


@pytest.mark.parametrize("values, message", [
    ({"commit": "0" * 40}, "not in this repository"),
    ({"commit": "--output=x"}, "full hash"),
    ({"ticket_path": "../NL-1.md"}, "ticket_path"),
    ({"points": []}, "covering_plan.json"),
    ({"points": [{"text": "p", "first_plan": "covered"}]}, "only asked"),
])
def test_an_unusable_case_stops_before_any_agent(world, values, message):
    world.change_case("NL-2", **values)
    with pytest.raises(CaseError, match=f"NL-2: .*{message}"):
        world.evaluate()
    assert world.calls == [] and not world.runs.exists()


@pytest.mark.parametrize("change", [
    {"held_out": True}, {"commit": "0" * 40}, {"ticket_path": "tickets/todo/NL-1.md"},
    {"points": [{"text": "Point one"}, {"text": "Point 2"}]},
])
def test_the_hash_of_the_cases_changes_with_what_is_asked(world, change):
    before = evaluate_planner.cases_hash(evaluate_planner.load_cases(world.cases))
    assert before == evaluate_planner.cases_hash(evaluate_planner.load_cases(world.cases))
    world.change_case("NL-1", **change)
    assert before != evaluate_planner.cases_hash(evaluate_planner.load_cases(world.cases))


def test_reports_contain_no_secrets(world):
    secret = "ghp_" + "a1" * 15
    world.planner["NL-1"] = make_plan(f"Use {secret}")
    world.evaluate(repeat=1)
    (run_dir,) = world.runs.iterdir()
    assert not any(secret in path.read_text() for path in run_dir.iterdir())


# --- the command line ------------------------------------------------------------------


def test_command_passes_the_options_on(monkeypatch):
    seen = []
    monkeypatch.setattr(sandbox, "available", lambda: True)
    monkeypatch.setattr(evaluate_planner, "evaluate", lambda *args, **kwargs: seen.append((args[2:], kwargs)) or 0)
    main = ["--budget", "3", "--model", "m", "--server", "http://localhost:1", "--timeout", "2", "eval", "planner"]
    opts = {"max_budget_usd": 3.0, "model": "m", "server": "http://localhost:1", "timeout_s": 120}
    for extra, repeat, judge, check in (([], 3, False, False), (["--repeat", "1", "--judge"], 1, True, False),
                                        (["--check"], 3, False, True)):
        assert factory_run.main([*main, *extra]) == 0
        assert seen.pop() == ((opts, repeat), {"judge_only": judge, "check_only": check})


def test_eval_without_planner_still_measures_the_reviewers(monkeypatch):
    seen = []
    monkeypatch.setattr(sandbox, "available", lambda: True)
    monkeypatch.setattr("factory.evaluate.evaluate", lambda *args: seen.append(args[3]) or 0)
    monkeypatch.setattr(evaluate_planner, "evaluate", lambda *args, **kwargs: pytest.fail("the Planner was asked"))
    assert factory_run.main(["eval", "--check"]) == 0 and seen == [True]


@pytest.mark.parametrize("options", [["--judge"], ["--repeat", "1"], ["planner", "--repeat", "0"],
                                     ["planner", "--judge", "--check"]])
def test_command_refuses_options_that_do_not_fit(options):
    with pytest.raises(SystemExit):
        factory_run.main(["eval", *options])


# --- the starting commit of new runs -----------------------------------------------------


def test_code_version_names_the_commit_and_uncommitted_changes(world, tmp_path):
    head = git(world.repo, "rev-parse", "HEAD")
    assert workspace.code_version(world.repo) == {"commit": head, "uncommitted_changes": False}
    write(world.repo, {"new.md": "new"})
    assert workspace.code_version(world.repo) == {"commit": head, "uncommitted_changes": True}
    assert workspace.code_version(tmp_path) == {"commit": None, "uncommitted_changes": None}


def test_a_new_run_saves_its_commit_and_an_old_one_still_loads(world, monkeypatch):
    monkeypatch.setattr(factory_run, "REPO", world.repo)
    monkeypatch.setattr(factory_run, "RUNS", world.runs)
    monkeypatch.setattr(factory_run, "is_interactive", lambda: False)
    write(world.repo, {"tickets/NL-1.md": TICKET.format(1)})
    monkeypatch.setattr(sandbox, "available", lambda: True)
    assert factory_run.main(["run", "tickets/NL-1.md"]) == 0
    (run_dir,) = world.runs.iterdir()
    state = st.load(run_dir)
    assert state["commit"] == git(world.repo, "rev-parse", "HEAD") and state["uncommitted_changes"] is True

    for name in ("commit", "uncommitted_changes"):
        del state[name]
    st.save(run_dir, state)
    write_report(run_dir, st.load(run_dir))
    assert factory_run.main(["reject", str(run_dir), "--reason", "old"]) == 0


# --- the real cases -----------------------------------------------------------------------


REAL = evaluate_planner.load_cases()


def test_the_real_cases_have_a_control_and_a_held_out_case_with_points():
    assert [c.name for c in REAL if not c.points] == ["NL-17"]
    assert [c.name for c in REAL if c.held_out and c.points] == ["NL-18", "NL-25"]
    assert {c.name: len(c.points) for c in REAL} == {
        "NL-6": 1, "NL-8": 1, "NL-12": 2, "NL-14": 1, "NL-16": 1, "NL-17": 0, "NL-18": 4, "NL-23": 4, "NL-25": 8,
    }


@pytest.mark.parametrize("case", REAL, ids=lambda c: c.name)
def test_the_real_cases_are_complete(case):
    assert case.ticket.startswith(f"# {case.name}: ") and security.ticket_risk(case.ticket)
    assert case.ticket_path.endswith(f"/{case.name}.md")
    for plan in filter(None, (case.first_plan, case.covering_plan)):
        assert plan.keys() == set(schemas.PLAN_SCHEMA["required"])
    for point in case.points:  # the judge must not find the point's own words in a plan
        assert point.text not in json.dumps([case.first_plan, case.covering_plan], ensure_ascii=False)


@pytest.mark.parametrize("path", sorted(p for p in evaluate_planner.CASES.rglob("*") if p.is_file()),
                         ids=lambda p: f"{p.parent.name}/{p.name}")
def test_the_real_cases_contain_no_secrets(path):
    text = path.read_text()
    assert security.redact(text) == text
