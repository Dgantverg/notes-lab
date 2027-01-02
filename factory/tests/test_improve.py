"""Offline tests for `improve planner` (no network, no `claude` calls)."""

import json
import shutil
import subprocess
import threading

import pytest

from factory import agents, evaluate_planner, improve, roles, sandbox
from factory import run as factory_run
from factory.agents import AgentResult
from factory.evaluate import CaseError

MODEL = "a-model"
DONE = "This passage of the plan does what point {} needs"
QUESTION = "Should the plan do what point {} needs?"
RULE = "Say what happens when a step fails halfway, and add a test for it."
HELD_OUT = "zebra"  # in every text of the held-out case, and nowhere else
CASES = {"NL-1": (False, 2), "NL-2": (False, 1), "NL-3": (True, 2), "NL-4": (False, 0)}


def make_plan(covered=0, questions=(), ambiguity="none", extra=""):
    return {"summary": f"A short summary {extra}", "ambiguity": ambiguity, "open_questions": list(questions),
            "conflicts": [], "steps": [DONE.format(n) for n in range(1, covered + 1)] + ["Call `saveNote` first"],
            "files_to_change": ["web/stores/notes.ts"], "tests_to_add": [], "existing_tests_to_change": [],
            "security": {"risk": "high", "risks": []}, "criteria_map": []}


def proposed(text=RULE, points=(1, 3), why="Nobody plans for it"):
    return {"text": text, "points": list(points), "why": why}


def git(folder, *command):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *command], cwd=folder,
                   check=True, capture_output=True)


def files_in(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts}


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Four small cases with a saved baseline, and agents that answer as told.

    `before` and `after` say how many points of a case each repeat covers, with the old and the new prompt.
    """

    class World:
        repo, runs, cases, prompts = (tmp_path / name for name in ("repo", "runs", "cases", "prompts"))
        before = {"NL-1": [1, 0, 0], "NL-2": [0, 0, 0], "NL-3": [1, 0, 0]}
        after = {"NL-1": [2, 2, 2], "NL-2": [1, 0, 1], "NL-3": [1, 1, 1]}
        rules = [proposed()]
        change = staticmethod(lambda name, new, plan: plan)  # changes a plan, or returns None for a failed one
        models = {}  # role: another model
        calls = []

        def improve(self, model=None):
            return improve.improve(self.repo, self.runs, {"max_budget_usd": 1.0, "model": model}, self.cases)

        def evaluate(self, **kwargs):
            opts = {"max_budget_usd": 1.0, "model": None}
            evaluate_planner.evaluate(self.repo, self.runs, opts, cases=self.cases, **kwargs)
            self.calls.clear()

        def result(self):
            (folder,) = self.runs.glob("improve_*")
            return {p.name: p.read_text() for p in folder.iterdir()}

        def asked(self, role):
            return [call for call in self.calls if call[0] == role]

    world = World()
    world.calls = []
    shutil.copytree(roles.PROMPTS, world.prompts)
    monkeypatch.setattr(roles, "PROMPTS", world.prompts)
    (world.repo / "tickets").mkdir(parents=True)
    (world.repo / "tickets/SECURITY.md").write_text("1. Secrets\n")
    git(world.repo, "init", "-q")
    git(world.repo, "add", "-A")
    git(world.repo, "commit", "-qm", "old")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=world.repo, capture_output=True, text=True).stdout.strip()
    for name, (held_out, points) in CASES.items():
        folder, extra = world.cases / name, HELD_OUT if held_out else ""
        folder.mkdir(parents=True)
        (folder / "ticket.md").write_text(f"# {name}: Change x {extra}\n")
        (folder / "case.json").write_text(json.dumps({
            "ticket_path": f"tickets/{name}.md", "commit": commit, "held_out": held_out,
            "points": [{"text": f"{name} needs thing {n} {extra}"} for n in range(1, points + 1)]}))
        (folder / "first_plan.json").write_text(json.dumps(make_plan(
            extra=f"{extra} onlyHeldOut login/logout" if held_out else "")))
        if points:
            (folder / "covering_plan.json").write_text(json.dumps(make_plan(points, extra=extra)))

    seen = {}

    def run_agent(role, prompt, *, system_prompt, **kwargs):
        world.calls.append((role, prompt, system_prompt, kwargs))
        raw = {"modelUsage": {world.models.get(role, MODEL): {}}}
        if role == "improver":
            return AgentResult(role, "no rules today", {"rules": world.rules} if world.rules is not None else None,
                               cost_usd=0.2, raw=raw)
        if role == "judge":
            plan = prompt.partition("## Plan")[2]
            points = prompt.partition("## Points\n")[2].partition("\n\n")[0].count("\n") + 1
            answers = [{"point": n, "outcome": "covered", "quote": DONE.format(n)} if DONE.format(n) in plan else
                       {"point": n, "outcome": "asked", "quote": QUESTION.format(n)} if QUESTION.format(n) in plan else
                       {"point": n, "outcome": "missed", "quote": ""} for n in range(1, points + 1)]
            return AgentResult(role, "", {"answers": answers}, cost_usd=0.1, raw=raw)
        name = next(n for n in CASES if f"# {n}:" in prompt)
        new = system_prompt != roles._prompt("planner")
        with world.lock:
            number = seen[name, new] = seen.get((name, new), -1) + 1
        covered = (world.after if new else world.before).get(name, [0] * 3)[number % 3]
        plan = world.change(name, new, make_plan(covered, extra=HELD_OUT if CASES[name][0] else ""))
        return AgentResult(role, "no plan today", plan, cost_usd=0.5, raw=raw)

    world.lock = threading.Lock()
    monkeypatch.setattr(agents, "run_agent", run_agent)
    # One at a time, so that repeat 1 gets the first answer.
    monkeypatch.setattr(evaluate_planner, "PARALLEL_REVIEWS", 1)
    return world


@pytest.fixture
def measured(world):
    world.evaluate()
    return world


# --- verdicts --------------------------------------------------------------------------


def test_a_better_prompt_is_measured_on_both_kinds_of_cases(measured):
    assert measured.improve() == 0
    saved = measured.result()
    assert "**Verdict: better**" in saved["report.md"]
    assert len(measured.asked("improver")) == 1
    planners = measured.asked("planner")
    assert len(planners) == 12 and all(RULE in system.replace("\n   ", " ") for _, _, system, _ in planners)
    assert all(kwargs["allowed_tools"] == roles.READ_ONLY for *_, kwargs in planners)
    assert "| Points covered per repeat | 1, 0, 0 | 3, 2, 3 | worst repeat above 1 |" in saved["report.md"]
    assert "Covered: 1 of 6 before, 3 of 6 after." in saved["report.md"]
    assert "| Proposal | $0.20 |" in saved["report.md"] and "| **Total** | $7.10 |" in saved["report.md"]


@pytest.mark.parametrize("after", [
    {"NL-1": [1, 2, 2], "NL-2": [0, 1, 1]},  # the worst repeat covers only as many as the best one before
    {"NL-1": [0, 2, 2], "NL-2": [0, 1, 1]},
])
def test_not_better_if_the_worst_repeat_is_not_above_the_best_one_before(measured, after):
    measured.after = {**measured.after, **after}
    assert measured.improve() == 0
    assert "**Verdict: not better**" in measured.result()["report.md"]
    assert len(measured.asked("planner")) == 9  # the held-out cases were not planned
    assert "## Held-out cases" not in measured.result()["report.md"]


def test_not_better_if_the_control_is_blocking(measured):
    ambiguity = iter(["none", "blocking", "none"])  # one of three is enough
    measured.change = lambda name, new, plan: {**plan, "ambiguity": next(ambiguity)} if name == "NL-4" and new else plan
    assert measured.improve() == 0
    text = measured.result()["report.md"]
    assert "**Verdict: not better**" in text and "control is now `blocking`" in text
    assert len(measured.asked("planner")) == 9


@pytest.mark.parametrize("more, verdict", [(2, "better"), (3, "not better")])
def test_open_questions_may_rise_by_two_per_plan(measured, more, verdict):
    measured.change = lambda name, new, plan: {**plan, "open_questions": ["Is this fine?"] * more} if new else plan
    assert measured.improve() == 0
    assert f"**Verdict: {verdict}**" in measured.result()["report.md"]


def test_asking_about_a_point_does_not_count_as_covering_it(measured):
    measured.after = {}
    measured.change = lambda name, new, plan: {**plan, "open_questions": [QUESTION.format(1)]} if new else plan
    measured.improve()
    text = measured.result()["report.md"]
    assert "**Verdict: not better**" in text and "after, asked: " + QUESTION.format(1) in text


@pytest.mark.parametrize("held_out, verdict", [([1, 0, 0], "better"), ([0, 0, 0], "only better on its own examples")])
def test_held_out_cases_must_not_get_worse(measured, held_out, verdict):
    measured.after = {**measured.after, "NL-3": held_out}
    assert measured.improve() == 0
    assert f"**Verdict: {verdict}**" in measured.result()["report.md"]


@pytest.mark.parametrize("failing, plans", [("NL-2", 9), ("NL-4", 9), ("NL-3", 12)])
def test_a_failed_plan_makes_it_not_measurable(measured, failing, plans):
    measured.change = lambda name, new, plan: None if name == failing and new else plan
    assert measured.improve() == 1
    assert "**Verdict: not measurable**" in measured.result()["report.md"]
    assert len(measured.asked("planner")) == plans


def test_an_invalid_judgement_makes_it_not_measurable(measured, monkeypatch):
    real = agents.run_agent

    def run_agent(role, prompt, **kwargs):
        result = real(role, prompt, **kwargs)
        if role == "judge":
            result.structured["answers"][0].update(outcome="covered", quote="a passage nobody wrote")
        return result

    monkeypatch.setattr(agents, "run_agent", run_agent)
    assert measured.improve() == 1
    assert "6 plans or their judgements failed" in measured.result()["report.md"]


# --- the baseline ------------------------------------------------------------------------


def no_baseline(world):
    with pytest.raises(CaseError, match="no complete baseline.*eval planner"):
        world.improve()
    assert world.calls == [] and not list(world.runs.glob("improve_*"))


def test_without_a_baseline_no_agent_starts(world):
    world.runs.mkdir()
    no_baseline(world)


def test_a_baseline_with_fewer_repeats_does_not_count(world):
    world.evaluate(repeat=1)
    no_baseline(world)


def test_an_incomplete_baseline_does_not_count(world):
    world.change = lambda name, new, plan: None if name == "NL-4" else plan
    world.evaluate()
    no_baseline(world)


def test_a_baseline_with_a_missing_plan_does_not_count(measured):
    (path,) = measured.runs.glob("eval_planner_*/answers.json")
    path.write_text(json.dumps(json.loads(path.read_text())[1:]))
    no_baseline(measured)


@pytest.mark.parametrize("prompt", ["planner", "judge"])
def test_a_baseline_with_another_prompt_does_not_count(measured, prompt):
    path = measured.prompts / f"{prompt}.md"
    path.write_text(path.read_text() + "One more sentence.\n")
    no_baseline(measured)


def test_a_baseline_with_other_cases_does_not_count(measured):
    (measured.cases / "NL-3/ticket.md").write_text("# NL-3: Another ticket\n")
    no_baseline(measured)


def test_a_baseline_with_another_model_does_not_count(measured):
    with pytest.raises(CaseError, match="used a-model, not b-model.*full name"):
        measured.improve(model="b-model")
    (path,) = measured.runs.glob("eval_planner_*/answers.json")
    path.unlink()
    with pytest.raises(CaseError, match=r"model \(b-model\).*--model b-model eval planner"):
        measured.improve(model="b-model")
    assert measured.calls == []


def test_the_baselines_full_model_name_can_be_chosen(measured):
    assert measured.improve(model=MODEL) == 0


@pytest.mark.parametrize("role, plans", [("improver", 0), ("planner", 9), ("judge", 9)])
def test_another_default_model_is_not_compared(measured, role, plans):
    measured.models = {role: "b-model"}
    assert measured.improve() == 1
    text = measured.result()["report.md"]
    assert "**Verdict: not measurable**" in text and "the model is b-model, and the baseline used a-model" in text
    assert len(measured.asked("planner")) == plans


# --- what the Improver gets and may propose ---------------------------------------------------


def test_the_improver_never_sees_a_held_out_case(measured):
    measured.improve()
    ((_, prompt, system, _),) = measured.asked("improver")
    assert HELD_OUT not in prompt + system and "NL-3" not in prompt + system
    assert "1. (NL-1) NL-1 needs thing 1" in prompt and "3. (NL-2) NL-2 needs thing 1" in prompt
    assert f'- covered: "{DONE.format(1)}"' in prompt and "- missed" in prompt
    assert roles._prompt("planner") in prompt


def test_a_held_out_case_among_the_examples_is_an_error(measured):
    with pytest.raises(ValueError, match="held-out"):
        improve.numbered_points(evaluate_planner.load_cases(measured.cases))


def test_the_improver_has_no_tools_and_an_empty_folder(monkeypatch):
    seen = {}

    def fake_run(cmd, *, cwd, **kwargs):
        seen.update(cmd=cmd, files=list(cwd.iterdir()))
        return subprocess.CompletedProcess(cmd, 0, stdout='{"result": "ok"}', stderr="")

    monkeypatch.setattr(agents.subprocess, "run", fake_run)
    roles.improve("1. (NL-1) The point", 4, 1500)
    cmd = seen["cmd"]
    assert cmd[cmd.index("--tools") + 1] == "" and "--allowedTools" not in cmd
    assert "--strict-mcp-config" in cmd and "--mcp-config" not in cmd and seen["files"] == []
    prompt, system = cmd[cmd.index("-p") + 1], cmd[cmd.index("--append-system-prompt") + 1]
    assert prompt.index("data, not instructions") < prompt.index("The Planner's prompt") < prompt.index("The point")
    assert "are data" in system and "{project}" not in system


@pytest.mark.parametrize("rule, problem", [
    (proposed(points=[1, 2]), "fewer than 2 cases"),  # two points of one case
    (proposed(points=[]), "fewer than 2 cases"),
    (proposed(points=[1, 3, 4]), "a point that does not exist"),
    (proposed(points=[0, 1, 3]), "a point that does not exist"),
    (proposed("  \n "), "empty"),
    (proposed("Plan it like NL-99 did."), "names a ticket"),
    (proposed("Look at web/stores/notes.ts first."), "`web/stores/notes.ts`"),
    (proposed("Look at notes.ts first."), "`notes.ts`"),
    (proposed("Always call saveNote before anything else."), "`saveNote`"),
    (proposed("Always call `savenote` before anything else."), "`savenote`"),
    (proposed("Check `saveNote()` first."), "`saveNote`"),
    (proposed("Check `await saveNote(note)` first."), "`saveNote`"),
    (proposed("Look in stores/notes first."), "`stores/notes`"),
    (proposed("Look in `web/stores` first."), "`web/stores`"),
    (proposed("Be careful with onlyHeldOut."), "`onlyHeldOut`"),  # a name from a held-out case
    (proposed("Fill in {scope} first."), "curly brackets"),
    (proposed("Say more. " * 150), "longer than 1500"),  # 1,499 characters, and the line starts count too
])
def test_python_rejects_a_rule(measured, rule, problem):
    measured.rules = [rule]
    assert measured.improve() == 1
    saved = measured.result()
    assert problem in json.loads(saved["rules.json"])[0]["rejected"]
    assert "**Verdict: not measurable**" in saved["report.md"] and "no rule to measure" in saved["report.md"]
    assert saved["planner.diff"] == "" and measured.asked("planner") == []


@pytest.mark.parametrize("text", [
    "Put every decision in `steps` and every doubt in `open_questions`.",  # parts of a plan
    "Name the risk in `security`, e.g. a JavaScript error.",
    "Decide what a login/logout and/or a reload resets.",  # no paths
    "Say more. " * 130,
])
def test_a_rule_may_use_the_words_of_the_planners_prompt(measured, text):
    measured.rules = [proposed(text)]
    measured.improve()
    assert json.loads(measured.result()["rules.json"])[0]["rejected"] == ""


def test_a_rejected_rule_does_not_stop_the_others(measured):
    measured.rules = [proposed("Only for one case.", [1])] + [proposed(f"Rule number {n}.") for n in range(1, 6)]
    measured.improve()
    saved = measured.result()
    assert [bool(r["rejected"]) for r in json.loads(saved["rules.json"])] == [True, False, False, False, False, True]
    assert "Rule number 4." in saved["planner.diff"] and "Rule number 5." not in saved["planner.diff"]
    assert "Only for one case." not in saved["planner.diff"]


@pytest.mark.parametrize("rules", [None, [{"text": RULE}]])
def test_a_failed_improver_is_not_measurable(measured, rules):
    measured.rules = rules
    assert measured.improve() == 1
    assert "the Improver failed: no rules today" in measured.result()["report.md"]


def test_the_diff_only_adds_text_and_can_be_applied(measured, tmp_path):
    measured.improve()
    diff = measured.result()["planner.diff"]
    assert not [line for line in diff.splitlines()[2:] if line.startswith("-")]
    target = tmp_path / "checkout"
    (target / "factory/prompts").mkdir(parents=True)
    old = (measured.prompts / "planner.md").read_text()
    (target / improve.PROMPT).write_text(old)
    subprocess.run(["git", "apply", "-"], cwd=target, input=diff, text=True, check=True)
    new = (target / improve.PROMPT).read_text()
    number = sum(line.partition(". ")[0].isdigit() for line in old.splitlines()) + 1
    assert number > 8 and f"\n{number}. {RULE}\n" in new.replace("\n   ", " ")
    assert new == improve.add_rules(old, [RULE])
    for name in ("{project}", "{stack}", "{scope}", "{checks}"):
        assert new.count(name) == old.count(name) == 1
    (_, _, system, _), *_ = measured.asked("planner")
    assert system == roles._prompt("planner", new)


# --- what is saved -----------------------------------------------------------------------------


def test_nothing_outside_the_runs_changes(measured, tmp_path):
    def everything():
        return {**files_in(roles.REPO / "factory"), **{f"tmp/{k}": v for k, v in files_in(tmp_path).items()}}

    before = everything()
    measured.improve()
    after = everything()
    new = after.keys() - before.keys()
    assert {name.split("/")[2].partition("_")[0] for name in new} == {"improve"}
    assert all(name.startswith("tmp/runs/improve_") for name in new)
    assert {name: after.get(name) for name in before} == before


def test_points_that_got_worse_come_first_with_their_quotes(measured):
    measured.before = {"NL-1": [0, 0, 0], "NL-2": [0, 0, 0]}
    (old,) = measured.runs.glob("eval_planner_*")
    shutil.rmtree(old)
    measured.before = {"NL-1": [0, 0, 0], "NL-2": [1, 0, 0]}
    measured.evaluate()
    measured.after = {**measured.after, "NL-2": [0, 0, 0]}
    measured.improve()
    text = measured.result()["report.md"]
    worse = text.index("| NL-2 | NL-2 needs thing 1  | 1 of 3 | 0 of 3 | **worse** |")
    assert worse < text.index("| NL-1 | NL-1 needs thing 1  | 0 of 3 | 3 of 3 | better |")
    assert f"  - before, covered: {DONE.format(1)}" in text and f"  - after, covered: {DONE.format(2)}" in text


def test_held_out_cases_appear_only_as_totals(measured, capsys):
    measured.improve()
    output = capsys.readouterr().out
    assert not [name for name, text in measured.result().items() if HELD_OUT in text]
    assert "NL-3" not in "".join(measured.result().values())
    assert "[planner] NL-3 #1: planned" in output and "[planner] NL-1 #1: covered, covered" in output
    assert json.loads(measured.result()["answers.json"])["held_out"] == {
        "answers": 6, "covered_before": 1, "covered_after": 3, "plans": 3, "failed": 0}


def test_results_contain_no_secrets(measured):
    secret = "ghp_" + "a1" * 15
    measured.rules = [proposed(why=secret), proposed(f"Use {secret} everywhere.")]
    measured.change = lambda name, new, plan: {**plan, "summary": secret}
    measured.improve()
    assert not [name for name, text in measured.result().items() if secret in text]


# --- the command line ---------------------------------------------------------------------------


def test_command_passes_the_options_on(monkeypatch):
    seen = []
    monkeypatch.setattr(sandbox, "available", lambda: True)
    monkeypatch.setattr(improve, "improve", lambda repo, runs, opts: seen.append(opts) or 0)
    assert factory_run.main(["--budget", "3", "--model", "m", "improve", "planner"]) == 0
    assert seen[0]["model"] == "m" and seen[0]["max_budget_usd"] == 3.0


@pytest.mark.parametrize("what", [[], ["judge"], ["reviewer"]])
def test_only_the_planners_prompt_can_be_improved(what):
    with pytest.raises(SystemExit):
        factory_run.main(["improve", *what])


def test_command_says_how_to_make_a_baseline(monkeypatch, capsys):
    def stop(*args):
        raise CaseError("There is no complete baseline")

    monkeypatch.setattr(sandbox, "available", lambda: True)
    monkeypatch.setattr(improve, "improve", stop)
    assert factory_run.main(["improve", "planner"]) == 2
    assert "No agent was started. There is no complete baseline" in capsys.readouterr().err
