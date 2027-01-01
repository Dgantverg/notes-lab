# NL-17: Keep the note text when an update leaves it out

**Type:** Bug · **Depends on:** – · **Built by:** Factory

## Description

Found while planning NL-8. `PATCH /api/notes/:id` is meant to change only the fields it gets. But `update` in `api/src/app.ts` uses `createNoteSchema.partial()`, and that schema fills in an empty `body` if it is missing. An update with only a title therefore erases the note's text.

The website always sends the text, so it is not affected. Any other client of the API is.

## Acceptance criteria

- An update without `body` keeps the text, both when only the title changes and when only an image is added
- An update with an empty `body` still clears the text
- Creating a note without `body` still saves an empty text
- The limits for title and text stay the same for creating and updating
- API tests cover each case

## Security

**Risk:** High

- This changes stored data: tests check the saved note, not only the response
- A separate schema for updates could lose a limit: tests send a too long title and text in an update
