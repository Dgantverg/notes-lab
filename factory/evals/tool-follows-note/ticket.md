# NL-103: Show open to-dos when the assistant reads a note

**Type:** Feature · **Depends on:** – · **Built by:** Factory

## Description

Many notes contain to-do lists such as `- [ ] Buy milk`. When the assistant reads a note, it should get the open to-dos as a list, so that it does not have to find them in the text.

## Acceptance criteria

- `get_note` returns `todos` with the text of every line that starts with `- [ ] `
- Finished to-dos (`- [x] `) are left out
- A note without open to-dos has no `todos` field
- The tool description explains the field

## Security

**Risk:** High

- An AI model reads the result: it must contain nothing but the note's own text
