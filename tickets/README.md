# Tickets

These tickets bring the agent pipeline (the "factory") into this repository, then use it to build features. NL-11 and NL-12 add an MCP server, so an AI assistant can work with the notes. The `factory/` folder does not exist until NL-2 is done.

| Ticket | Title | Depends on | Built by |
| --- | --- | --- | --- |
| [NL-1](NL-1.md) | Run web tests in CI | – | By hand |
| [NL-2](NL-2.md) | Import the pipeline core | – | Claude session |
| [NL-3](NL-3.md) | Add TypeScript guardrails | NL-2 | Claude session |
| [NL-4](NL-4.md) | Adapt prompts, permissions and checks | NL-2, NL-11 | Claude session |
| [NL-5](NL-5.md) | Run factory tests in CI | NL-2 | Claude session |
| [NL-6](NL-6.md) | Search notes by title and body | NL-1, NL-3, NL-4 | Factory |
| [NL-7](NL-7.md) | Share the image upload code | NL-6 | Factory |
| [NL-8](NL-8.md) | Keep the old image if its replacement fails | NL-6 | Factory |
| [NL-9](NL-9.md) | Correct outdated README facts | – | Claude session |
| [NL-10](NL-10.md) | Evaluate the Reviewer on TypeScript changes | NL-3, NL-4 | Claude session |
| [NL-11](NL-11.md) | Read notes through an MCP server | – | Claude session |
| [NL-12](NL-12.md) | Add notes through the MCP server | NL-6, NL-11 | Factory |

**Order:** NL-11, NL-2, then NL-3, NL-4 and NL-5, then NL-6, NL-12 and the rest. NL-9 fits anywhere.

## How a factory ticket is built

1. Create a branch and run `python3 -m factory run tickets/NL-6.md`.
2. The Planner reads the code and writes a plan. Nothing changes yet.
3. You approve the plan, give feedback or reject it. An unclear plan needs a note before it can be approved.
4. The Builder makes the change, only in the allowed folders.
5. Python runs the typechecks, tests and guardrails. Failures go back to the Builder, at most twice.
6. The Reviewer compares the change with the approved plan and accepts it or sends it back.
7. You read the report and the diff, then commit, push and open a pull request.

The factory never commits, pushes or merges.
