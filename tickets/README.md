# Tickets

These tickets bring the agent pipeline (the "factory") into this repository, then use it to build features. NL-11 and NL-12 add an MCP server, so an AI assistant can work with the notes. The factory is described in [factory/README.md](../factory/README.md).

<!-- board:start -->
<!-- Written by tickets/board.py. Do not edit by hand. -->

## To do (5)

| Ticket | Title | Depends on | Built by | Can start |
| --- | --- | --- | --- | --- |
| [NL-26](todo/NL-26.md) | Share notes and show who posted them | [NL-23](done/NL-23.md), [NL-24](done/NL-24.md), [NL-25](done/NL-25.md), [NL-32](todo/NL-32.md) | Factory | Waiting for NL-32 |
| [NL-27](todo/NL-27.md) | Let the assistant read shared notes when asked | [NL-26](todo/NL-26.md) | Factory | Waiting for NL-26 |
| [NL-30](todo/NL-30.md) | Add more cases to the Planner evaluation | [NL-29](done/NL-29.md) | Claude session | Ready |
| [NL-31](todo/NL-31.md) | Propose a better prompt for the Planner | [NL-30](todo/NL-30.md) | Claude session | Waiting for NL-30 |
| [NL-32](todo/NL-32.md) | Improve the Planner's prompt once | [NL-31](todo/NL-31.md) | Claude session | Waiting for NL-31 |

## Backlog (3)

| Ticket | Title | Depends on | Built by | Can start |
| --- | --- | --- | --- | --- |
| [NL-7](backlog/NL-7.md) | Share the image upload code | [NL-6](done/NL-6.md) | Factory | Ready |
| [NL-28](backlog/NL-28.md) | Open an author's profile from a note | [NL-25](done/NL-25.md), [NL-26](todo/NL-26.md) | Factory | Waiting for NL-26 |
| [NL-33](backlog/NL-33.md) | Show planning problems in the quality score | [NL-29](done/NL-29.md) | Claude session | Ready |

## Dependencies

An arrow points from a ticket to the ones that need it. Green is done, yellow is to do, grey is backlog.

```mermaid
graph LR
  NL1["NL-1<br/>Run web tests in CI"]:::done
  NL2["NL-2<br/>Import the pipeline core"]:::done
  NL3["NL-3<br/>Add TypeScript guardrails"]:::done
  NL4["NL-4<br/>Adapt prompts, permissions and checks"]:::done
  NL5["NL-5<br/>Run factory tests in CI"]:::done
  NL6["NL-6<br/>Search notes by title and body"]:::done
  NL7["NL-7<br/>Share the image upload code"]:::backlog
  NL8["NL-8<br/>Keep the old image if its replacement fails"]:::done
  NL10["NL-10<br/>Evaluate the Reviewers on TypeScript changes"]:::done
  NL11["NL-11<br/>Read notes through an MCP server"]:::done
  NL12["NL-12<br/>Add notes through the MCP server"]:::done
  NL13["NL-13<br/>Add the security step to the factory"]:::done
  NL16["NL-16<br/>Confirm an image only if its file was uploaded"]:::done
  NL18["NL-18<br/>Do not overwrite a note that changed in the meantime"]:::done
  NL19["NL-19<br/>Clean up leftover image files"]:::done
  NL20["NL-20<br/>Recreate the demo data with one command"]:::done
  NL22["NL-22<br/>Run the factory with another model server"]:::done
  NL23["NL-23<br/>Give the website a header, cards and consistent buttons"]:::done
  NL24["NL-24<br/>Prepare the database for names and shared notes"]:::done
  NL25["NL-25<br/>Add unique names and a profile page"]:::done
  NL26["NL-26<br/>Share notes and show who posted them"]:::todo
  NL27["NL-27<br/>Let the assistant read shared notes when asked"]:::todo
  NL28["NL-28<br/>Open an author's profile from a note"]:::backlog
  NL29["NL-29<br/>Evaluate the Planner on past tickets"]:::done
  NL30["NL-30<br/>Add more cases to the Planner evaluation"]:::todo
  NL31["NL-31<br/>Propose a better prompt for the Planner"]:::todo
  NL32["NL-32<br/>Improve the Planner's prompt once"]:::todo
  NL33["NL-33<br/>Show planning problems in the quality score"]:::backlog
  NL2 --> NL3
  NL2 --> NL4
  NL11 --> NL4
  NL2 --> NL5
  NL1 --> NL6
  NL3 --> NL6
  NL4 --> NL6
  NL13 --> NL6
  NL6 --> NL7
  NL6 --> NL8
  NL3 --> NL10
  NL4 --> NL10
  NL13 --> NL10
  NL6 --> NL12
  NL11 --> NL12
  NL2 --> NL13
  NL8 --> NL16
  NL8 --> NL18
  NL8 --> NL19
  NL18 --> NL19
  NL12 --> NL20
  NL10 --> NL22
  NL13 --> NL22
  NL23 --> NL25
  NL24 --> NL25
  NL23 --> NL26
  NL24 --> NL26
  NL25 --> NL26
  NL32 --> NL26
  NL26 --> NL27
  NL25 --> NL28
  NL26 --> NL28
  NL10 --> NL29
  NL22 --> NL29
  NL29 --> NL30
  NL30 --> NL31
  NL31 --> NL32
  NL29 --> NL33
  classDef done fill:#d3f0d9,stroke:#2f7d43,color:#12351c
  classDef todo fill:#ffe3a8,stroke:#a86a00,color:#3d2700
  classDef backlog fill:#e4e6ea,stroke:#6b7280,color:#1f2937
```

Not linked to another ticket: [NL-9](done/NL-9.md), [NL-14](done/NL-14.md), [NL-15](done/NL-15.md), [NL-17](done/NL-17.md), [NL-21](done/NL-21.md).

## Done (25)

<details>
<summary>Show finished tickets</summary>

| Ticket | Title | Depends on | Built by |
| --- | --- | --- | --- |
| [NL-1](done/NL-1.md) | Run web tests in CI | – | By hand |
| [NL-2](done/NL-2.md) | Import the pipeline core | – | Claude session |
| [NL-3](done/NL-3.md) | Add TypeScript guardrails | [NL-2](done/NL-2.md) | Claude session |
| [NL-4](done/NL-4.md) | Adapt prompts, permissions and checks | [NL-2](done/NL-2.md), [NL-11](done/NL-11.md) | Claude session |
| [NL-5](done/NL-5.md) | Run factory tests in CI | [NL-2](done/NL-2.md) | Claude session |
| [NL-6](done/NL-6.md) | Search notes by title and body | [NL-1](done/NL-1.md), [NL-3](done/NL-3.md), [NL-4](done/NL-4.md), [NL-13](done/NL-13.md) | Factory |
| [NL-8](done/NL-8.md) | Keep the old image if its replacement fails | [NL-6](done/NL-6.md) | Factory |
| [NL-9](done/NL-9.md) | Correct outdated README facts | – | Claude session |
| [NL-10](done/NL-10.md) | Evaluate the Reviewers on TypeScript changes | [NL-3](done/NL-3.md), [NL-4](done/NL-4.md), [NL-13](done/NL-13.md) | Claude session |
| [NL-11](done/NL-11.md) | Read notes through an MCP server | – | Claude session |
| [NL-12](done/NL-12.md) | Add notes through the MCP server | [NL-6](done/NL-6.md), [NL-11](done/NL-11.md) | Factory |
| [NL-13](done/NL-13.md) | Add the security step to the factory | [NL-2](done/NL-2.md) | Claude session |
| [NL-14](done/NL-14.md) | Protect login and registration | – | Factory |
| [NL-15](done/NL-15.md) | Upgrade the website to Nuxt 4 | – | Claude session |
| [NL-16](done/NL-16.md) | Confirm an image only if its file was uploaded | [NL-8](done/NL-8.md) | Factory |
| [NL-17](done/NL-17.md) | Keep the note text when an update leaves it out | – | Factory |
| [NL-18](done/NL-18.md) | Do not overwrite a note that changed in the meantime | [NL-8](done/NL-8.md) | Factory |
| [NL-19](done/NL-19.md) | Clean up leftover image files | [NL-8](done/NL-8.md), [NL-18](done/NL-18.md) | Claude session |
| [NL-20](done/NL-20.md) | Recreate the demo data with one command | [NL-12](done/NL-12.md) | Claude session |
| [NL-21](done/NL-21.md) | Show ticket status and dependencies | – | Claude session |
| [NL-22](done/NL-22.md) | Run the factory with another model server | [NL-10](done/NL-10.md), [NL-13](done/NL-13.md) | Claude session |
| [NL-23](done/NL-23.md) | Give the website a header, cards and consistent buttons | – | Factory |
| [NL-24](done/NL-24.md) | Prepare the database for names and shared notes | – | Claude session |
| [NL-25](done/NL-25.md) | Add unique names and a profile page | [NL-23](done/NL-23.md), [NL-24](done/NL-24.md) | Factory |
| [NL-29](done/NL-29.md) | Evaluate the Planner on past tickets | [NL-10](done/NL-10.md), [NL-22](done/NL-22.md) | Claude session |

</details>
<!-- board:end -->

## Adding or moving a ticket

The folder is the status. Dependencies are in the `Depends on` line of each ticket.

- `backlog/`: written down, not decided yet
- `todo/`: decided, do next
- `done/`: finished. The pull request that resolves a ticket also moves it here

After adding, moving or renaming a ticket, update the board above. CI fails if it is outdated:

```bash
python3 tickets/board.py
```

## Security in every ticket

1. **Writing:** copy [TEMPLATE.md](TEMPLATE.md) into `backlog/` or `todo/` and fill in the Security section: risk level, what could go wrong, and which criterion or test covers it.
2. **Resolving:** before committing, go through the checklist in [SECURITY.md](SECURITY.md). High findings block the commit; others are fixed or become a ticket.
3. **Pull request:** write down the result. The `security` CI job also checks the dependencies of all four packages.

Claude sessions follow this through `CLAUDE.md`. The factory enforces it: Python decides when the security review runs, and a high finding blocks the change.

## How a factory ticket is built

1. Write the ticket with its Security section, create a branch and run `python3 -m factory run tickets/todo/NL-<number>.md`.
2. The Planner reads the code and writes a plan that names the security risks. Nothing changes yet.
3. You approve the plan, give feedback or reject it. An unclear plan needs a note before it can be approved.
4. The Builder makes the change, only in the allowed folders.
5. Python runs the typechecks, tests and guardrails, and looks for secrets in the change. Failures go back to the Builder, at most twice.
6. The Reviewer compares the change with the approved plan and accepts it or sends it back.
7. The Security Reviewer checks the change if the risk is medium or high, or if a sensitive file or risky code changed. High findings go back to the Builder.
8. You read the report and the diff, move the ticket to `done/`, update the board, then commit, push and open a pull request.

The factory never commits, pushes or merges.
