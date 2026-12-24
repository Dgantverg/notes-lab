import { serveStdio } from "@modelcontextprotocol/server/stdio";
import { isSafeApiUrl, NotesApi } from "./api.js";
import { createServer } from "./server.js";

// stdout carries the MCP protocol, so all messages for people go to stderr.
const { NOTES_API_URL = "http://localhost:3001", NOTES_EMAIL, NOTES_PASSWORD } = process.env;

if (!NOTES_EMAIL || !NOTES_PASSWORD) {
  console.error("Set NOTES_EMAIL and NOTES_PASSWORD, for example in mcp/.env (see .env.example).");
  process.exit(1);
}
if (!isSafeApiUrl(NOTES_API_URL)) {
  console.error("NOTES_API_URL must be an https:// URL, or http:// on this computer.");
  process.exit(1);
}

const api = new NotesApi({ baseUrl: NOTES_API_URL, email: NOTES_EMAIL, password: NOTES_PASSWORD });
serveStdio(() => createServer(api));
console.error("notes-lab MCP server running on stdio");
