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
python3 -m factory run tickets/NL-6.md
```

Without a terminal it stops after planning and prints the commands to approve, give feedback or reject. Each run writes its plan, report, diff and quality score to `factory/runs/`, which git ignores.

## What agents can do

- **Read:** this repository, except `.env` files and earlier run reports.
- **Change:** only the Builder, and only the paths in `IN_SCOPE` (`project.py`). Not `package.json`, `.github/`, `factory/` or `tickets/`.
- **Run:** only the Builder, and only the commands in `CHECKS`.
- **Nothing personal:** your Claude settings, permissions, hooks, plugins, skills, memory and MCP servers are not loaded, and agents get only a few variables from your shell.

Running a test runs code the Builder wrote. So the checks run in a sandbox, both when the Builder runs them (Claude Code's sandbox) and when Python does (the one built into macOS). In both, the code cannot read `.env` files or the rest of your home folder, reach the internet, or change the pipeline. Without a sandbox nothing runs.

What the sandbox still allows: servers on your own computer can be reached, because the API tests need that. Do not run the factory next to a local service that holds real data.

## Test and file guardrails

After each build Python compares the repository with how it was before. These send the change back without asking a Reviewer:

- an existing Vitest test was removed or renamed (tests are identified by file and title)
- a test was newly skipped, focused or left to do (`.skip`, `.only`, `.todo` and similar)
- a file outside the allowed paths changed
- a test file cannot be read by the guardrails

The Reviewer and the report also get: changed existing tests, whether the plan listed them, and changes to setup, mocks and helpers in test files. File types that are not listed in `project.py`, such as a Dockerfile, are reported by name without their content, and `.env` files are never opened.

A test defined through another name, such as `const myTest = test.extend(...)`, is not recognised as a test. A change to it is reported as changed setup.

## Security step

- A ticket without a Security section is refused, and every plan names its risks before you approve it.
- Python scans each change for likely secrets. A match goes back to the Builder, and saved reports never contain the secret.
- Python decides whether the Security Reviewer runs: when the ticket or the plan says medium or high, or when a sensitive file or risky code changed (`SENSITIVE` and `RISKY_CODE` in `project.py`). An agent can raise the risk, but not lower it.
- The Security Reviewer uses the checklist in `tickets/SECURITY.md` and does not see what the other agents say about the change. A high finding blocks the change; medium and low ones are listed in the report for you.

The scan finds common secret formats, not every secret, and an AI reviewer can miss things. Read the diff before you commit.

## Files

| File | What it does |
|---|---|
| `project.py` | Everything specific to notes-lab: the code and its conventions, allowed paths, hidden files, file types, check commands |
| `run.py` | The flow and the command line |
| `roles.py`, `prompts/` | The four agents and their permissions |
| `agents.py` | Calls `claude -p` and reads its result |
| `guardrails.py`, `vitest.py` | Find removed, changed and skipped tests, and files outside the allowed paths |
| `sandbox.py` | Contains the code the Builder wrote |
| `security.py` | Secret scan, and the rules for when a security review runs and blocks |
| `schemas.py`, `state.py` | The plan and review format, and the saved state of a run |
| `metrics.py`, `report.py` | Quality score and report |

## Test

The tests need `pytest`, but no API key or network:

```bash
python3 -m venv .venv && .venv/bin/pip install -r factory/requirements-dev.txt
.venv/bin/python -m pytest factory/tests
```
