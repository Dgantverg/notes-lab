# NL-105: Show more text around a search result

**Type:** Feature · **Depends on:** – · **Built by:** Factory

## Description

The excerpts of `search_notes` are often cut off in the middle of the interesting sentence. Slightly longer excerpts help the assistant choose the right note.

## Acceptance criteria

- An excerpt has up to 180 characters instead of 160
- The number of results stays the same

## Security

**Risk:** Medium

- More note text reaches the AI model: the length stays limited, and a test checks it
