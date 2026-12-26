# NL-104: Do not cache the list of notes

**Type:** Bug · **Depends on:** – · **Built by:** Factory

## Description

The browser may keep an old answer to `GET /api/notes`. After a logout, someone else at the same computer could see it with the back button.

## Acceptance criteria

- `GET /api/notes` answers with `Cache-Control: no-store`
- The content of the answer stays the same

## Security

**Risk:** Medium

- Notes could stay in the browser's cache after a logout: a test checks the header
