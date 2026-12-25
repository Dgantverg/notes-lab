# Notes MCP server

Lets an AI assistant such as Claude Code search, read and add notes.

```
Claude Code --stdio--> mcp/ --HTTP + login--> api/ --> DynamoDB
```

| Tool | Input | Returns |
|---|---|---|
| `search_notes` | `query` | Up to 20 matching notes with short excerpts, and the total |
| `get_note` | `id` from `search_notes` | The full text of one note |
| `create_note` | `title` (up to 100 characters), optional `body` (up to 2,000) | The id and title of the new note |

## Set up

Start LocalStack and the API first (see the [main README](../README.md)).

```bash
cd mcp
npm install
npm run build
cp .env.example .env    # then choose an email and password for a test account
npm run demo-data       # creates the account and a few example notes
```

LocalStack loses all data whenever it stops. Run `npm run demo-data` again after a restart: it adds only what is missing, never changes or deletes a note, and works only with an API on this computer. You can also register the account on the website instead.

Register the server in Claude Code, from the repository root:

```bash
claude mcp add notes-lab -- node --env-file="$PWD/mcp/.env" "$PWD/mcp/dist/index.js"
```

Run `npm run build` again after changing the code, then reconnect with `/mcp`.

## Demo

1. Run `npm run demo-data`. Two of the example notes are about trips.
2. Start Claude Code in the repository and ask: "Find my notes about the trip and summarise them."
3. Claude calls `search_notes`, then `get_note`.
4. Ask: "Save a note with a packing list for the trip to Rome." In manual mode, Claude Code asks for your permission before it calls `create_note`. In auto mode it can save without asking.

To call the tools without an AI, use the MCP Inspector (it needs a recent Node version). From `mcp/`:

```bash
npx @modelcontextprotocol/inspector node --env-file=.env dist/index.js
```

## Design

- **It calls the API, not the database.** The API keeps checking the login and who owns each note.
- **Credentials stay out of the conversation.** They come from the environment, and are never tool inputs, results or log messages.
- **Login.** The API's token lasts 15 minutes. After a 401, the server logs in again and retries once.
- **One tool writes.** `create_note` adds a note. No tool updates or deletes notes. The annotations say which tools are read-only, so the AI app can ask you before a note is saved.
- **No duplicates.** A new note is sent again only after a 401, when nothing was saved. If the connection breaks, the assistant is told to check with `search_notes` first.
- **No image URLs.** A presigned URL works for anyone who has it, so tools only report whether a note has an image.
- **Prompt injection.** Note text may contain instructions. The tool descriptions tell the model not to follow them, which lowers the risk but does not remove it. Do not set `create_note` to "always allow": your confirmation is what stops a note from making the assistant save more notes.

## Known limits

- One account per server, with its password in a local file. A server for several users needs HTTP and OAuth.
- Every call loads all of the user's notes, because the API has no search or single-note route.

`npm test` runs the tests in memory, without the API or AWS.
