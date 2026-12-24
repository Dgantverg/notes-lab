"""Offline tests for the factory (no network, no `claude` calls).

The test files in these fixtures are Python because the guardrails still parse
Python tests. NL-3 replaces both with Vitest.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from factory import agents, guardrails, project, roles, security
from factory import run as factory_run
from factory import state as st
from factory.agents import AgentResult, parse_cli_output
from factory.guardrails import diff_snapshots
from factory.metrics import compute_metrics
from factory.report import format_cost_table
from factory.schemas import SECURITY_SCHEMA


def test_parse_cli_output_reads_cost_and_tokens():
    stdout = json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "done",
            "total_cost_usd": 0.1234,
            "num_turns": 7,
            "session_id": "abc",
            "usage": {
                "input_tokens": 10,
                "output_tokens": 20,
                "cache_read_input_tokens": 300,
                "cache_creation_input_tokens": 40,
            },
        }
    )
    r = parse_cli_output("solo", stdout, duration_s=3.0)
    assert r.text == "done"
    assert not r.is_error
    assert r.cost_usd == 0.1234
    assert r.num_turns == 7
    assert r.total_tokens == 370


def test_parse_cli_output_reads_structured_output():
    stdout = json.dumps({"subtype": "success", "result": "", "structured_output": {"ok": True}})
    assert parse_cli_output("planner", stdout).structured == {"ok": True}


def test_parse_cli_output_flags_error_subtypes():
    stdout = json.dumps({"subtype": "error_max_budget_usd", "result": ""})
    assert parse_cli_output("solo", stdout).is_error


def test_parse_cli_output_handles_garbage():
    r = parse_cli_output("solo", "not json")
    assert r.is_error
    assert r.text == "not json"


def test_snapshot_diff_reports_added_and_modified_files():
    before = {"a.py": "x = 1\n"}
    after = {"a.py": "x = 2\n", "b.py": "y = 1\n"}
    diff = diff_snapshots(before, after)
    assert "-x = 1" in diff and "+x = 2" in diff and "+y = 1" in diff


def test_snapshot_diff_is_empty_when_nothing_changed():
    assert diff_snapshots({"a.py": "x"}, {"a.py": "x"}) == ""


def test_cost_table_totals():
    rows = [AgentResult("a", "", cost_usd=0.5), AgentResult("b", "", cost_usd=0.25)]
    assert "**0.7500**" in format_cost_table(rows)


# --- the whole flow with fake agents ----------------------------------------------

ORIGINAL_TESTS = (
    "def test_title_is_required():\n"
    "    assert create({'title': ''}).status == 400\n"
)

PLAN = {
    "summary": "Search in the store only.",
    "ambiguity": "none",
    "open_questions": [],
    "conflicts": [],
    "steps": ["Compare lower-case text"],
    "files_to_change": ["web/stores/notes.ts"],
    "tests_to_add": ["test_search_ignores_case"],
    "existing_tests_to_change": [],
    "security": {"risk": "low", "risks": []},
    "criteria_map": [{"criterion": "search ignores case", "how_verified": "test_search_ignores_case"}],
}


def review(verdict, issue="The search is case-sensitive."):
    findings = [] if verdict == "approve" else [{"severity": "high", "file": "web/stores/notes.ts", "issue": issue}]
    return {
        "verdict": verdict,
        "criteria": [{"criterion": "search ignores case", "met": verdict == "approve", "evidence": "test"}],
        "findings": findings,
        "unplanned_changes": [],
        "weakened_tests": [],
    }


class FakeWorld:
    """A fake repo, test runner and agent team, so the orchestrator runs offline."""

    def __init__(self, monkeypatch, tmp_path, *, plans, builders=(), reviews=(), securities=(), tests=None, risk="Low"):
        self.files = {"api/src/test_notes.py": ORIGINAL_TESTS, "web/stores/notes.ts": "x = 1\n"}
        self.plans, self.builders, self.reviews = list(plans), list(builders), list(reviews)
        self.securities = list(securities)
        self.tests = list(tests or [])
        self.builder_text = "built"
        self.calls = []  # (role, prompt)
        monkeypatch.setattr(agents, "run_agent", self.run_agent)
        monkeypatch.setattr(factory_run, "take_snapshot", lambda: dict(self.files))
        monkeypatch.setattr(factory_run, "run_checks", self.run_checks)
        monkeypatch.setattr(factory_run, "is_interactive", lambda: False)
        monkeypatch.setattr(factory_run, "RUNS", tmp_path / "runs")
        monkeypatch.setattr(project, "OPEN_TICKETS", ())
        self.ticket = tmp_path / "NL-99.md"
        self.ticket.write_text(f"# NL-99: Search notes\n\n## Security\n\n**Risk:** {risk}\n")

    def run_agent(self, role, prompt, **kwargs):
        self.calls.append((role, prompt))
        if role == "planner":
            return agents.AgentResult(role, "", structured=self.plans.pop(0), cost_usd=0.1)
        if role == "builder":
            change = self.builders.pop(0) if self.builders else None
            if change:
                change(self.files)
            return agents.AgentResult(role, self.builder_text, cost_usd=0.2)
        if role == "security":
            return agents.AgentResult(role, "", structured=self.securities.pop(0), cost_usd=0.05)
        return agents.AgentResult(role, "", structured=self.reviews.pop(0), cost_usd=0.05)

    def run_checks(self):
        passed = self.tests.pop(0) if self.tests else True
        return passed, "1 passed" if passed else "1 failed"

    def roles_called(self):
        return [role for role, _ in self.calls]

    def run_dir(self):
        (run_dir,) = (self.ticket.parent / "runs").iterdir()
        return run_dir


def args(**overrides):
    base = dict(model=None, budget=1.0, max_rounds=2, note=None, reason=None, text=None)
    base.update(overrides)
    return argparse.Namespace(**base)


def edit(path, text):
    return lambda files: files.__setitem__(path, text)


def test_run_without_terminal_pauses_for_approval(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN])
    assert factory_run.cmd_run(args(ticket=world.ticket)) == 0
    state = st.load(world.run_dir())
    assert state["status"] == "awaiting_approval"
    assert world.roles_called() == ["planner"]  # no code before approval
    assert (world.run_dir() / "plan.md").exists()


def test_reject_never_calls_the_builder(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN])
    factory_run.cmd_run(args(ticket=world.ticket))
    assert factory_run.cmd_reject(args(run_dir=world.run_dir(), reason="wrong approach")) == 0
    state = st.load(world.run_dir())
    assert state["status"] == "rejected"
    assert "builder" not in world.roles_called()
    report = (world.run_dir() / "report.md").read_text()
    assert "Plan approved by a human:** no" in report


def test_approve_builds_reviews_and_reports(monkeypatch, tmp_path):
    world = FakeWorld(
        monkeypatch, tmp_path, plans=[PLAN],
        builders=[edit("web/stores/notes.ts", "x = 2\n")], reviews=[review("approve")],
    )
    factory_run.cmd_run(args(ticket=world.ticket))
    assert factory_run.cmd_approve(args(run_dir=world.run_dir(), note="keep the API unchanged")) == 0
    state = st.load(world.run_dir())
    assert state["status"] == "done"
    assert state["approval"]["by"] == "human" and state["approval"]["note"] == "keep the API unchanged"
    assert world.roles_called() == ["planner", "builder", "reviewer"]
    report = (world.run_dir() / "report.md").read_text()
    assert "Plan approved by a human:** yes" in report
    assert "keep the API unchanged" in report
    assert "+x = 2" in (world.run_dir() / "changes.diff").read_text()


def test_review_findings_send_work_back_to_builder(monkeypatch, tmp_path):
    world = FakeWorld(
        monkeypatch, tmp_path, plans=[PLAN],
        builders=[edit("web/stores/notes.ts", "x = 3\n"), edit("web/stores/notes.ts", "x = 2\n")],
        reviews=[review("changes_requested"), review("approve")],
    )
    factory_run.cmd_run(args(ticket=world.ticket))
    factory_run.cmd_approve(args(run_dir=world.run_dir()))
    assert world.roles_called() == ["planner", "builder", "reviewer", "builder", "reviewer"]
    second_builder_prompt = world.calls[3][1]
    assert "The search is case-sensitive." in second_builder_prompt
    assert st.load(world.run_dir())["status"] == "done"


def test_failing_tests_retry_then_fail_after_max_rounds(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], tests=[False, False])
    factory_run.cmd_run(args(ticket=world.ticket))
    assert factory_run.cmd_approve(args(run_dir=world.run_dir(), max_rounds=1)) == 1
    state = st.load(world.run_dir())
    assert state["status"] == "failed"
    assert world.roles_called() == ["planner", "builder", "builder"]  # reviewer never asked
    assert "1 failed" in world.calls[2][1]  # test output went back to the Builder


def test_deleted_test_is_sent_back_without_review(monkeypatch, tmp_path):
    world = FakeWorld(
        monkeypatch, tmp_path, plans=[PLAN],
        builders=[edit("api/src/test_notes.py", ""), edit("api/src/test_notes.py", ORIGINAL_TESTS)],
        reviews=[review("approve")],
    )
    factory_run.cmd_run(args(ticket=world.ticket))
    factory_run.cmd_approve(args(run_dir=world.run_dir()))
    assert world.roles_called() == ["planner", "builder", "builder", "reviewer"]
    assert "test_title_is_required" in world.calls[2][1]


def test_blocking_plan_needs_a_note_or_feedback(monkeypatch, tmp_path):
    vague = dict(PLAN, ambiguity="blocking", open_questions=["Search which fields?"])
    world = FakeWorld(monkeypatch, tmp_path, plans=[vague, PLAN])
    factory_run.cmd_run(args(ticket=world.ticket))
    assert factory_run.cmd_approve(args(run_dir=world.run_dir())) == 2
    assert "builder" not in world.roles_called()

    factory_run.cmd_feedback(args(run_dir=world.run_dir(), text="Search titles only"))
    state = st.load(world.run_dir())
    assert [p["version"] for p in state["plans"]] == [1, 2]
    assert state["plans"][0]["feedback_after"] == "Search titles only"
    assert "Search titles only" in world.calls[1][1]  # the Planner saw the feedback


def test_guardrails_detect_deleted_changed_and_out_of_scope():
    before = {"api/src/test_notes.py": ORIGINAL_TESTS + "\ndef test_other():\n    assert 1\n", "NOTES.md": "a"}
    after = {
        "api/src/test_notes.py": ORIGINAL_TESTS.replace("400", "200"),
        "NOTES.md": "b",
    }
    result = guardrails.check(before, after)
    assert result["removed_tests"] == ["api/src/test_notes.py::test_other"]
    assert result["changed_tests"] == ["api/src/test_notes.py::test_title_is_required"]
    assert result["out_of_scope"] == ["NOTES.md"]
    assert len(guardrails.violations(result)) == 2


# --- quality score, one-line approval ----------------------------------------------


def finished_state(**overrides):
    """A minimal state.json for a run that finished in one round."""
    state = st.new_state("tickets/NL-99.md", "ticket")
    state["status"] = "done"
    state["plans"] = [{"version": 1, "plan": dict(
        PLAN,
        tests_to_add=["web/stores/test_store.py::test_search_ignores_case: search ignores case"],
        existing_tests_to_change=[{"test": "api/src/test_notes.py::test_note_fields", "why": "new field"}],
    ), "feedback_after": None}]
    state["approval"] = {"decision": "approved", "by": "human", "note": None, "time": "t", "plan_version": 1}
    state["guardrails"] = {
        "removed_tests": [], "out_of_scope": [],
        "added_tests": ["web/stores/test_store.py::test_search_ignores_case"],
        "changed_tests": ["api/src/test_notes.py::test_note_fields"],
    }
    state["final_tests"] = {"passed": True, "output": "ok"}
    builder = {**AgentResult("builder", "built", cost_usd=0.2).__dict__, "label": "builder r1"}
    reviewer = {**AgentResult("reviewer", "", structured=review("approve"), cost_usd=0.1).__dict__,
                "label": "reviewer r1"}
    for a in (builder, reviewer):
        a.pop("raw")
    state["agents"] = [builder, reviewer]
    state.update(overrides)
    return state


def test_metrics_full_score():
    m = compute_metrics(finished_state())
    assert m["score"] == 100
    assert m["unplanned_test_edits"] == []  # the changed test was in the plan
    assert m["total_cost_usd"] == 0.3


def test_metrics_penalise_missing_planned_test_and_unplanned_edit():
    state = finished_state()
    state["guardrails"]["added_tests"] = []
    state["guardrails"]["changed_tests"].append("api/src/test_notes.py::test_title_is_required")
    m = compute_metrics(state)
    assert m["missing_planned_tests"] == ["test_search_ignores_case"]
    assert m["unplanned_test_edits"] == ["api/src/test_notes.py::test_title_is_required"]
    assert m["score"] == 100 - 15 - 15


def test_metrics_round_penalty_and_failed_runs_score_zero():
    state = finished_state()
    state["agents"].insert(0, {**state["agents"][0], "label": "builder r0"})
    assert compute_metrics(state)["score"] == 95  # two build rounds
    assert compute_metrics(finished_state(status="failed"))["score"] == 0
    rejected = finished_state(status="rejected")
    rejected["approval"]["decision"] = "rejected"
    assert compute_metrics(rejected)["score"] == 0


def test_one_line_approval_note(monkeypatch, tmp_path):
    world = FakeWorld(
        monkeypatch, tmp_path, plans=[PLAN],
        builders=[edit("web/stores/notes.ts", "x = 2\n")], reviews=[review("approve")],
    )
    monkeypatch.setattr(factory_run, "is_interactive", lambda: True)
    answers = iter(["a keep the API unchanged"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))  # a second prompt would raise
    assert factory_run.cmd_run(args(ticket=world.ticket)) == 0
    state = st.load(world.run_dir())
    assert state["approval"]["note"] == "keep the API unchanged"
    assert json.loads((world.run_dir() / "metrics.json").read_text())["score"] >= 0


# --- notes-lab: human approval, permissions, checks, snapshots ----------------------


@pytest.mark.parametrize("approval", [None, {"decision": "rejected", "note": None}])
def test_builder_refuses_to_run_without_a_recorded_approval(monkeypatch, tmp_path, approval):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN])
    factory_run.cmd_run(args(ticket=world.ticket))
    state = st.load(world.run_dir())
    state["status"], state["approval"] = "approved", approval  # the status alone is not enough
    with pytest.raises(PermissionError):
        factory_run.build_loop(world.run_dir(), state, args())
    assert world.roles_called() == ["planner"]


def test_no_agent_runs_while_required_tickets_are_open(monkeypatch, tmp_path, capsys):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN])
    monkeypatch.setattr(project, "OPEN_TICKETS", ("NL-3",))
    for command in (["run", str(world.ticket)], ["approve", "x"], ["feedback", "x", "y"]):
        assert factory_run.main(command) == 2
    assert "NL-3" in capsys.readouterr().err
    assert world.calls == []


def test_command_line_lists_the_five_commands():
    help_text = subprocess.run(
        [sys.executable, "-m", "factory", "--help"], cwd=roles.REPO, capture_output=True, text=True, check=True
    ).stdout
    assert "{run,approve,feedback,reject,metrics}" in help_text


def test_builder_permissions_come_from_project():
    tools = roles.BUILDER_TOOLS
    assert "Edit(./api/src/**)" in tools and "Write(./web/app.vue)" in tools
    writable = [t for t in tools if t.startswith(("Edit", "Write"))]
    assert not [t for t in writable if any(x in t for x in ("package.json", ".github", "factory", "tickets", ".env"))]
    assert [t for t in tools if t.startswith("Bash")] == [f"Bash({c})" for c in project.CHECKS]
    assert "Read(./**/.env)" in roles.HIDDEN


def test_every_agent_gets_a_complete_prompt_and_the_hidden_files(monkeypatch):
    seen = []
    monkeypatch.setattr(agents, "run_agent", lambda role, prompt, **kw: seen.append((role, kw)))
    roles.plan("NL-99", "text", [])
    roles.build("NL-99", "text", PLAN, None, 1)
    roles.review("NL-99", "text", PLAN, None, "", "")
    roles.review_security("NL-99", "text", [], None, "", "")
    assert [role for role, _ in seen] == ["planner", "builder", "reviewer", "security"]
    for role, options in seen:
        assert project.NAME in options["system_prompt"]
        assert not [p for p in ("{project}", "{scope}", "{checks}", "{checklist}") if p in options["system_prompt"]]
        assert options["disallowed_tools"] == roles.HIDDEN
        assert (options["allowed_tools"] == roles.READ_ONLY) == (role != "builder")


def test_checks_run_all_commands_and_report_failures(monkeypatch):
    ok, bad = f"{sys.executable} -c 'print(1)'", f"{sys.executable} -c 'raise SystemExit(\"broken\")'"
    monkeypatch.setattr(project, "CHECKS", (bad, ok))
    passed, output = factory_run.run_checks()
    assert not passed
    assert f"FAIL  {bad}" in output and f"pass  {ok}" in output and "\nbroken" in output
    monkeypatch.setattr(project, "CHECKS", (ok,))
    assert factory_run.run_checks()[0]


def test_snapshot_skips_dependencies_and_never_reads_env_files(tmp_path):
    for name in ("api/src/app.ts", "web/pages/index.vue", "api/node_modules/x/index.js", "web/.nuxt/a.ts", "api/.env"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("text")
    assert list(guardrails.snapshot(tmp_path)) == ["api/src/app.ts", "web/pages/index.vue"]


# --- the security step --------------------------------------------------------------

FAKE_TOKEN = "ghp_" + "a1B2" * 9  # built here, so the file itself holds no token


def security_review(*severities, verdict=None):
    return {
        "verdict": verdict or ("changes_requested" if "high" in severities else "approve"),
        "checklist": [{"check": "Access", "result": "ok", "evidence": "app.ts:1"}],
        "findings": [
            {"severity": s, "file": "api/src/app.ts", "issue": f"A {s} problem.", "fix": "Check the owner."}
            for s in severities
        ],
    }


def run_to_end(world, **kw):
    assert factory_run.cmd_run(args(ticket=world.ticket)) == 0
    code = factory_run.cmd_approve(args(run_dir=world.run_dir(), **kw))
    return code, st.load(world.run_dir()), (world.run_dir() / "report.md").read_text()


def test_ticket_without_a_security_section_is_refused(monkeypatch, tmp_path, capsys):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN])
    for text in ("# T\n", "# T\n\n**Risk:** Low\n", "# T\n\n## Security\n\nTo do\n", "# T\n\n## Security\n\n## More\n\n**Risk:** Low\n"):
        world.ticket.write_text(text)
        assert factory_run.cmd_run(args(ticket=world.ticket)) == 2
    assert "Security" in capsys.readouterr().err
    assert world.calls == [] and not (tmp_path / "runs").exists()


def test_every_open_ticket_and_the_template_name_a_risk():
    tickets = [p for p in (roles.REPO / "tickets").glob("*.md") if re.fullmatch(r"NL-\d+\.md|TEMPLATE\.md", p.name)]
    missing = [p.name for p in tickets if security.ticket_risk(p.read_text()) is None]
    assert missing == ["NL-1.md"]  # finished before the security step existed


def test_plan_shows_the_risks_before_approval(monkeypatch, tmp_path):
    plan = dict(PLAN, security={"risk": "high", "risks": [{"risk": "Reads another user's note", "covered_by": "owner test"}]})
    world = FakeWorld(monkeypatch, tmp_path, plans=[plan])
    factory_run.cmd_run(args(ticket=world.ticket))
    text = (world.run_dir() / "plan.md").read_text()
    assert "risk: high" in text and "Reads another user's note" in text and "owner test" in text


def test_low_risk_change_skips_the_security_reviewer(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], builders=[edit("web/stores/notes.ts", "x = 2\n")],
                      reviews=[review("approve")])
    code, state, report = run_to_end(world)
    assert code == 0 and state["status"] == "done"
    assert "security" not in world.roles_called()
    assert "Skipped: the ticket and the plan say low risk" in report


@pytest.mark.parametrize("risk, plan_risk, path, text", [
    ("Medium", "low", "web/stores/notes.ts", "x = 2\n"),
    ("Low", "high", "web/stores/notes.ts", "x = 2\n"),
    ("Low", "low", "api/src/app.ts", "x = 2\n"),  # wrongly low: note ownership lives here
    ("Low", "low", "mcp/src/server.ts", "x = 2\n"),
    ("Low", "low", "web/components/NoteCard.vue", '<p v-html="note.body" />\n'),  # wrongly low: risky code
])
def test_security_reviewer_runs_whatever_the_agents_claim(monkeypatch, tmp_path, risk, plan_risk, path, text):
    plan = dict(PLAN, security={"risk": plan_risk, "risks": []})
    world = FakeWorld(monkeypatch, tmp_path, plans=[plan], builders=[edit(path, text)], reviews=[review("approve")],
                      securities=[security_review("low")], risk=risk)
    code, state, report = run_to_end(world)
    assert code == 0 and world.roles_called()[-1] == "security"
    assert "Reviewed because" in report and "A low problem." in report  # open findings reach the human


def test_high_finding_goes_back_to_the_builder(monkeypatch, tmp_path):
    world = FakeWorld(
        monkeypatch, tmp_path, plans=[PLAN], risk="High",
        builders=[edit("api/src/app.ts", "x = 2\n"), edit("api/src/app.ts", "x = 3\n")],
        reviews=[review("approve"), review("approve")],
        # The agent says approve despite its high finding: Python still blocks it.
        securities=[security_review("high", verdict="approve"), security_review()],
    )
    code, state, _ = run_to_end(world)
    assert code == 0 and state["status"] == "done"
    assert world.roles_called() == ["planner", "builder", "reviewer", "security", "builder", "reviewer", "security"]
    assert "A high problem." in world.calls[4][1] and "Check the owner." in world.calls[4][1]


def test_high_findings_stop_the_run_after_two_send_backs(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], risk="High", reviews=[review("approve")] * 3,
                      securities=[security_review("high")] * 3)
    code, state, report = run_to_end(world)
    assert code == 1 and state["status"] == "failed"
    assert world.roles_called().count("builder") == 3
    assert "A high problem." in report


def test_no_security_verdict_is_not_an_approval(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], risk="High", reviews=[review("approve")], securities=[None])
    code, state, _ = run_to_end(world)
    assert code == 1 and state["status"] == "failed"
    assert state["failure_reason"] == "Security Reviewer gave no verdict"


def test_security_reviewer_does_not_see_the_other_agents_words(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], risk="High", builders=[edit("api/src/app.ts", "x = 2\n")],
                      reviews=[review("approve")], securities=[security_review()])
    run_to_end(world)
    prompt = world.calls[-1][1]
    assert "+x = 2" in prompt
    assert "built" not in prompt and PLAN["summary"] not in prompt


def test_secret_goes_back_to_the_builder_and_is_never_written_down(monkeypatch, tmp_path):
    world = FakeWorld(
        monkeypatch, tmp_path, plans=[PLAN],
        builders=[edit("web/stores/notes.ts", f"x = 1\nconst t = '{FAKE_TOKEN}'"), None, edit("web/stores/notes.ts", "x = 2\n")],
        reviews=[review("approve")],
    )
    world.builder_text = f"built with {FAKE_TOKEN}"
    monkeypatch.setattr(factory_run, "run_checks", lambda: (True, f"printed {FAKE_TOKEN}"))
    code, state, _ = run_to_end(world)
    assert code == 0
    assert world.roles_called() == ["planner", "builder", "builder", "builder", "reviewer"]  # no review of a leaked secret
    assert "web/stores/notes.ts:2 (GitHub token)" in world.calls[2][1]
    assert not [p for p in world.run_dir().iterdir() if FAKE_TOKEN in p.read_text()]
    assert not [prompt for _, prompt in world.calls if FAKE_TOKEN in prompt]


@pytest.mark.parametrize("line, kind", [
    (f"const t = '{FAKE_TOKEN}'", "GitHub token"),
    ("key = " + "AKIA" + "A1B2C3D4E5F6G7H8", "AWS access key"),
    ("-----BEGIN " + "RSA PRIVATE KEY-----", "private key"),
    ("JWT_" + "SECRET=" + "q9Zx81LmPw72Vb45Nc03", "hard-coded secret"),
    ('"apiKey": "' + "q9Zx81LmPw72Vb45Nc03" + '"', "hard-coded secret"),
])
def test_scanner_finds_secrets(line, kind):
    # No final line break: the last line must not hide behind the one before it.
    diff = diff_snapshots({"a.ts": "old"}, {"a.ts": f"first\n{line}"})
    assert security.find_secrets(diff) == [f"a.ts:2 ({kind})"]
    assert security.find_secrets(diff_snapshots({"a.ts": f"first\n{line}"}, {"a.ts": "old"})) == []  # removing one is fine
    assert f"[{kind} removed]" in security.redact(line)


def test_scanner_accepts_the_repository_as_it_is():
    assert security.find_secrets(diff_snapshots({}, guardrails.snapshot(roles.REPO))) == []


def test_new_dependencies_are_reported():
    before = {"api/package.json": '{"dependencies": {"zod": "1"}}'}
    after = {"api/package.json": '{"dependencies": {"zod": "2"}, "devDependencies": {"left-pad": "1"}}'}
    result = guardrails.check(before, after)
    assert result["new_dependencies"] == ["api/package.json: left-pad"]
    assert "api/package.json: left-pad" in guardrails.format_result(result)


def test_security_schema_and_checklist_match_what_python_reads():
    assert set(SECURITY_SCHEMA["required"]) == set(security_review())
    assert "Secrets" in security.checklist(roles.REPO / project.SECURITY_CHECKLIST)
