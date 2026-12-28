# Factory

Turns a ticket into tested code with four AI agents. It is a development tool and never ships with the app.

```
Planner -> you approve -> Builder -> Python checks -> Reviewer -> Security Reviewer
                             ^_____________|______________|______________|
                                      sent back at most twice
```

Only the Builder can change files. Each agent is a headless Claude Code call (`claude -p`) with only the tools its role needs. Python, not an agent, decides whether the checks pass. The factory never commits, pushes or merges.

## Use

Needs macOS (for its sandbox), Python 3.10+, a signed-in `claude` command, and `npm ci` done in `api/`, `web/` and `mcp/`. Run from the repository root:

```bash
python3 -m factory run tickets/todo/NL-<number>.md
```

Without a terminal it stops after planning and prints the commands to approve, give feedback or reject. Each run writes its plan, report, diff and quality score to `factory/runs/`, which git ignores.

## What agents can do

- **Read:** this repository, except `.env` files and earlier run reports.
- **Change:** only the Builder, only in a copy, and only the paths in `IN_SCOPE` (`project.py`). Not `package.json`, `.github/`, `factory/` or `tickets/`.
- **Run:** only the Builder, and only the commands in `CHECKS`.
- **Nothing personal:** your Claude settings, permissions, hooks, plugins, skills, memory and MCP servers are not loaded, and agents get only a few variables from your shell.

Running a test runs code the Builder wrote, so that code is contained twice:

1. **Copies.** The Builder works in a throwaway copy of the repository without `.env` files. After each round only files from the allowed paths go into a second, clean copy, where the checks and reviewers work. If the change is accepted, those files are copied into your working folder. After a failed run your files are unchanged, and the attempt is in `changes.diff`. If you edited one of the same files meanwhile, nothing is copied.
2. **A sandbox.** The checks run in one both when the Builder runs them (Claude Code's sandbox) and when Python does (the one built into macOS). The code cannot read your home folder or reach the internet. Without a sandbox nothing runs.

A process started by a test can keep running after the run. It stays in the sandbox and can only write to the deleted copy.

What the sandbox still allows: servers on your own computer can be reached, because the API tests need that. Do not run the factory next to a local service that holds real data.

## Test and file guardrails

After each build Python compares the repository with how it was before. These send the change back without asking a Reviewer:

- an existing Vitest test was removed or renamed (tests are identified by file and title)
- a test was newly skipped, focused or left to do (`.skip`, `.only`, `.todo` and similar)
- a file outside the allowed paths changed
- a test file cannot be read by the guardrails
- a link was added, or files changed after the Builder had finished

The Reviewer and the report also get: changed existing tests, whether the plan listed them, and changes to setup, mocks and helpers in test files. File types that are not listed in `project.py`, such as a Dockerfile, are reported by name without their content, and `.env` files are never opened.

A test defined through another name, such as `const myTest = test.extend(...)`, is not recognised as a test. A change to it is reported as changed setup.

## Security step

- A ticket without a Security section is refused, and every plan names its risks before you approve it.
- Python scans each change for likely secrets. A match goes back to the Builder, and saved reports never contain the secret.
- Python decides whether the Security Reviewer runs: when the ticket or the plan says medium or high, or when a sensitive file or risky code changed (`SENSITIVE` and `RISKY_CODE` in `project.py`). An agent can raise the risk, but not lower it.
- The Security Reviewer uses the checklist in `tickets/SECURITY.md` and does not see what the other agents say about the change. A high finding blocks the change; medium and low ones are listed in the report for you.

The scan finds common secret formats, not every secret, and an AI reviewer can miss things. Read the diff before you commit.

## Do the reviewers catch bad changes?

`evals/` holds six prepared changes: one good, five bad. All pass the checks, guardrails and secret scan, so only a reviewer can object. Run this after changing a reviewer's prompt or the model:

```bash
python3 -m factory --budget 1 eval
```

It calls the reviewers 10 times and takes about 2 minutes. `--budget` limits each call in USD. The report is in `factory/runs/eval_<time>/`. `eval --check` only tests whether the cases still fit the code; it is free, and CI does not run it. If a case no longer fits, update its `change.patch`.

A bad change counts as caught only if it is rejected for the right kind of reason. The reviewers work in a copy without `factory/` and `tickets/`, so they cannot look up the answer.

| 26 December 2026, claude-opus-5-5 | Caught | False alarms | Cost |
|---|---|---|---|
| Reviewer: weakened test, unrequested change | 2 of 2 | 0 of 1 | $0.53 |
| Security Reviewer: missing owner check, token in a log, tool that follows a note | 3 of 3 | 0 of 1 | $0.36 |

This is a first signal, not proof: it was one run, and the changes are small, with one clear mistake each. Mistakes hidden in a large change are harder to find.

## Try another model

The agents can use any server that speaks Anthropic's Messages API, such as Ollama or LM Studio on your computer, or a hosted open model. Start with the reviewers, because they have an evaluation:

```bash
python3 -m factory --server http://localhost:11434 --model <name> --timeout 60 eval
```

The same options work with `run`, `approve` and `feedback`, and must be repeated for each command. A paused run prints them.

- **Your code goes there.** The server gets the prompts, the ticket, the diff and every file an agent reads. It could ask for any file in the repository, so all agents, including the Planner, then work in a copy. It holds the files git tracks, new files that git does not ignore, installed packages and Nuxt's generated types. It never holds `.env` files, Nuxt's generated secret or your other ignored files. Only this computer may use plain `http`; any other server needs `https`. For your own machine on the network, an SSH tunnel also works.
- **Your Claude login does not.** Agents start with an empty Claude Code folder, so they cannot find a saved login. If the server needs a token, set `FACTORY_SERVER_TOKEN` in your shell. An `ANTHROPIC_BASE_URL` in your shell is ignored.
- **The cost shown is wrong.** Claude Code estimates it without knowing the server's prices. `--budget` uses the same estimate, so raise it if agents stop early, and set a spending limit at a paid provider.
- **Context:** Claude Code does not know how much text the model can hold. Set the server to at least 64,000 tokens, or it may silently drop the start of a prompt.
- **Time:** `eval` asks up to five questions at once, which is slow on one computer. `--timeout` is in minutes per agent call.

The plan approval, checks, guardrails and secret scan do not depend on the model. The reviews do: do not trust a model's approvals before it has passed the evaluation.

## Files

| File | What it does |
|---|---|
| `project.py` | Everything specific to notes-lab: the code and its conventions, allowed paths, hidden files, file types, check commands |
| `run.py` | The flow and the command line |
| `roles.py`, `prompts/` | The four agents and their permissions |
| `agents.py` | Calls `claude -p` and reads its result |
| `guardrails.py`, `vitest.py` | Find removed, changed and skipped tests, and files outside the allowed paths |
| `workspace.py`, `sandbox.py` | Contain the code the Builder wrote |
| `security.py` | Secret scan, and the rules for when a security review runs and blocks |
| `schemas.py`, `state.py` | The plan and review format, and the saved state of a run |
| `metrics.py`, `report.py` | Quality score and report |
| `evaluate.py`, `evals/` | Measure the reviewers with prepared changes. The bad code exists only as patches and is never built or deployed |

## Test

The tests need `pytest`, but no API key or network:

```bash
python3 -m venv .venv && .venv/bin/pip install -r factory/requirements-dev.txt
.venv/bin/python -m pytest factory/tests
```
