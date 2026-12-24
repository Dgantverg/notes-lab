import type { Note } from "./api.js";

export const MAX_RESULTS = 20;
const EXCERPT_LENGTH = 160;

// Same rule as the website search (NL-6): title or body, ignoring case and
// surrounding spaces. An empty query matches every note.
export function searchNotes(notes: Note[], query: string) {
  const needle = query.trim().toLowerCase();
  const matches = notes.filter((note) => [note.title, note.body].some((text) => text.toLowerCase().includes(needle)));
  return {
    total: matches.length,
    notes: matches.slice(0, MAX_RESULTS).map(({ id, title, body, createdAt }) => ({
      id,
      title,
      excerpt: excerpt(body, needle),
      createdAt,
    })),
  };
}

// Shows the part of the body around the match, or its start if the title matched.
function excerpt(body: string, needle: string) {
  const match = Math.max(0, body.toLowerCase().indexOf(needle));
  const start = Math.max(0, match - EXCERPT_LENGTH / 4);
  const end = start + EXCERPT_LENGTH;
  return `${start > 0 ? "…" : ""}${body.slice(start, end)}${end < body.length ? "…" : ""}`;
}
