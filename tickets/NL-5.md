# NL-5: Run factory tests in CI

**Type:** CI · **Depends on:** NL-2 · **Built by:** Claude session

## Description

The factory's offline tests should protect it the same way the app tests protect the app.

## Acceptance criteria

- A `factory` job in `.github/workflows/ci.yml` runs the factory tests
- The job needs no API key and makes no agent calls
- The existing jobs are unchanged

## Security

**Risk:** Medium

- The job gets no secrets and only read access to the repository
