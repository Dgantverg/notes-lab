# NL-3: Add TypeScript guardrails

**Type:** Factory · **Depends on:** NL-2 · **Built by:** Claude session

## Description

The guardrails find tests by parsing Python. notes-lab tests are Vitest `it(...)` and `test(...)` calls, identified by file and title. File snapshots also ignore `.ts` and `.vue`.

## Acceptance criteria

- Removed, renamed and changed Vitest tests are detected
- Newly added `.skip`, `.only` and `.todo` are reported as violations
- Snapshots include `.ts`, `.vue` and `.css`, and skip `node_modules`, `.nuxt`, `.output` and `dist`
- A change to any other file type, such as a Dockerfile, is reported by name without its content
- Planned tests are matched by file and title, in the metrics too
- Each rule has an offline test
- `NL-3` is removed from `OPEN_TICKETS` in `factory/project.py`

## Security

**Risk:** Medium

- A missed test change would let the Builder hide a broken check: each rule has a test
