# Tickets

These tickets bring the agent pipeline (the "factory") into this repository, then use it to build features. NL-11 and NL-12 add an MCP server, so an AI assistant can work with the notes. The factory is described in [factory/README.md](../factory/README.md).

| Ticket | Title | Depends on | Built by |
| --- | --- | --- | --- |
| [NL-1](NL-1.md) | Run web tests in CI | – | By hand |
| [NL-2](NL-2.md) | Import the pipeline core | – | Claude session |
| [NL-3](NL-3.md) | Add TypeScript guardrails | NL-2 | Claude session |
| [NL-4](NL-4.md) | Adapt prompts, permissions and checks | NL-2, NL-11 | Claude session |
| [NL-5](NL-5.md) | Run factory tests in CI | NL-2 | Claude session |
| [NL-6](NL-6.md) | Search notes by title and body | NL-1, NL-3, NL-4, NL-13 | Factory |
| [NL-7](NL-7.md) | Share the image upload code | NL-6 | Factory |
| [NL-8](NL-8.md) | Keep the old image if its replacement fails | NL-6 | Factory |
| [NL-9](NL-9.md) | Correct outdated README facts | – | Claude session |
| [NL-10](NL-10.md) | Evaluate the Reviewers on TypeScript changes | NL-3, NL-4, NL-13 | Claude session |
| [NL-11](NL-11.md) | Read notes through an MCP server | – | Claude session |
| [NL-12](NL-12.md) | Add notes through the MCP server | NL-6, NL-11 | Factory |
| [NL-13](NL-13.md) | Add the security step to the factory | NL-2 | Claude session |
| [NL-14](NL-14.md) | Protect login and registration | – | Claude session |
| [NL-15](NL-15.md) | Upgrade the website to Nuxt 4 | – | Claude session |
| [NL-16](NL-16.md) | Confirm an image only if its file was uploaded | NL-8 | Factory |
| [NL-17](NL-17.md) | Keep the note text when an update leaves it out | – | Factory |
| [NL-18](NL-18.md) | Do not overwrite a note that changed in the meantime | NL-8 | Factory |
| [NL-19](NL-19.md) | Clean up leftover image files | NL-8, NL-18 | Claude session |
| [NL-20](NL-20.md) | Recreate the demo data with one command | NL-12 | Claude session |

**Order:** NL-11, NL-2, NL-5, NL-13, NL-3, NL-4, then NL-6, NL-12 and the rest. NL-9, NL-15 and NL-20 fit anywhere. NL-18, NL-17, NL-16 and NL-19 come after NL-8, in that order, because they change the same code. NL-14 must be done before the API is reachable from the internet.

## Security in every ticket

1. **Writing:** copy [TEMPLATE.md](TEMPLATE.md) and fill in the Security section: risk level, what could go wrong, and which criterion or test covers it.
2. **Resolving:** before committing, go through the checklist in [SECURITY.md](SECURITY.md). High findings block the commit; others are fixed or become a ticket.
3. **Pull request:** write down the result. The `security` CI job also checks the dependencies of all four packages.

Claude sessions follow this through `CLAUDE.md`. The factory enforces it: Python decides when the security review runs, and a high finding blocks the change.

## How a factory ticket is built

1. Write the ticket with its Security section, create a branch and run `python3 -m factory run tickets/NL-6.md`.
2. The Planner reads the code and writes a plan that names the security risks. Nothing changes yet.
3. You approve the plan, give feedback or reject it. An unclear plan needs a note before it can be approved.
4. The Builder makes the change, only in the allowed folders.
5. Python runs the typechecks, tests and guardrails, and looks for secrets in the change. Failures go back to the Builder, at most twice.
6. The Reviewer compares the change with the approved plan and accepts it or sends it back.
7. The Security Reviewer checks the change if the risk is medium or high, or if a sensitive file or risky code changed. High findings go back to the Builder.
8. You read the report and the diff, then commit, push and open a pull request.

The factory never commits, pushes or merges.
