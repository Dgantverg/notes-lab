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

## Do the plans cover what a human had to add?

`planner_evals/` holds nine past tickets. Run this before and after changing the Planner's prompt or the model, and compare the two reports:

```bash
python3 -m factory --budget 2 eval planner
```

Each ticket is planned three times in a copy of the code it started from. A judge, an agent without tools, then compares each plan with the **points**: the corrections the human had to make in the real run. Every point is covered, asked as an open question, or missed. The judge must quote the plan, and Python rejects a quote that is not in it.

- `--repeat 1` is a cheaper first try. `--check` is free and only tests whether the cases can be used.
- `--judge` tests the judge itself with plans whose answers are known: the first plans of the real runs, and written plans that cover every point. Run it after changing `prompts/judge.md` or a point.
- The report is in `factory/runs/eval_planner_<time>/`. It names the model, the commit, a hash of both prompts and a hash of the cases. Only compare reports with the same hash of the cases.
- NL-18 and NL-25 are **held out**: their results are shown separately. Do not write a prompt for them, or nothing is left to test the prompt on. NL-17 has no points: it shows whether a new prompt makes simple plans worse.

The baseline for later changes, with the three rules added in NL-32, next to the prompt before them:

| claude-opus-5-5, three repeats | Covered with the rules (2 January 2027) | Per repeat | Covered before (1 January 2027) | Per repeat |
|---|---|---|---|---|
| NL-6, NL-8, NL-12, NL-14, NL-16, NL-23 | 19 of 30 | 7, 6, 6 of 10 | 3 of 30 | 2, 0, 1 of 10 |
| NL-18, NL-25 (held out) | 13 of 36 | totals only | 8 of 36 | 3, 3, 2 of 12 |
| Total | 32 of 66 | | 11 of 66 | |

No plan or judgement failed, and no plan was `blocking`. Without the held-out cases, plans had 3.8 open questions on average (4.0 before). Planner's prompt: `1ba6c8966c5c` (before: `b5980f7aa5cf`), judge's prompt: `34fe677b271d`, cases: `9e06e972e18c`.

In its own test the judge was right 44 of 44 times ($1.23). One point of NL-25 was made clearer after that, and its written plan was corrected. Tested again on NL-25 alone, the judge was right every time.

Limits:

- There are only 22 points, ten of them not held out, and plans differ from run to run. A change smaller than the spread between repeats says nothing.
- A point comes from one real plan. A new plan with another design may not need it, and still counts as missed if it does not say so. A point that is only partly covered counts as missed too.
- The judge's known plans are clear cases. Real plans can be less clear, so read the quotes.
- The copy has no installed packages, so the Planner cannot look into them as it can in a real run. It gets today's prompt, including today's description of the code, with the old code.
- It needs the full git history; a shallow clone has no old commits.

### Add a case

1. Take a finished run in `factory/runs/`. New runs save their starting `commit` in `state.json`. If `uncommitted_changes` is true, check that the commit alone has the code the Planner saw.
2. Create `planner_evals/NL-<number>/` with `ticket.md` (`ticket_text` from `state.json`, because the ticket may have been edited since), `first_plan.json` (the first plan) and `case.json`:
   ```json
   { "ticket_path": "tickets/todo/NL-1.md", "commit": "<full hash>", "held_out": false, "points": [{ "text": "..." }] }
   ```
3. Write one point per correction in the human's feedback or approval note. Leave out proposals the human only confirmed, and matters of taste no plan could know. A test the human asked for together with a correction belongs to that correction. If the first plan already asked about a point, add `"first_plan": "asked"`.
4. Write `covering_plan.json`: the first plan, changed so that it covers every point in other words. A case without points does not need it.
5. Read every file for personal data and secrets: this repository is public. Then run `eval planner --check`, `eval planner --judge` and the tests.

## Improve the Planner's prompt

```bash
python3 -m factory improve planner
```

Proposes a few general rules for `prompts/planner.md` and measures whether plans get better with them. Nothing is trained, and nothing outside `factory/runs/` changes: you decide and commit.

1. **Baseline.** It uses the newest complete report of `eval planner` with the same prompts, cases and model, and three repeats. Without one it stops before any agent starts. With `--model`, give the full name from the report, not a short one such as `opus`.
2. **Proposal.** The Improver, an agent without tools, gets the Planner's prompt, and the points of the cases that are not held out with what the baseline plans did about them. It never sees the held-out cases.
3. **Checks.** Python adds the rules to the end of the prompt's numbered list and changes no existing text. It rejects a rule that is based on fewer than two cases or names a ticket, file or function from a case. At most four rules and 1,500 characters are added.
4. **First measurement,** about $10: the cases that are not held out, three times each. The worst repeat must cover more points than the best one of the baseline. The control may have no `blocking` plan, and plans may have at most two more open questions on average.
5. **Second measurement,** about $5, only after passing the first: the held-out cases. All repeats together must cover at least as many points as before.

The verdict is **better**, **not better**, **only better on its own examples** or **not measurable**. The last one means that a plan or judgement failed, that the model was not the one of the baseline, or that no rule could be used.

`factory/runs/improve_<time>/` holds `report.md`, `rules.json`, `planner.diff` and `answers.json`. Held-out cases appear only as totals. Before you apply a proposal, read:

- **the rules:** would they help with a ticket that is not among the cases? Python cannot recognise every rule that only repeats an answer.
- **the quotes of newly covered points:** the judge can be too generous.
- **the points that got worse,** which come first.

Then apply it, run the tests and commit it yourself:

```bash
git apply factory/runs/improve_<time>/planner.diff
```

Limits:

- It measures past corrections, not whether a plan is better in every way. Compare a new plan with an old one before you rely on the prompt.
- Each use makes the held-out cases a little less independent, because you keep what does well on them. After about three candidates, replace them with new cases.
- It proposes one candidate per call and never repeats by itself. After a changed prompt, another call needs a new baseline.

### First use (NL-32, 2 January 2027)

The verdict was **better**, and a person agreed to add all three rules unchanged. They are rules 9 to 11 in `prompts/planner.md`: plan for steps that fail, reset state that lives too long, and test what must not happen. It cost $15.51. The numbers are in the baseline above. Comparing the new plans with the old ones also showed:

- Every new plan still names its security risks, at the same level as before, and none changes more existing tests.
- Rule 11 can add work nobody asked for. In 3 of 6 plans for NL-8 and NL-17, updating a note would also reject unknown fields. Each plan raised it as a question, so look for this when you approve a plan.
- Plans are about 16% longer and cost about 12% more ($0.43 instead of $0.38). The simple NL-17 has 2 or 3 open questions instead of 0 or 1.
- One point got worse, from 2 of 3 to 1 of 3: text in an open form survives a refresh of the list (NL-23). Three other points of NL-23 are still never covered.

The real test is the next factory run, NL-26, because no rule was written for it. Count the corrections its first plan needs, without proposals that are only confirmed, and write the number here. Also note work the plan added that the ticket does not ask for. Earlier first plans needed 8 (NL-25), 4 (NL-18), 4 (NL-23), 2 (NL-12) and 1 (NL-6, NL-8, NL-14, NL-16).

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
| `roles.py`, `prompts/` | The four agents, the judge and their permissions |
| `agents.py` | Calls `claude -p` and reads its result |
| `guardrails.py`, `vitest.py` | Find removed, changed and skipped tests, and files outside the allowed paths |
| `workspace.py`, `sandbox.py` | Contain the code the Builder wrote |
| `security.py` | Secret scan, and the rules for when a security review runs and blocks |
| `schemas.py`, `state.py` | The plan and review format, and the saved state of a run |
| `metrics.py`, `report.py` | Quality score and report |
| `evaluate.py`, `evals/` | Measure the reviewers with prepared changes. The bad code exists only as patches and is never built or deployed |
| `evaluate_planner.py`, `planner_evals/` | Measure the Planner with past tickets |

## Test

The tests need `pytest`, but no API key or network:

```bash
python3 -m venv .venv && .venv/bin/pip install -r factory/requirements-dev.txt
.venv/bin/python -m pytest factory/tests
```
