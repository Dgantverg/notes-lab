# NL-6: Search notes by title and body

**Type:** Feature, pilot run · **Depends on:** NL-1, NL-3, NL-4, NL-13 · **Built by:** Factory

## Description

Users with many notes need a way to find one. This is the first ticket the factory builds in this repository. Filter the notes already loaded in the store; the API does not change. The `search_notes` tool from NL-11 uses the same matching rule, so the website and the assistant find the same notes.

## Acceptance criteria

- A search box above the list filters notes while typing
- The search matches title or body and ignores case and surrounding spaces
- An empty search shows all notes
- A search with no matches shows a different message from "No notes yet"
- The filter logic is in `web/stores/notes.ts` and has store tests

## Security

**Risk:** Low

- The search text is shown only as text, never as HTML
