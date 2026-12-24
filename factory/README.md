# Factory

Turns a ticket into tested code with three AI agents. It is a development tool and never ships with the app.

```
Planner (read-only) -> you approve -> Builder -> Python checks -> Reviewer (read-only)
                                        ^______________|______________|
                                         sent back at most twice
```

Each agent is a headless Claude Code call (`claude -p`) with only the tools its role needs. Python, not an agent, decides whether the checks pass. The factory never commits, pushes or merges.

> **Not ready for real tickets yet.** `run`, `approve` and `feedback` refuse to start until the tickets in `OPEN_TICKETS` (`project.py`) are done.

## Use

Needs Python 3.10+ and a signed-in `claude` command. Run from the repository root:

```bash
python3 -m factory run tickets/NL-6.md
```

Without a terminal it stops after planning and prints the commands to approve, give feedback or reject. Each run writes its plan, report, diff and quality score to `factory/runs/`, which git ignores.

## Files

| File | What it does |
|---|---|
| `project.py` | Everything specific to notes-lab: allowed paths, hidden files, file types, check commands |
| `run.py` | The flow and the command line |
| `roles.py`, `prompts/` | The three agents and their permissions |
| `agents.py` | Calls `claude -p` and reads its result |
| `guardrails.py` | Finds changed tests and files outside the allowed paths |
| `schemas.py`, `state.py` | The plan and review format, and the saved state of a run |
| `metrics.py`, `report.py` | Quality score and report |

## Test

The tests need `pytest`, but no API key or network:

```bash
python3 -m venv .venv && .venv/bin/pip install -r factory/requirements-dev.txt
.venv/bin/python -m pytest factory/tests
```
