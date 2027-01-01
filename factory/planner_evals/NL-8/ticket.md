# NL-8: Keep the old image if its replacement fails

**Type:** Bug · **Depends on:** NL-6 · **Built by:** Factory

## Description

`update` in `api/src/app.ts` deletes the current image before the new one is uploaded. If the upload fails, the user has lost both.

This changes stored data, so expect questions from the Planner. Two to settle at approval: where the pending image key is stored, and what happens to an upload that is never confirmed. A replacement of the same type also reuses the same S3 key today, so it would overwrite the old image.

## Acceptance criteria

- The old image stays available until the new upload is confirmed
- Confirming the upload switches to the new image and deletes the old one
- A failed upload leaves the old image visible
- Existing notes keep working without a migration
- API tests cover the confirmed and the failed replacement

## Security

**Risk:** High

- Another user must not be able to confirm or replace an image: an API test covers it
- Deleting the wrong S3 key loses data: tests check which key is deleted
