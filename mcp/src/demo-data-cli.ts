import { isLocalApiUrl, NotesApi } from "./api.js";
import { addDemoData } from "./demo-data.js";

const { NOTES_API_URL = "http://localhost:3001", NOTES_EMAIL, NOTES_PASSWORD } = process.env;

try {
  if (!NOTES_EMAIL || !NOTES_PASSWORD) throw new Error("Set NOTES_EMAIL and NOTES_PASSWORD in mcp/.env (see .env.example).");
  if (!isLocalApiUrl(NOTES_API_URL)) throw new Error("Demo data is only for an API on this computer. Check NOTES_API_URL.");
  await addDemoData(new NotesApi({ baseUrl: NOTES_API_URL, email: NOTES_EMAIL, password: NOTES_PASSWORD }));
} catch (error) {
  console.error(error instanceof Error ? error.message : "Could not add the demo data.");
  process.exitCode = 1;
}
