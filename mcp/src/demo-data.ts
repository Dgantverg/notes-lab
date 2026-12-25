import type { NotesApi } from "./api.js";

export const DEMO_NOTES = [
  { title: "Trip to Prague", body: "Went to Prague for a long weekend. Best moments: Charles Bridge early in the morning and the view from Letna Park." },
  { title: "Trip to Rome", body: "Next summer I will travel to Rome for five days. Book the Colosseum and the Vatican Museums early. It will be hot." },
  { title: "Interview preparation", body: "Explain the MCP server: tools, resources and prompts, stdio or HTTP, and what to do about prompt injection." },
  { title: "Shopping list", body: "Milk, bread, tomatoes, coffee" },
];

// Registers the account and adds the example notes that are missing. Never changes or deletes a note.
export async function addDemoData(
  api: Pick<NotesApi, "register" | "listNotes" | "createNote">,
  log: (line: string) => void = console.log,
): Promise<void> {
  const created = await api.register();
  const existing = new Set((await api.listNotes()).map(({ title }) => title));
  log(created ? "Created the demo account." : "The demo account already exists.");
  const missing = DEMO_NOTES.filter(({ title }) => !existing.has(title));
  for (const { title, body } of missing) {
    await api.createNote(title, body);
    log(`Added note: ${title}`);
  }
  if (missing.length === 0) log("All example notes are already there.");
}
