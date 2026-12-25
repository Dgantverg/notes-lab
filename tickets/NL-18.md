# NL-18: Do not overwrite a note that changed in the meantime

**Type:** Bug · **Depends on:** NL-8 · **Built by:** Factory

## Description

Found by the factory's security review of NL-8 (medium) and reproduced. `update` and `confirm` in `api/src/app.ts` read a note, change it and save all of it. If two requests do this at the same moment, the second save silently overwrites the first.

With images this can lose both files. One tab replaces an image while another confirms the previous replacement: each request deletes the file it believes is old, and the note ends up pointing to a deleted file. Text changes can get lost in the same way, and an update can bring back a note that was just deleted.

A version number on each note solves this: the API saves only if the version is still the one it read, checked by DynamoDB with a condition.

## Acceptance criteria

- If the note changed after it was read, the request gets HTTP 409. Nothing is saved and nothing is deleted from S3
- An update or confirmation never brings back a deleted note
- Existing notes without a version keep working without a migration
- The version does not appear in API responses
- The website shows a readable message for the 409, and its cleanup after a failed upload does not remove another tab's upload
- API tests cover replace and confirm at the same moment, two text updates at the same moment, an update during a deletion, and a note without a version. The fake storage checks the version like DynamoDB does

## Security

**Risk:** High

- This changes stored data: tests check the saved note and the exact files that were deleted
- The fake storage could hide a wrong DynamoDB condition: before committing, a person tries two simultaneous requests with LocalStack
- A conflict must not reveal another user's note: ownership is still checked first
