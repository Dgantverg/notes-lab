# NL-1: Run web tests in CI

**Type:** CI · **Depends on:** – · **Built by:** By hand (`.github/` is out of scope for the factory)

## Description

The Pinia store has tests in `web/stores/notes.test.ts`, but the `web` CI job only typechecks and builds. A broken store would still show green on GitHub.

## Acceptance criteria

- The `web` job in `.github/workflows/ci.yml` runs `npm test` after the typecheck
- The 3 existing store tests pass in a clean checkout
- A failing store test makes the command, and so the job, fail
