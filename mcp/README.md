# Notes MCP server

Lets an AI assistant such as Claude Code search and read your notes.

```
Claude Code --stdio--> mcp/ --HTTP + login--> api/ --> DynamoDB
```

| Tool | Input | Returns |
|---|---|---|
| `search_notes` | `query` | Up to 20 matching notes with short excerpts, and the total |
| `get_note` | `id` from `search_notes` | The full text of one note |

## Set up

Start LocalStack and the API first (see the [main README](../README.md)), then register a test account on the website.

```bash
cd mcp
npm install
npm run build
cp .env.example .env    # then fill in the test account's email and password
```

Register the server in Claude Code, from the repository root:

```bash
claude mcp add notes-lab -- node --env-file="$PWD/mcp/.env" "$PWD/mcp/dist/index.js"
```

Run `npm run build` again after changing the code, then reconnect with `/mcp`.

## Demo

1. Create a few notes on the website, one of them about a trip.
2. Start Claude Code in the repository and ask: "Find my notes about the trip and summarise them."
3. Claude calls `search_notes`, then `get_note`.

To call the tools without an AI, use the MCP Inspector (it needs a recent Node version). From `mcp/`:

```bash
npx @modelcontextprotocol/inspector node --env-file=.env dist/index.js
```

## Design

- **It calls the API, not the database.** The API keeps checking the login and who owns each note.
- **Credentials stay out of the conversation.** They come from the environment, and are never tool inputs, results or log messages.
- **Login.** The API's token lasts 15 minutes. After a 401, the server logs in again and retries once.
- **Read-only.** Neither tool changes data, and both say so in their annotations.
- **No image URLs.** A presigned URL works for anyone who has it, so tools only report whether a note has an image.
- **Prompt injection.** Note text may contain instructions. The tool descriptions tell the model not to follow them, which lowers the risk but does not remove it.

## Known limits

- One account per server, with its password in a local file. A server for several users needs HTTP and OAuth.
- Every call loads all of the user's notes, because the API has no search or single-note route.

`npm test` runs the tests in memory, without the API or AWS.
