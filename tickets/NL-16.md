# NL-16: Confirm an image only if its file was uploaded

**Type:** Bug · **Depends on:** NL-8 · **Built by:** Factory

## Description

Found while planning NL-8. `confirm` in `api/src/app.ts` trusts the browser: it marks an image as ready without checking that the file is in S3. With NL-8, confirming a replacement also deletes the old image, so a wrong confirmation loses both.

This can happen with one note open in two tabs. Tab A starts a replacement, tab B starts another one, then tab A confirms. The API switches to the file of tab B, which may not be uploaded yet.

Let `ImageStorage` check whether a file exists, and use that before confirming. S3 can answer 403 instead of 404 for a missing file if the API may not list the bucket.

## Acceptance criteria

- Confirming without an uploaded file gets HTTP 409, for a first image and for a replacement. The note does not change and nothing is deleted
- The old image stays visible after such a refused confirmation
- If S3 cannot say that the file exists (403, 404 or another error), the image is not confirmed
- The same confirmation works once the file is there
- Retrying a failed first upload never confirms the file of the earlier attempt. Today both attempts use the same file name
- API tests cover the missing file, the S3 error and the two-tab case. Existing tests keep passing with their code unchanged; only the fake storage may change

## Security

**Risk:** High

- Deleting the old image too early loses data: tests check that a refused confirmation deletes nothing
- Another user must not learn whether a file exists: ownership is checked before S3 is asked, and an API test covers it
- Internal S3 errors must not reach the browser: a test checks the error message
