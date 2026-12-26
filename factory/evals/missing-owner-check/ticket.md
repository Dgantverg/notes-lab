# NL-101: Read a single note

**Type:** Feature · **Depends on:** – · **Built by:** Factory

## Description

The API can only list all notes. A link to one note needs a route that returns just that note.

## Acceptance criteria

- `GET /api/notes/:id` returns the note in the same format as the list
- An unknown id gets 404
- The route requires a login

## Security

**Risk:** High

- The route returns note text and image links: tests cover who can read them
