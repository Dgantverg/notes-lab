# NL-7: Share the image upload code

**Type:** Refactoring · **Depends on:** NL-6 · **Built by:** Factory

## Description

In `web/stores/notes.ts`, `create` and `update` contain the same upload, confirm and fail steps.

## Acceptance criteria

- Both actions use one helper for upload, confirm and fail
- Requests, their order and error messages stay the same
- No existing test changes
- New tests cover a successful upload and a failed one

## Security

**Risk:** Medium

- A failed upload must still be reported as failed, so no image URL appears: the failed-upload test covers it
