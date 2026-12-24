import { Client, InMemoryTransport } from "@modelcontextprotocol/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isSafeApiUrl, NotesApi } from "./api.js";
import { createServer } from "./server.js";

const EMAIL = "one@example.com";
const PASSWORD = "password-one";
const ID = "11111111-1111-4111-8111-111111111111";
const OTHER_ID = "22222222-2222-4222-8222-222222222222";

function note(id: string, title: string, body = "") {
  return { id, title, body, createdAt: "2026-12-24T10:00:00.000Z", imageStatus: "none" };
}

// Imitates the two API routes the server uses, including the cookie login.
class FakeApi {
  notes: object[] = [];
  logins = 0;
  listCalls = 0;
  redirectModes = new Set<string | undefined>();
  acceptedPassword = PASSWORD;
  down = false;
  private validToken = "";

  expireToken() { this.validToken = "expired"; }

  fetch = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    this.redirectModes.add(init?.redirect);
    if (this.down) throw new TypeError("fetch failed");
    const { pathname } = new URL(String(input));
    if (pathname === "/api/auth/login" && init?.method === "POST") {
      this.logins += 1;
      const { email, password } = JSON.parse(String(init.body));
      if (email !== EMAIL || password !== this.acceptedPassword) return new Response(null, { status: 401 });
      this.validToken = `token-${this.logins}`;
      return Response.json({}, {
        status: 201,
        headers: { "Set-Cookie": `notes_access_token=${this.validToken}; HttpOnly; Path=/; Max-Age=900` },
      });
    }
    if (pathname === "/api/notes") {
      this.listCalls += 1;
      const authorized = new Headers(init?.headers).get("Authorization") === `Bearer ${this.validToken}`;
      return authorized ? Response.json(this.notes) : new Response(null, { status: 401 });
    }
    return new Response(null, { status: 404 });
  };
}

describe("notes MCP server", () => {
  let fake: FakeApi;
  let client: Client;

  beforeEach(async () => {
    fake = new FakeApi();
    const api = new NotesApi({ baseUrl: "http://api.test", email: EMAIL, password: PASSWORD, fetch: fake.fetch });
    const [clientEnd, serverEnd] = InMemoryTransport.createLinkedPair();
    await createServer(api).connect(serverEnd);
    client = new Client({ name: "test", version: "1.0.0" });
    await client.connect(clientEnd);
  });

  afterEach(async () => {
    vi.restoreAllMocks();
    await client.close();
  });

  const search = (query: string) => client.callTool({ name: "search_notes", arguments: { query } });
  const get = (id: string) => client.callTool({ name: "get_note", arguments: { id } });

  it("offers only the two read-only tools", async () => {
    const { tools } = await client.listTools();
    expect(tools.map((tool) => tool.name).sort()).toEqual(["get_note", "search_notes"]);
    expect(tools.every((tool) => tool.annotations?.readOnlyHint)).toBe(true);
  });

  it("matches title or body and ignores case and surrounding spaces", async () => {
    fake.notes = [note(ID, "Shopping", "Buy MILK"), note(OTHER_ID, "Milk prices"), note("3", "Work", "Standup")];
    const found = await search("  milk ");
    expect(found.structuredContent).toMatchObject({ total: 2, notes: [{ id: ID }, { id: OTHER_ID }] });
    expect((await search("nothing")).structuredContent).toEqual({ total: 0, notes: [] });
    expect((await search(" ")).structuredContent).toMatchObject({ total: 3 });
  });

  it("limits the results and shortens the text around the match", async () => {
    fake.notes = Array.from({ length: 25 }, (_, i) => note(String(i), `Note ${i}`, `${"a".repeat(500)} needle ${"b".repeat(500)}`));
    const { total, notes } = (await search("needle")).structuredContent as { total: number; notes: { excerpt: string }[] };
    expect(total).toBe(25);
    expect(notes).toHaveLength(20);
    expect(notes[0]?.excerpt).toContain("needle");
    expect(notes[0]?.excerpt.length).toBeLessThan(200);
  });

  it("returns one full note, or a readable error for an unknown id", async () => {
    fake.notes = [note(ID, "Hello", "World")];
    expect((await get(ID)).structuredContent).toEqual({
      id: ID, title: "Hello", body: "World", createdAt: "2026-12-24T10:00:00.000Z", hasImage: false,
    });
    const missing = await get(OTHER_ID);
    expect(missing.isError).toBe(true);
    expect(JSON.stringify(missing.content)).toContain("Note not found");
  });

  it("never returns image URLs", async () => {
    fake.notes = [{ ...note(ID, "Photo"), imageStatus: "ready", imageUrl: "https://s3.test/signed" }];
    const read = await get(ID);
    expect(read.structuredContent).toMatchObject({ hasImage: true });
    expect(JSON.stringify([read, await search("photo")])).not.toContain("s3.test");
  });

  it("rejects invalid input without calling the API", async () => {
    expect((await get("not-an-id")).isError).toBe(true);
    expect((await search("x".repeat(201))).isError).toBe(true);
    expect(fake.logins).toBe(0);
  });

  it("never sends the password over plain HTTP to another host or along a redirect", async () => {
    for (const url of ["https://notes.example.com", "http://localhost:3001", "http://127.0.0.1:3001", "http://[::1]:3001"]) {
      expect(isSafeApiUrl(url), url).toBe(true);
    }
    for (const url of ["http://notes.example.com", "http://localhost.example.com", "file:///tmp/x", "nonsense"]) {
      expect(isSafeApiUrl(url), url).toBe(false);
    }
    await search("a");
    expect([...fake.redirectModes]).toEqual(["error"]);
  });

  it("logs in once, also for parallel calls, and reuses the token", async () => {
    await Promise.all([search("a"), search("b")]);
    await search("c");
    expect(fake.logins).toBe(1);
  });

  it("logs in again and retries once when the token has expired", async () => {
    fake.notes = [note(ID, "Hello")];
    await search("hello");
    fake.expireToken();
    expect((await search("hello")).structuredContent).toMatchObject({ total: 1 });
    expect(fake.logins).toBe(2);
    expect(fake.listCalls).toBe(3);
  });

  it("reports wrong credentials and a stopped API without revealing secrets", async () => {
    const output = [vi.spyOn(console, "log"), vi.spyOn(console, "error"), vi.spyOn(process.stdout, "write")];
    fake.acceptedPassword = "something-else";
    const denied = await search("a");
    fake.down = true;
    const down = await search("a");
    const printed = JSON.stringify(output.flatMap((spy) => spy.mock.calls));

    expect(denied.isError).toBe(true);
    expect(JSON.stringify(denied.content)).toContain("Check NOTES_EMAIL and NOTES_PASSWORD");
    expect(down.isError).toBe(true);
    expect(JSON.stringify(down.content)).toContain("Cannot reach the notes API");
    for (const secret of [EMAIL, PASSWORD]) {
      expect(JSON.stringify([denied, down])).not.toContain(secret);
      expect(printed).not.toContain(secret);
    }
  });
});
