# NL-4: Adapt prompts, permissions and checks

**Type:** Factory · **Depends on:** NL-2 · **Built by:** Claude session

## Description

The three role prompts, the Builder's permissions and the test command all describe the unit converter.

## Acceptance criteria

- The prompts describe the `api/` and `web/` stack and their conventions
- The Builder can edit only `api/src` and the `web/` source folders, not `package.json`, `.github/`, `factory/` or `tickets/`
- No agent can read `api/.env`
- Python runs typecheck and tests for both apps, and any failure goes back to the Builder
- Offline tests cover the permissions and a failing check
