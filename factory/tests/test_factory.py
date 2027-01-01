"""Offline tests for the factory (no network, no `claude` calls)."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from factory import agents, guardrails, project, roles, sandbox, security, workspace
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
    'it("requires a title", async () => {\n'
    '  expect((await create({ title: "" })).status).toBe(400);\n'
    '});\n'
)

PLAN = {
    "summary": "Search in the store only.",
    "ambiguity": "none",
    "open_questions": [],
    "conflicts": [],
    "steps": ["Compare lower-case text"],
    "files_to_change": ["web/stores/notes.ts"],
    "tests_to_add": [{"file": "web/stores/notes.test.ts", "title": "ignores case"}],
    "existing_tests_to_change": [],
    "security": {"risk": "low", "risks": []},
    "criteria_map": [{"criterion": "search ignores case", "how_verified": "ignores case"}],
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
        self.repo = tmp_path / "repo"
        write(self.repo, "api/src/notes.test.ts", text=ORIGINAL_TESTS)
        write(self.repo, "web/stores/notes.ts", text="x = 1\n")
        write(self.repo, ".gitignore", text=".env\nnode_modules/\n")
        write(self.repo, "api/.env", "api/.env.local", text="PRIVATE")  # git does not ignore the second one
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        self.folders = []  # where each agent worked
        self.plans, self.builders, self.reviews = list(plans), list(builders), list(reviews)
        self.securities = list(securities)
        self.tests = list(tests or [])
        self.builder_text = "built"
        self.calls = []  # (role, prompt)
        monkeypatch.setattr(agents, "run_agent", self.run_agent)
        monkeypatch.setattr(factory_run, "REPO", self.repo)
        monkeypatch.setattr(factory_run, "run_checks", self.run_checks)
        monkeypatch.setattr(factory_run, "is_interactive", lambda: False)
        monkeypatch.setattr(factory_run, "RUNS", tmp_path / "runs")
        monkeypatch.setattr(project, "OPEN_TICKETS", ())
        self.ticket = tmp_path / "NL-99.md"
        self.ticket.write_text(f"# NL-99: Search notes\n\n## Security\n\n**Risk:** {risk}\n")

    def run_agent(self, role, prompt, **kwargs):
        self.calls.append((role, prompt))
        self.folders.append(kwargs["cwd"])
        if role == "planner":
            return agents.AgentResult(role, "", structured=self.plans.pop(0), cost_usd=0.1)
        if role == "builder":
            change = self.builders.pop(0) if self.builders else None
            if change:
                change(kwargs["cwd"])
            return agents.AgentResult(role, self.builder_text, cost_usd=0.2)
        if role == "security":
            return agents.AgentResult(role, "", structured=self.securities.pop(0), cost_usd=0.05)
        return agents.AgentResult(role, "", structured=self.reviews.pop(0), cost_usd=0.05)

    def run_checks(self, folder):
        self.checked = folder
        passed = self.tests.pop(0) if self.tests else True
        return passed, "1 passed" if passed else "1 failed"

    def roles_called(self):
        return [role for role, _ in self.calls]

    def run_dir(self):
        (run_dir,) = (self.ticket.parent / "runs").iterdir()
        return run_dir


def args(**overrides):
    base = dict(model=None, server=None, timeout=15, budget=1.0, max_rounds=2, note=None, reason=None, text=None)
    base.update(overrides)
    return argparse.Namespace(**base)


def edit(path, text):
    return lambda folder: write(folder, path, text=text)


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
        builders=[edit("api/src/notes.test.ts", ""), edit("api/src/notes.test.ts", ORIGINAL_TESTS)],
        reviews=[review("approve")],
    )
    factory_run.cmd_run(args(ticket=world.ticket))
    factory_run.cmd_approve(args(run_dir=world.run_dir()))
    assert world.roles_called() == ["planner", "builder", "builder", "reviewer"]
    assert "api/src/notes.test.ts::requires a title" in world.calls[2][1]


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
    before = {"api/src/notes.test.ts": ORIGINAL_TESTS + "\nit('other', () => {});\n", "NOTES.md": "a"}
    after = {
        "api/src/notes.test.ts": ORIGINAL_TESTS.replace("400", "200"),
        "NOTES.md": "b",
    }
    result = guardrails.check(before, after)
    assert result["removed_tests"] == ["api/src/notes.test.ts::other"]
    assert result["changed_tests"] == ["api/src/notes.test.ts::requires a title"]
    assert result["out_of_scope"] == ["NOTES.md"]
    assert len(guardrails.violations(result)) == 2


# --- quality score, one-line approval ----------------------------------------------


def finished_state(**overrides):
    """A minimal state.json for a run that finished in one round."""
    state = st.new_state("tickets/NL-99.md", "ticket")
    state["status"] = "done"
    state["plans"] = [{"version": 1, "plan": dict(
        PLAN,
        tests_to_add=[{"file": "web/stores/notes.test.ts", "title": "ignores case"}],
        existing_tests_to_change=[{"file": "api/src/notes.test.ts", "title": "returns: all fields", "why": "new field"}],
    ), "feedback_after": None}]
    state["approval"] = {"decision": "approved", "by": "human", "note": None, "time": "t", "plan_version": 1}
    state["guardrails"] = {
        "removed_tests": [], "out_of_scope": [],
        "added_tests": ["web/stores/notes.test.ts::ignores case"],
        "changed_tests": ["api/src/notes.test.ts::returns: all fields"],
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
    state["guardrails"]["changed_tests"].append("api/src/notes.test.ts::requires a title")
    m = compute_metrics(state)
    assert m["missing_planned_tests"] == ["web/stores/notes.test.ts::ignores case"]
    assert m["unplanned_test_edits"] == ["api/src/notes.test.ts::requires a title"]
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
    monkeypatch.setattr(project, "OPEN_TICKETS", ("NL-4",))
    for command in (["run", str(world.ticket)], ["approve", "x"], ["feedback", "x", "y"]):
        assert factory_run.main(command) == 2
    assert "NL-4" in capsys.readouterr().err
    assert world.calls == []


def test_command_line_lists_the_seven_commands():
    help_text = subprocess.run(
        [sys.executable, "-m", "factory", "--help"], cwd=roles.REPO, capture_output=True, text=True, check=True
    ).stdout
    assert "{run,approve,feedback,reject,metrics,eval,improve}" in help_text


def test_builder_permissions_come_from_project():
    tools = roles.BUILDER_TOOLS
    assert "Edit(./api/src/**)" in tools and "Write(./web/app.vue)" in tools
    writable = [t for t in tools if t.startswith(("Edit", "Write"))]
    assert not [t for t in writable if any(x in t for x in ("package.json", ".github", "factory", "tickets", ".env"))]
    assert [t for t in tools if t.startswith("Bash")] == [f"Bash({c})" for c in project.CHECKS]
    assert {"Read(./**/.env)", "Read(./**/.env.*)"} <= set(roles.HIDDEN)
    assert all("(./" in t for t in tools if not t.startswith("Bash"))  # nothing outside the repository


def test_every_agent_gets_a_complete_prompt_and_the_hidden_files(monkeypatch):
    seen = []
    monkeypatch.setattr(agents, "run_agent", lambda role, prompt, **kw: seen.append((role, kw)))
    roles.plan("NL-99", "text", [])
    roles.build("NL-99", "text", PLAN, None, 1, cwd=roles.REPO)
    roles.review("NL-99", "text", PLAN, None, "", "", cwd=roles.REPO)
    roles.review_security("NL-99", "text", [], None, "", "", cwd=roles.REPO)
    assert [role for role, _ in seen] == ["planner", "builder", "reviewer", "security"]
    for role, options in seen:
        assert project.NAME in options["system_prompt"]
        assert not [p for p in ("{project}", "{stack}", "{scope}", "{checks}", "{checklist}") if p in options["system_prompt"]]
        assert all(f"`{app}/`" in options["system_prompt"] for app in ("api", "web", "mcp"))
        assert options["disallowed_tools"] == roles.HIDDEN
        assert options["settings"]["sandbox"]["enabled"]
        assert (options["allowed_tools"] == roles.READ_ONLY) == (role != "builder")


def test_checks_run_all_commands_and_report_failures(monkeypatch):
    ok, bad = f"{sys.executable} -c 'print(1)'", f"{sys.executable} -c 'raise SystemExit(\"broken\")'"
    monkeypatch.setattr(sandbox, "wrap", lambda command, repo, temp: command)  # also runs on Linux, in CI
    monkeypatch.setattr(project, "CHECKS", (bad, ok))
    passed, output = factory_run.run_checks(roles.REPO)
    assert not passed
    assert f"FAIL  {bad}" in output and f"pass  {ok}" in output and "\nbroken" in output
    monkeypatch.setattr(project, "CHECKS", (ok,))
    assert factory_run.run_checks(roles.REPO)[0]


def test_checks_cover_all_three_apps():
    assert project.CHECKS == (
        "npm --prefix api run typecheck", "npm --prefix api test",
        "npm --prefix web run typecheck", "npm --prefix web test",
        "npm --prefix mcp run typecheck", "npm --prefix mcp test",
    )


def test_a_check_that_hangs_fails(monkeypatch):
    monkeypatch.setattr(sandbox, "wrap", lambda command, repo, temp: command)
    assert factory_run.run_check(f"{sys.executable} -c 'import time; time.sleep(9)'", roles.REPO, timeout_s=0.2) == (
        False, "stopped after 0.2 seconds")


def agent_command(monkeypatch, call):
    """The `claude` command line and environment of one agent call."""
    seen = {}

    def fake_run(cmd, **kwargs):
        seen.update(cmd=cmd, **kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout='{"result": "ok"}', stderr="")

    monkeypatch.setattr(agents.subprocess, "run", fake_run)
    call()
    return seen


@pytest.mark.parametrize("role, call, tools", [
    ("planner", lambda: roles.plan("NL-99", "text", []), "Read,Grep,Glob"),
    ("builder", lambda: roles.build("NL-99", "text", PLAN, None, 1, cwd=roles.REPO), "Read,Grep,Glob,Edit,Write,Bash"),
    ("reviewer", lambda: roles.review("NL-99", "text", PLAN, None, "", "", cwd=roles.REPO), "Read,Grep,Glob"),
    ("security", lambda: roles.review_security("NL-99", "text", [], None, "", "", cwd=roles.REPO), "Read,Grep,Glob"),
])
def test_agents_start_without_anything_personal(monkeypatch, role, call, tools):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "private")
    seen = agent_command(monkeypatch, call)
    cmd = seen["cmd"]
    assert cmd[cmd.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in cmd and "--mcp-config" not in cmd
    assert "--disable-slash-commands" in cmd
    assert cmd[cmd.index("--tools") + 1] == tools
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert json.loads(cmd[cmd.index("--settings") + 1]) == sandbox.claude_settings(roles.REPO)
    assert "AWS_SECRET_ACCESS_KEY" not in seen["env"] and "PATH" in seen["env"]


def test_agent_that_hangs_is_an_error(monkeypatch):
    def hang(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(agents.subprocess, "run", hang)
    assert roles.plan("NL-99", "text", []).is_error


# --- another model server --------------------------------------------------------------

SERVER = "http://localhost:11434"


def server_call():
    return roles.plan("NL-99", "text", [], server=SERVER, model="open-model")


def test_another_server_never_gets_the_claude_login(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(name, "claude-login")
    monkeypatch.delenv(agents.SERVER_TOKEN, raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/saved-login")
    seen = agent_command(monkeypatch, server_call)
    assert seen["env"]["CLAUDE_CONFIG_DIR"] not in ("", "/saved-login")  # a new folder, so no saved login is found
    assert "claude-login" not in seen["env"].values()
    assert seen["env"]["ANTHROPIC_BASE_URL"] == SERVER
    assert seen["env"]["ANTHROPIC_AUTH_TOKEN"]
    assert seen["env"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "open-model"
    assert seen["cmd"][seen["cmd"].index("--model") + 1] == "open-model"


def test_without_the_option_a_server_in_the_shell_is_ignored(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://other.example")
    monkeypatch.setenv(agents.SERVER_TOKEN, "server-login")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "claude-login")
    env = agent_command(monkeypatch, lambda: roles.plan("NL-99", "text", []))["env"]
    assert "ANTHROPIC_BASE_URL" not in env and "server-login" not in env.values()
    assert env["ANTHROPIC_API_KEY"] == "claude-login"


def test_server_token_is_passed_on_but_never_shown(monkeypatch):
    monkeypatch.setenv(agents.SERVER_TOKEN, "server-login")
    seen = agent_command(monkeypatch, server_call)
    assert seen["env"]["ANTHROPIC_AUTH_TOKEN"] == "server-login"
    assert "server-login" not in " ".join(seen["cmd"])
    for out, err in (('{"result": "bad token server-login"}', ""), ("", "bad token server-login")):
        monkeypatch.setattr(agents.subprocess, "run",
                            lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout=out, stderr=err))
        result = server_call()
        assert "server-login" not in result.text + json.dumps(result.raw) and "bad token" in result.text


@pytest.mark.parametrize("server, model", [
    ("http://192.168.1.20:11434", "m"),
    ("http://localhost.example.com", "m"),
    ("http://localhost@example.com", "m"),
    ("https://user:secret@example.com", "m"),
    ("https://example.com?key=secret", "m"),
    ("localhost:11434", "m"),
    ("file:///etc/passwd", "m"),
    ("http://localhost:port", "m"),
    (SERVER, None),
])
def test_unsafe_or_incomplete_server_is_refused(monkeypatch, tmp_path, capsys, server, model):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN])
    monkeypatch.setattr(sandbox, "available", lambda: True)
    options = ["--server", server] + (["--model", model] if model else [])
    assert factory_run.main([*options, "run", str(world.ticket)]) == 2
    assert world.calls == []
    assert "secret" not in "".join(capsys.readouterr())
    with pytest.raises(ValueError):  # also when the command line is not used
        agents.server_env(server, model, "")


@pytest.mark.parametrize("server", [SERVER, "http://127.0.0.1:1234", "http://[::1]:8000", "https://example.com/api"])
def test_this_computer_and_encrypted_servers_are_accepted(server):
    assert agents.server_problem(server, "m") is None


@pytest.mark.parametrize("server", [None, SERVER])
def test_another_server_cannot_read_files_that_git_ignores(monkeypatch, tmp_path, server):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN])
    write(world.repo, ".gitignore", text=".env\nprivate.md\n")
    write(world.repo, "private.md", text="PRIVATE")
    seen, fake = [], agents.run_agent
    monkeypatch.setattr(agents, "run_agent",
                        lambda *a, **kw: seen.append(set(os.listdir(kw["cwd"]))) or fake(*a, **kw))
    factory_run.cmd_run(args(ticket=world.ticket, server=server, model="m"))
    assert "web" in seen[0]
    assert ({"private.md", ".git"} <= seen[0]) == (server is None)
    assert not server or not {"private.md", ".git"} & seen[0]


def test_every_agent_uses_the_server_and_a_paused_run_keeps_it(monkeypatch, tmp_path, capsys):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], builders=[edit("web/stores/notes.ts", "x = 2\n")],
                      reviews=[review("approve")], securities=[{"verdict": "approve", "checklist": [], "findings": []}], risk="High")
    monkeypatch.setattr(sandbox, "available", lambda: True)
    options, fake = [], agents.run_agent
    monkeypatch.setattr(agents, "run_agent", lambda *a, **kw: options.append(kw) or fake(*a, **kw))
    flags = ["--server", SERVER, "--model", "open-model", "--timeout", "60"]
    assert factory_run.main([*flags, "run", str(world.ticket)]) == 0
    assert f"factory {' '.join(flags)} approve" in capsys.readouterr().out
    assert factory_run.main([*flags, "approve", str(world.run_dir())]) == 0
    assert world.roles_called() == ["planner", "builder", "reviewer", "security"]
    assert all((o["server"], o["model"], o["timeout_s"]) == (SERVER, "open-model", 3600) for o in options)


# --- the copies the Builder works in -------------------------------------------------


def tree(folder):
    return {p.relative_to(folder).as_posix(): p.read_text() for p in folder.rglob("*")
            if p.is_file() and ".git" not in p.parts}


def test_builder_never_works_in_the_repository(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], risk="High", builders=[edit("web/stores/notes.ts", "x = 2\n")],
                      reviews=[review("approve")], securities=[security_review()])
    assert run_to_end(world)[0] == 0
    _, builder, reviewer, security_reviewer = world.folders
    assert builder != world.repo and reviewer == security_reviewer == world.checked
    assert reviewer not in (builder, world.repo)
    assert not builder.exists() and not reviewer.exists()  # deleted afterwards
    assert (world.repo / "web/stores/notes.ts").read_text() == "x = 2\n"


def test_generated_secrets_are_not_copied(tmp_path):
    repo = tmp_path / "repo"
    write(repo, ".gitignore", text=".nuxt\nnode_modules\n")
    write(repo, "web/.nuxt/app-secret", "web/.nuxt/dev/index.mjs", "web/node_modules/.cache/nuxt/compile-cache/x",
          text="PRIVATE")
    write(repo, "web/.nuxt/tsconfig.json", "web/node_modules/vue/index.js", text="{}")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    before = tree(repo)
    with workspace.copy(repo) as folder:
        assert set(tree(folder)) == {".gitignore", "web/.nuxt/tsconfig.json", "web/node_modules/vue/index.js"}
    assert tree(repo) == before


def test_planted_files_never_reach_the_repository_or_the_checks(monkeypatch, tmp_path):
    seen = {}

    def plant(folder):
        assert not list(folder.rglob(".env*"))
        write(folder, "node_modules/supports-color/index.js", "api/dist/index.js", "api/node_modules/x/index.js")
        write(folder, "web/stores/notes.ts", text="x = 2\n")

    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], builders=[plant], reviews=[review("approve")])
    before = tree(world.repo)
    monkeypatch.setattr(factory_run, "run_checks", lambda folder: seen.update(tree(folder)) or (True, "ok"))
    assert run_to_end(world)[0] == 0
    assert tree(world.repo) == {**before, "web/stores/notes.ts": "x = 2\n"}
    assert not [name for name in seen if "node_modules" in name or "dist" in name or ".env" in name]


def test_failed_run_leaves_the_repository_untouched(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], builders=[edit("web/stores/notes.ts", "x = 2\n")],
                      tests=[False] * 3)
    before = tree(world.repo)
    assert run_to_end(world)[0] == 1
    assert tree(world.repo) == before
    assert "+x = 2" in (world.run_dir() / "changes.diff").read_text()


def test_file_restored_in_a_later_round_is_restored_everywhere(monkeypatch, tmp_path):
    def restore(folder):
        write(folder, "web/stores/notes.ts", text="x = 1\n")
        write(folder, "web/stores/other.ts", text="y = 1\n")

    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], builders=[edit("web/stores/notes.ts", "x = 9\n"), restore],
                      tests=[False, True], reviews=[review("approve")])
    before = tree(world.repo)
    assert run_to_end(world)[0] == 0
    assert tree(world.repo) == {**before, "web/stores/other.ts": "y = 1\n"}


def test_change_after_the_builder_finished_is_not_accepted(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], builders=[edit("web/stores/notes.ts", "x = 2\n")])
    before, real = tree(world.repo), workspace.transfer

    def late_write(source, target, names):
        write(source, "web/stores/notes.ts", text="x = 666\n")
        real(source, target, names)

    monkeypatch.setattr(workspace, "transfer", late_write)
    code, state, _ = run_to_end(world, max_rounds=0)
    assert code == 1 and "left running" in str(state["timeline"])
    assert "reviewer" not in world.roles_called() and tree(world.repo) == before


def test_links_are_sent_back(monkeypatch, tmp_path):
    def link(folder):
        (folder / "web/stores/secret.ts").symlink_to(tmp_path / "repo/api/.env")

    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], builders=[link])
    assert run_to_end(world)[0] == 1
    assert "Links are not allowed: web/stores/secret.ts" in world.calls[2][1]
    assert not (world.repo / "web/stores/secret.ts").is_symlink()


def test_your_own_changes_are_never_overwritten(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN], reviews=[review("approve")])

    def build(folder):
        write(folder, "web/stores/notes.ts", "web/stores/new.ts", text="x = 2\n")
        write(world.repo, "web/stores/notes.ts", text="mine\n")  # you edit it during the run

    world.builders = [build]
    code, state, _ = run_to_end(world)
    assert code == 1 and "web/stores/notes.ts" in state["failure_reason"]
    assert (world.repo / "web/stores/notes.ts").read_text() == "mine\n"
    assert not (world.repo / "web/stores/new.ts").exists()  # all or nothing


@pytest.mark.parametrize("name", ["api/package.json", "factory/run.py", "web/stores/../../factory/run.py"])
def test_only_allowed_paths_can_be_copied(tmp_path, name):
    with pytest.raises(PermissionError):
        workspace.transfer(tmp_path, tmp_path, [name])


# --- the sandbox for code the Builder wrote -----------------------------------------


def test_builder_shell_is_sandboxed_without_a_way_out(tmp_path):
    box = sandbox.claude_settings(tmp_path)["sandbox"]
    assert box["enabled"] and box["failIfUnavailable"]
    assert box["allowUnsandboxedCommands"] is False and "excludedCommands" not in box
    assert box["network"]["allowedDomains"] == [] and box["network"]["strictAllowlist"]
    files, root = box["filesystem"], tmp_path.resolve()
    assert {f"{root}/**/.env", f"{root}/**/.env.*", str(sandbox.HOMES)} <= set(files["denyRead"])
    assert files["allowWrite"] == ["~/Library/Application Support/vitest"]  # and its own copy


def test_checks_never_run_without_a_sandbox(monkeypatch, tmp_path, capsys):
    world = FakeWorld(monkeypatch, tmp_path, plans=[PLAN])
    monkeypatch.setattr(sandbox, "available", lambda: False)
    with pytest.raises(RuntimeError):
        factory_run.run_check("true", tmp_path)
    assert factory_run.main(["run", str(world.ticket)]) == 2
    assert "macOS" in capsys.readouterr().err and world.calls == []


def test_checks_get_a_small_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "private")
    assert set(sandbox.check_env(tmp_path)) == {"PATH", "HOME", "TMPDIR", "LANG", "CI"}


@pytest.mark.skipif(not sandbox.available(), reason="needs the macOS sandbox")
@pytest.mark.parametrize("script, allowed", [
    ("cat api/src/app.ts", True),
    ("cat api/.env", False),
    ("cat api/.env.local", False),
    ("test -e api/.env", False),  # looks absent, so Vite does not stop
    ("cat ../outside.txt", False),
    ('ls "$REAL_HOME"', False),
    ("echo x > api/src/app.ts", False),
    ("echo x > factory/run.py", False),
    ("echo x > web/.nuxt/a", True),
    ('echo x > "$TMPDIR/a"', True),
    ("security list-keychains", False),
    ("curl -s -m 3 http://1.1.1.1", False),
    ('ln api/.env "$TMPDIR/b" && cat "$TMPDIR/b"', False),
    ('ln ../outside.txt "$TMPDIR/c" && cat "$TMPDIR/c"', False),
])
def test_what_a_check_can_reach(tmp_path, script, allowed):
    repo, temp = tmp_path / "repo", tmp_path / "temp"
    write(repo, "api/src/app.ts", "api/.env", "api/.env.local", "factory/run.py", "web/.nuxt/a", "../outside.txt")
    temp.mkdir()
    done = subprocess.run(sandbox.wrap(["/bin/sh", "-c", script], repo, temp), cwd=repo, capture_output=True,
                          env={**sandbox.check_env(temp), "REAL_HOME": str(Path.home())})
    assert (done.returncode == 0) == allowed, done.stderr


def write(root, *names, text="text"):
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def test_snapshot_shows_source_files_and_skips_dependencies_and_build_output(tmp_path):
    shown = ["api/src/app.ts", "web/assets/main.css", "web/pages/index.vue"]
    write(tmp_path, *shown, "api/node_modules/x/index.js", "web/.nuxt/a.ts", "web/.output/a.ts", "api/dist/a.js")
    assert guardrails.snapshot(tmp_path) == {name: "text" for name in shown}


def test_nothing_is_skipped_inside_the_builders_folders(tmp_path):
    write(tmp_path, "web/stores/dist/a.ts", "api/src/node_modules/b.ts")
    assert list(guardrails.snapshot(tmp_path)) == ["api/src/node_modules/b.ts", "web/stores/dist/a.ts"]


@pytest.mark.parametrize("name", ["api/Dockerfile", "api/.env", "web/assets/logo.png"])
def test_other_file_types_are_reported_by_name_only(tmp_path, name):
    before = guardrails.snapshot(tmp_path)
    write(tmp_path, name, text="PRIVATE one")
    added = guardrails.snapshot(tmp_path)
    write(tmp_path, name, text="PRIVATE three")
    changed = guardrails.snapshot(tmp_path)
    for old, new, word in ((before, added, "added"), (added, changed, "changed"), (changed, before, "deleted")):
        assert diff_snapshots(old, new) == f"File {word}, content not shown: {name}\n"
        result = guardrails.check(old, new)
        assert result["changed_files"] == result["unshown_files"] == [name]
        assert name in guardrails.format_result(result)
        assert result["out_of_scope"] == ([] if name.startswith("web/assets/") else [name])
    assert "PRIVATE" not in str([added, changed])


def test_env_files_are_never_opened(monkeypatch, tmp_path):
    write(tmp_path, "api/.env", "api/src/.env.local")
    monkeypatch.setattr(Path, "open", lambda *a, **k: pytest.fail("opened a file"))
    monkeypatch.setattr("builtins.open", lambda *a, **k: pytest.fail("opened a file"))
    assert list(guardrails.snapshot(tmp_path)) == ["api/.env", "api/src/.env.local"]


def test_links_are_reported_but_never_followed(tmp_path):
    write(tmp_path, "api/.env", "secret/a.ts", text="PRIVATE")
    (tmp_path / "api/src").mkdir()
    (tmp_path / "api/src/notes.ts").symlink_to(tmp_path / "api/.env")
    (tmp_path / "api/src/folder").symlink_to(tmp_path / "secret")
    snap = guardrails.snapshot(tmp_path)
    assert {"api/src/notes.ts", "api/src/folder"} <= snap.keys()
    assert "PRIVATE" not in diff_snapshots({}, {k: v for k, v in snap.items() if k.startswith("api/")})


# --- Vitest tests -------------------------------------------------------------------

TESTS = """import { beforeEach, describe, it, test } from "vitest";
beforeEach(() => { reset(); });
describe("notes", () => {
  it("lists notes", () => { expect(list()).toEqual([1]); });
  test('deletes a note', async () => { expect(await remove(1)).toBe(true); });
  it.each([1, 2])("accepts %s", (n) => { expect(n).toBeTruthy(); });
});
"""
FILE = "api/src/notes.test.ts"


def compare(old, new, before=TESTS):
    assert old in before
    return guardrails.check({FILE: before}, {FILE: before.replace(old, new)})


def test_vitest_tests_are_found_by_file_and_title():
    result = guardrails.check({}, {FILE: TESTS, "api/src/notes.ts": 'it("is not in a test file", () => {})'})
    assert result["added_tests"] == [f"{FILE}::accepts %s", f"{FILE}::deletes a note", f"{FILE}::lists notes"]


@pytest.mark.parametrize("old, new", [
    ("test('deletes a note'", "// test('deletes a note'"),
    ("test('deletes a note', async () => { expect(await remove(1)).toBe(true); });", ""),
    ("test('deletes a note', async () => { expect(await remove(1)).toBe(true); });",
     "/* test('deletes a note', async () => { expect(await remove(1)).toBe(true); }); */"),
    ("test('deletes a note', async () => { expect(await remove(1)).toBe(true); });",
     "const old = `test('deletes a note', async () => { expect(await remove(1)).toBe(true); });`;"),
])
def test_removed_and_commented_out_tests_are_violations(old, new):
    result = compare(old, new)
    assert result["removed_tests"] == [f"{FILE}::deletes a note"]
    assert "deletes a note" in guardrails.violations(result)[0]


def test_renamed_test_is_a_violation():
    result = compare("lists notes", "lists some notes")
    assert result["removed_tests"] == [f"{FILE}::lists notes"]
    assert result["added_tests"] == [f"{FILE}::lists some notes"]
    assert guardrails.violations(result)


def test_moving_a_test_to_another_file_is_a_violation():
    result = guardrails.check({FILE: TESTS}, {"api/src/other.test.ts": TESTS})
    assert len(result["removed_tests"]) == 3 and guardrails.violations(result)


@pytest.mark.parametrize("old, new, title", [
    ("toEqual([1])", "toBeDefined()", "lists notes"),
    ("[1, 2]", "[1]", "accepts %s"),  # a case less in the table
])
def test_changed_test_is_reported_unless_the_plan_lists_it(old, new, title):
    result = compare(old, new)
    assert result["changed_tests"] == [f"{FILE}::{title}"]
    assert result["changed_test_setup"] == [] and guardrails.violations(result) == []
    listed = {"existing_tests_to_change": [{"file": FILE, "title": title, "why": "new rule"}]}
    same_title_elsewhere = {"existing_tests_to_change": [{"file": "api/src/x.test.ts", "title": title, "why": "x"}]}
    assert guardrails.unplanned_test_edits(result, listed) == []
    assert guardrails.unplanned_test_edits(result, same_title_elsewhere) == [f"{FILE}::{title}"]


def test_changed_setup_is_reported():
    result = compare("reset();", "vi.mock('./list');")
    assert result["changed_test_setup"] == [FILE] and result["changed_tests"] == []
    assert f"helpers, imports): {FILE}" in guardrails.format_result(result)


def test_adding_a_test_changes_no_other_test():
    result = compare("  it.each", '  it("is new", () => {});\n\n  // a note\n  it.each')
    assert result["added_tests"] == [f"{FILE}::is new"]
    assert not (result["changed_tests"] or result["changed_test_setup"] or guardrails.violations(result))


def test_deleting_one_of_two_tests_with_the_same_title_is_a_violation():
    twice = 'it("works", () => { a(); });\nit("works", () => { b(); });\n'
    result = guardrails.check({FILE: twice}, {FILE: 'it("works", () => { a(); });\n'})
    assert result["removed_tests"] == [f"{FILE}::works #2"]


@pytest.mark.parametrize("old, new, modifier", [
    ('it("lists', 'it.skip("lists', "skip"),
    ('it("lists', 'it.only("lists', "only"),
    ('it("lists', 'it.concurrent\n    .skip("lists', "skip"),
    ('it("lists notes", () => { expect(list()).toEqual([1]); })', 'it.todo("lists notes")', "todo"),
    ('describe("notes"', 'describe.skip("notes"', "skip"),
    ('it("lists', 'it.skipIf(true)("lists', "skipIf"),
    ('it("lists', 'it.runIf(false)("lists', "runIf"),
    ('it("lists', 'it.fails("lists', "fails"),
    ('it("lists', 'it["skip"]("lists', "it[...]"),
    ('"lists notes", () =>', '"lists notes", { skip: true }, () =>', "skip"),
    ('"lists notes", () => {', '"lists notes", ({ skip }) => { skip();', "skip"),
    ('"lists notes", () => {', '"lists notes", (context) => { context.skip();', "skip"),
])
def test_disabled_tests_are_violations(old, new, modifier):
    result = compare(old, new)
    assert result["removed_tests"] == []  # still the same test
    assert any(entry.endswith(f"({modifier})") for entry in result["disabled_tests"])
    assert "skipped, focused" in guardrails.violations(result)[0]


def test_only_newly_disabled_tests_count():
    skipped = TESTS.replace('it("lists', 'it.skip("lists')
    assert compare("reset();", "reset(1);", before=skipped)["disabled_tests"] == []
    assert compare("it.skip", "it", before=skipped)["disabled_tests"] == []
    moved = compare("test('deletes", "test.skip('deletes", before=skipped)
    assert moved["disabled_tests"] == [f"{FILE}:5 (skip)"]
    added = guardrails.check({}, {FILE: skipped})
    assert added["disabled_tests"] == [f"{FILE}:4 (skip)"]


def test_the_words_alone_are_not_violations():
    harmless = 'expect("it.skip(1)").toBe(1); /* it.only */ page({ skip: 20 }); const only = 1;'
    assert compare("reset();", harmless)["disabled_tests"] == []


def test_scanner_reads_strings_templates_and_regular_expressions():
    tricky = r"""
it('it\'s "fine"', () => { expect(/[/"'`(]\/(/.test("(")).toBe(a / b / c); });
it(`of ${user.name({ a: `}` })} x`, () => { expect(`${{ a: "}" }.a} it("fake", 1)`).toBe("\\"); });
it.each<{ a: () => void }>([{ a() {} }])("typed", () => {});
it.each`
  a | b
  ${1} | ${")"}
`("table $a", () => {});
it(titles[0, 1], () => {});
const pattern = /x/.test("not a test");
const withUser = test.extend({ user: 1 });
"""
    assert list(guardrails.find_all_tests({FILE: tricky})[0]) == [f"{FILE}::{t}" for t in (
        "it's \"fine\"", "of ${user.name({ a: `}` })} x", "typed", "table $a", "titles[0, 1]")]


@pytest.mark.parametrize("broken", ["it('a', () => {", "it('a\n', 1)", "it(`a", "it('a', [)]", "/* it('a')", ")"])
def test_unreadable_test_file_blocks_the_change(broken):
    result = guardrails.check({FILE: TESTS}, {FILE: broken})
    assert len(result["unreadable_tests"]) == 1 and len(result["removed_tests"]) == 3
    assert any("cannot read" in problem for problem in guardrails.violations(result))


def test_the_repositorys_own_tests_are_readable():
    tests, _, unreadable = guardrails.find_all_tests(guardrails.snapshot(roles.REPO))
    assert unreadable == []
    assert "api/src/app.test.ts::does not allow another user to read or delete a note" in tests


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
    tickets = [p for p in (roles.REPO / "tickets").rglob("*.md") if re.fullmatch(r"NL-\d+\.md|TEMPLATE\.md", p.name)]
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
    monkeypatch.setattr(factory_run, "run_checks", lambda folder: (True, f"printed {FAKE_TOKEN}"))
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
