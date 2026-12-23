# NL-6: Search notes by title and body

**Type:** Feature, pilot run · **Depends on:** NL-1, NL-3, NL-4 · **Built by:** Factory

## Description

Users with many notes need a way to find one. This is the first ticket the factory builds in this repository. Filter the notes already loaded in the store; the API does not change.

## Acceptance criteria

- A search box above the list filters notes while typing
- The search matches title or body and ignores case and surrounding spaces
- An empty search shows all notes
- A search with no matches shows a different message from "No notes yet"
- The filter logic is in `web/stores/notes.ts` and has store tests
