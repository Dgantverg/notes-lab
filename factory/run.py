"""Ticket -> tested code.

    Planner -> human approval -> Builder -> checks -> Reviewer -> Security Reviewer
    (failed checks or review findings send the work back to the Builder)

Usage, from the repository root:
    python3 -m factory run tickets/todo/NL-<number>.md
    python3 -m factory approve factory/runs/<run> [--note "..."]
    python3 -m factory feedback factory/runs/<run> "change the plan like this"
    python3 -m factory reject factory/runs/<run> --reason "..."
    python3 -m factory metrics factory/runs/<run>
    python3 -m factory eval [--check]
    python3 -m factory eval planner [--repeat 3] [--judge | --check]
    python3 -m factory improve planner

`run` asks for approval in the terminal when it has one. Without a terminal
(e.g. started from a chat or CI) it stops after planning and prints the
command to resume. The factory never commits, pushes or merges.
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from . import agents, project, roles, sandbox, security, workspace
from . import state as st
from .guardrails import check, diff_snapshots, format_result, snapshot, violations
from .metrics import compute_metrics, render_metrics
from .report import render_plan, render_review, render_security, write_report

REPO = Path(__file__).resolve().parent.parent
RUNS = REPO / "factory" / "runs"
COMMAND = "python3 -m factory"


def rel(path: Path) -> Path:
    """Path relative to the repo when possible, for shorter messages."""
    return path.relative_to(REPO) if path.is_relative_to(REPO) else path


# --- helpers the tests replace -------------------------------------------------


def run_check(command: str, folder: Path, timeout_s: int = 300) -> tuple[bool, str]:
    """Run one check in the sandbox: it runs code the Builder wrote."""
    with tempfile.TemporaryDirectory() as temp:
        try:
            proc = subprocess.run(
                sandbox.wrap(shlex.split(command), folder, Path(temp)), cwd=folder, env=sandbox.check_env(Path(temp)),
                capture_output=True, text=True, timeout=timeout_s, stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return False, f"stopped after {timeout_s} seconds"
    return proc.returncode == 0, proc.stdout + proc.stderr


def run_checks(folder: Path, commands: Sequence[str] | None = None) -> tuple[bool, str]:
    """Run the checks in `folder` ourselves, by default all of them. Returns (all passed, one line per check plus the output of failures)."""
    results, failures = [], []
    for command in project.CHECKS if commands is None else commands:
        passed, text = run_check(command, folder)
        results.append(f"{'pass' if passed else 'FAIL'}  {command}")
        if not passed:
            tail = text.strip().splitlines()[-25:]
            failures.append(f"\n$ {command}\n" + "\n".join(tail))
    return not failures, "\n".join(results + failures)


def reviewer_checks(guardrails_text: str, output: str) -> str:
    """What the Reviewer is told about the automatic checks. It is only asked when they pass."""
    return f"{guardrails_text}\n- Typechecks and tests: pass\n```\n{output}\n```"


def is_interactive() -> bool:
    return sys.stdin.isatty()


# --- steps ----------------------------------------------------------------------


def _agent_opts(args) -> dict:
    return {"max_budget_usd": args.budget, "model": args.model, "server": args.server,
            "timeout_s": round(args.timeout * 60)}


def resume_command(args) -> str:
    """The command that continues a paused run with the same model and server."""
    options = []
    if args.server:
        options = ["--server", args.server, "--model", args.model, "--timeout", f"{args.timeout:g}"]
    return " ".join([COMMAND, *map(shlex.quote, options)])


def do_plan(run_dir: Path, state: dict, args) -> None:
    version = len(state["plans"]) + 1
    print(f"[planner] writing plan v{version} ...", flush=True)
    st.set_status(state, "planning")
    # Another server decides what the Planner reads, so it gets a copy without your private files.
    with workspace.copy(REPO) if args.server else nullcontext(REPO) as folder:
        result = roles.plan(state["ticket"], state["ticket_text"], state["plans"], cwd=folder, **_agent_opts(args))
    st.add_agent(state, result, f"planner v{version}")

    if result.is_error or not result.structured:
        st.set_status(state, "failed")
        state["failure_reason"] = f"Planner failed: {result.text[:300]}"
        st.log(state, "planner", state["failure_reason"])
        st.save(run_dir, state)
        return

    plan = result.structured
    state["plans"].append({"version": version, "plan": plan, "feedback_after": None})
    st.log(state, f"planner v{version}", f"ambiguity={plan['ambiguity']}, {len(plan['conflicts'])} conflict(s), "
           f"{len(plan['open_questions'])} open question(s)")
    st.set_status(state, "awaiting_approval")
    (run_dir / "plan.md").write_text(security.redact(f"# Plan for {state['ticket']}\n\n" + render_plan(plan, version)))
    st.save(run_dir, state)
    print(f"[planner] done (${result.cost_usd:.4f}). Plan: {rel(run_dir / 'plan.md')}")


def approve(run_dir: Path, state: dict, note: str | None) -> str | None:
    """Record approval. Returns an error message if the plan cannot be approved as is."""
    if state["status"] != "awaiting_approval":
        return f"Run is '{state['status']}', not awaiting approval."
    plan = st.current_plan(state)
    if plan["ambiguity"] == "blocking" and not (note and note.strip()):
        return (
            "This plan is marked ambiguity=blocking. Approve it with a --note that settles the "
            "open questions, or send feedback for a revised plan."
        )
    state["approval"] = {
        "decision": "approved",
        "by": "human",
        "note": note,
        "time": st.now(),
        "plan_version": state["plans"][-1]["version"],
    }
    st.set_status(state, "approved")
    st.log(state, "human approval", f"approved plan v{state['plans'][-1]['version']}" + (f": {note}" if note else ""))
    st.save(run_dir, state)
    return None


def reject(run_dir: Path, state: dict, reason: str) -> None:
    state["approval"] = {
        "decision": "rejected",
        "by": "human",
        "note": reason,
        "time": st.now(),
        "plan_version": state["plans"][-1]["version"] if state["plans"] else 0,
    }
    st.set_status(state, "rejected")
    st.log(state, "human approval", f"rejected: {reason}")
    st.save(run_dir, state)
    write_report(run_dir, state)


def feedback(run_dir: Path, state: dict, text: str, args) -> None:
    state["plans"][-1]["feedback_after"] = text
    st.log(state, "human feedback", text)
    st.save(run_dir, state)
    do_plan(run_dir, state, args)


def build_loop(run_dir: Path, state: dict, args) -> None:
    """Build in a copy of the repository, and copy the changes back only if they are accepted."""
    approval = state["approval"] or {}
    # Not an assert: `python -O` removes those.
    if state["status"] != "approved" or approval.get("decision") != "approved":
        raise PermissionError("the Builder never runs without human approval")
    st.set_status(state, "building")
    print("[factory] copying the repository ...", flush=True)
    with workspace.copies(REPO) as (work, clean):
        baseline = snapshot(clean)
        build_rounds(run_dir, state, args, work, clean, baseline)
        if state["status"] == "done":
            conflicts = workspace.apply(clean, REPO, state["guardrails"]["changed_files"], baseline)
            if conflicts:
                st.set_status(state, "failed")
                state["failure_reason"] = (
                    f"accepted, but you changed the same files meanwhile: {', '.join(conflicts)}. "
                    "Nothing was copied; the change is in changes.diff"
                )
    st.save(run_dir, state)


def build_rounds(run_dir: Path, state: dict, args, work: Path, clean: Path, baseline: dict[str, str]) -> None:
    """Builder -> checks -> Reviewer -> Security Reviewer, sending the work back up to max_rounds times."""
    plan = st.current_plan(state)
    note = state["approval"]["note"]
    opts = _agent_opts(args)

    send_back: str | None = None
    diff = ""
    copied: set[str] = set()  # files that may differ between `clean` and the original
    max_builds = 1 + args.max_rounds

    for round_no in range(1, max_builds + 1):
        print(f"[builder] round {round_no} ...", flush=True)
        state["security"] = None
        built = roles.build(state["ticket"], state["ticket_text"], plan, note, round_no, send_back, diff,
                            cwd=work, **opts)
        st.add_agent(state, built, f"builder r{round_no}")
        st.log(state, f"builder r{round_no}", "error: " + built.text[:200] if built.is_error else "finished")

        after = snapshot(work)
        diff = security.redact(diff_snapshots(baseline, after))
        result = check(baseline, after)
        state["guardrails"] = result
        state["guardrails_text"] = format_result(result, plan)
        problems = violations(result)
        in_scope = {name for name in result["changed_files"] if name not in result["out_of_scope"]}
        linked = set(workspace.links(work, in_scope))
        if linked:
            problems.append("Links are not allowed: " + ", ".join(sorted(linked)))
        # Files changed in an earlier round and restored in this one are copied too.
        copied |= in_scope
        workspace.transfer(work, clean, sorted(copied - linked))
        if not problems and snapshot(clean) != after:
            problems.append("Files changed after the Builder had finished, by a process its code left running")

        passed, output = run_checks(clean)
        output = security.redact(output)
        state["final_tests"] = {"passed": passed, "output": output}
        st.log(state, f"checks r{round_no}", f"checks {'pass' if passed else 'FAIL'}"
               + (f"; {'; '.join(problems)}" if problems else ""))
        print(f"[checks] {'pass' if passed else 'FAIL'}" + (f", {len(problems)} violation(s)" if problems else ""))
        st.save(run_dir, state)

        if built.is_error and not diff:
            send_back = f"The previous round ended with an error and changed nothing:\n{built.text[:1000]}"
            continue
        if not passed or problems:
            send_back = "\n".join(problems)
            if not passed:
                send_back += f"\nThe checks fail:\n```\n{output}\n```"
            continue

        print(f"[reviewer] round {round_no} ...", flush=True)
        reviewed = roles.review(
            state["ticket"], state["ticket_text"], plan, note, diff, reviewer_checks(state["guardrails_text"], output),
            cwd=clean, **opts
        )
        st.add_agent(state, reviewed, f"reviewer r{round_no}")
        verdict = (reviewed.structured or {}).get("verdict")
        st.log(state, f"reviewer r{round_no}", verdict or f"error: {reviewed.text[:200]}")
        print(f"[reviewer] {verdict or 'error'}")
        st.save(run_dir, state)

        if verdict == "approve":
            send_back = security_step(run_dir, state, round_no, diff, clean, opts)
            if send_back:
                continue
            break
        if verdict is None:
            st.set_status(state, "failed")
            state["failure_reason"] = "Reviewer gave no verdict"
            break
        send_back = "The Reviewer requested changes:\n" + render_review(reviewed.structured)
    else:
        st.set_status(state, "failed")
        state["failure_reason"] = f"not accepted after {max_builds} build round(s)"

    (run_dir / "changes.diff").write_text(diff)
    st.save(run_dir, state)


def security_step(run_dir: Path, state: dict, round_no: int, diff: str, clean: Path, opts: dict) -> str | None:
    """Review the security of an accepted change, unless Python finds no reason to.

    Returns what the Builder must fix, or None when the run is over (done or failed).
    """
    plan = st.current_plan(state)
    reason = security.review_reason(state["ticket_text"], plan, state["guardrails"]["changed_files"], diff)
    state["security"] = {"reason": reason, "review": None}
    if reason is None:
        st.log(state, f"security r{round_no}", "skipped: low risk and nothing sensitive changed")
        print("[security] skipped (low risk)")
        st.set_status(state, "done")
        st.save(run_dir, state)
        return None

    print(f"[security] round {round_no}: {reason} ...", flush=True)
    result = roles.review_security(
        state["ticket"], state["ticket_text"], plan["security"]["risks"], state["approval"]["note"], diff, reason,
        cwd=clean, **opts
    )
    st.add_agent(state, result, f"security r{round_no}")
    review = result.structured
    state["security"]["review"] = review
    problem = None
    if result.is_error or not review:  # no answer is not an approval
        st.set_status(state, "failed")
        state["failure_reason"] = "Security Reviewer gave no verdict"
        outcome = f"error: {security.redact(result.text)[:200]}"
    elif security.is_blocked(review):
        outcome = "changes_requested"
        problem = "The Security Reviewer requested changes:\n" + render_security(review)
    else:
        st.set_status(state, "done")
        outcome = f"approve, {len(review['findings'])} open finding(s)"
    st.log(state, f"security r{round_no}", outcome)
    print(f"[security] {outcome}")
    st.save(run_dir, state)
    return problem


def finish(run_dir: Path, state: dict) -> int:
    files = "\n".join((state["guardrails"] or {}).get("changed_files", [])) or "(no changes)"
    report = write_report(run_dir, state, files)
    metrics = compute_metrics(state)
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    print(f"[metrics] score {metrics['score']}/100, cost ${metrics['total_cost_usd']:.2f}")
    print(f"[report] {rel(report)} (status: {state['status']})")
    return 0 if state["status"] == "done" else 1


def gate(run_dir: Path, state: dict, args) -> int:
    """The human approval step. Interactive with a terminal, otherwise pause."""
    while state["status"] == "awaiting_approval":
        if not is_interactive():
            write_report(run_dir, state)
            command = resume_command(args)
            print(
                "\nWaiting for human approval. Read the plan, then run one of:\n"
                f"  {command} approve {rel(run_dir)} [--note \"...\"]\n"
                f"  {command} feedback {rel(run_dir)} \"what to change\"\n"
                f"  {command} reject {rel(run_dir)} --reason \"...\""
            )
            return 0

        print("\n" + (run_dir / "plan.md").read_text())
        line = input("[a]pprove / [f]eedback / [r]eject / [l]ater? (you may type the note or reason "
                     "on the same line, e.g. 'a keep convert() exact') ").strip()
        choice, _, inline = line.partition(" ")
        choice, inline = choice.lower()[:1], inline.strip()
        if choice == "a":
            note = inline or input("Approval note (press Enter for none): ").strip() or None
            error = approve(run_dir, state, note)
            if error:
                print(error)
        elif choice == "f":
            feedback(run_dir, state, inline or input("Feedback for the Planner: ").strip(), args)
        elif choice == "r":
            reject(run_dir, state, inline or input("Reason: ").strip() or "(no reason given)")
        elif choice == "l":
            return gate_pause(run_dir, state, args)

    if state["status"] == "approved":
        build_loop(run_dir, state, args)
    return finish(run_dir, state)


def gate_pause(run_dir: Path, state: dict, args) -> int:
    write_report(run_dir, state)
    print(f"Paused. Resume with: {resume_command(args)} approve|feedback|reject {rel(run_dir)}")
    return 0


# --- commands -------------------------------------------------------------------


def cmd_run(args) -> int:
    ticket_path = args.ticket if args.ticket.is_absolute() else REPO / args.ticket
    ticket = ticket_path.relative_to(REPO).as_posix() if ticket_path.is_relative_to(REPO) else str(ticket_path)
    ticket_text = ticket_path.read_text()
    if security.ticket_risk(ticket_text) is None:
        print(f"{ticket} needs a '## Security' section with a line like '**Risk:** Low'. See tickets/TEMPLATE.md.",
              file=sys.stderr)
        return 2
    run_dir = RUNS / f"{ticket_path.stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    state = {**st.new_state(ticket, ticket_text), **workspace.code_version(REPO)}
    st.save(run_dir, state)
    do_plan(run_dir, state, args)
    if state["status"] == "failed":
        return finish(run_dir, state)
    return gate(run_dir, state, args)


def _load(args) -> tuple[Path, dict]:
    run_dir = args.run_dir if args.run_dir.is_absolute() else REPO / args.run_dir
    return run_dir, st.load(run_dir)


def cmd_approve(args) -> int:
    run_dir, state = _load(args)
    error = approve(run_dir, state, args.note)
    if error:
        print(error, file=sys.stderr)
        return 2
    build_loop(run_dir, state, args)
    return finish(run_dir, state)


def cmd_feedback(args) -> int:
    run_dir, state = _load(args)
    if state["status"] != "awaiting_approval":
        print(f"Run is '{state['status']}', not awaiting approval.", file=sys.stderr)
        return 2
    feedback(run_dir, state, args.text, args)
    return gate(run_dir, state, args)


def cmd_reject(args) -> int:
    run_dir, state = _load(args)
    if state["status"] != "awaiting_approval":
        print(f"Run is '{state['status']}', not awaiting approval.", file=sys.stderr)
        return 2
    reject(run_dir, state, args.reason)
    print(f"[report] rejected; nothing was built. {run_dir / 'report.md'}")
    return 0


def cmd_metrics(args) -> int:
    for run_dir in args.run_dirs:
        run_dir = run_dir if run_dir.is_absolute() else REPO / run_dir
        metrics = compute_metrics(st.load(run_dir))
        (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
        print(f"## {rel(run_dir)}\n\n{render_metrics(metrics)}")
    return 0


def cmd_eval(args) -> int:
    from . import evaluate, evaluate_planner  # they import this module

    try:
        if args.what == "planner":
            return evaluate_planner.evaluate(REPO, RUNS, _agent_opts(args), args.repeat or evaluate_planner.REPEAT,
                                             judge_only=args.judge, check_only=args.check)
        return evaluate.evaluate(REPO, RUNS, _agent_opts(args), args.check)
    except evaluate.CaseError as error:
        print(f"No agent was started. {error}", file=sys.stderr)
        return 2


def cmd_improve(args) -> int:
    from . import evaluate, improve  # they import this module

    try:
        return improve.improve(REPO, RUNS, _agent_opts(args))
    except evaluate.CaseError as error:
        print(f"No agent was started. {error}", file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factory", description="Ticket -> tested code pipeline.")
    parser.add_argument("--model", help="model for all agents (default: the default Claude model)")
    parser.add_argument("--server", metavar="URL",
                        help="use another server with Anthropic's Messages API, such as http://localhost:11434 "
                             f"(needs --model; token in {agents.SERVER_TOKEN})")
    parser.add_argument("--timeout", type=float, default=15, metavar="MINUTES", help="max minutes per agent call")
    parser.add_argument("--budget", type=float, default=2.0, help="max USD per agent call")
    parser.add_argument("--max-rounds", type=int, default=2,
                        help="how often the work may be sent back to the Builder")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="plan a ticket, ask for approval, then build and review")
    p.add_argument("ticket", type=Path)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("approve", help="approve the plan of a paused run and build it")
    p.add_argument("run_dir", type=Path)
    p.add_argument("--note", help="decisions the Builder must follow (required for blocking plans)")
    p.set_defaults(func=cmd_approve)

    p = sub.add_parser("feedback", help="send feedback to the Planner for a revised plan")
    p.add_argument("run_dir", type=Path)
    p.add_argument("text")
    p.set_defaults(func=cmd_feedback)

    p = sub.add_parser("reject", help="reject the plan; nothing is built")
    p.add_argument("run_dir", type=Path)
    p.add_argument("--reason", required=True)
    p.set_defaults(func=cmd_reject)

    p = sub.add_parser("metrics", help="recompute the quality score of finished runs")
    p.add_argument("run_dirs", type=Path, nargs="+")
    p.set_defaults(func=cmd_metrics)

    p = sub.add_parser("eval", help="measure the reviewers, or the Planner with `eval planner` (costs money)")
    p.add_argument("what", nargs="?", choices=["planner"],
                   help="plan past tickets again, instead of asking the reviewers about prepared bad changes")
    p.add_argument("--check", action="store_true", help="only check that the cases can be used; free")
    p.add_argument("--repeat", type=int, metavar="N", help="planner: how often each case is asked (default: 3)")
    p.add_argument("--judge", action="store_true", help="planner: test the judge with plans whose answers are known")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("improve", help="propose rules for the Planner's prompt and measure them; changes no prompt "
                                       "(costs money)")
    p.add_argument("what", choices=["planner"])
    p.set_defaults(func=cmd_improve)

    args = parser.parse_args(argv)
    if args.func is cmd_eval:
        if args.what != "planner" and (args.judge or args.repeat is not None):
            parser.error("--judge and --repeat need `eval planner`")
        if args.judge and args.check:
            parser.error("--judge and --check cannot be combined")
        if args.repeat is not None and args.repeat < 1:
            parser.error("--repeat must be at least 1")
    runs_agents = args.func in (cmd_run, cmd_approve, cmd_feedback, cmd_eval, cmd_improve)
    if project.OPEN_TICKETS and runs_agents:
        print(f"The factory cannot run agents yet. Open tickets: {', '.join(project.OPEN_TICKETS)} "
              "(see factory/project.py).", file=sys.stderr)
        return 2
    if not sandbox.available() and runs_agents:
        print("The factory only runs on macOS: it needs its sandbox to contain the Builder's code.", file=sys.stderr)
        return 2
    if args.server and runs_agents:
        problem = agents.server_problem(args.server, args.model)
        if problem:
            print(problem, file=sys.stderr)
            return 2
        print(f"[factory] model {args.model} on {args.server}: this server gets your code, and the cost shown "
              "is not what it charges")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
