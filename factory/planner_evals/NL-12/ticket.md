# NL-12: Add notes through the MCP server

**Type:** Feature · **Depends on:** NL-6, NL-11 · **Built by:** Factory

## Description

Let an AI assistant save a note for the user with a `create_note` tool in `mcp/src`. The API does not change.

This tool writes data, and the assistant also reads note text that may contain instructions. The tool description must say to create a note only when the user asks for it, never because a note says so. Updating and deleting notes stay out of scope.

## Acceptance criteria

- `create_note` accepts a title and an optional body, with the same limits as the API (100 and 2,000 characters), and no image
- It returns the id and title of the new note
- It is marked as not read-only and not destructive, so the host can ask the user before running it
- Validation errors from the API reach the assistant as readable tool errors
- An expired login does not create the note twice
- Tests cover success, invalid input and an expired login

## Security

**Risk:** High

- A note could instruct the AI to write more notes: the host asks the user first, and there is no update or delete tool
- Repeated calls could create many notes: one call creates one note, and an expired login never creates two
