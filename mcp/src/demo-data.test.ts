import { beforeEach, describe, expect, it } from "vitest";
import { isLocalApiUrl, NotesApi } from "./api.js";
import { addDemoData, DEMO_NOTES } from "./demo-data.js";

const EMAIL = "demo@example.com";
const PASSWORD = "demo-password";
const TOKEN = "secret-token";
const titles = DEMO_NOTES.map(({ title }) => title);

// Imitates register, login, list and create, and records every request.
class FakeApi {
  account?: { email: string; password: string };
  notes: { id: string; title: string; body: string; createdAt: string; imageStatus: string }[] = [];
  requests: string[] = [];
  registerStatus?: number;
  down = false;

  addNote(title: string, body: string) {
    const note = { id: `${this.notes.length + 1}`, title, body, createdAt: "2026-12-25T10:00:00.000Z", imageStatus: "none" };
    this.notes.push(note);
    return note;
  }

  fetch = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    if (this.down) throw new TypeError("fetch failed");
    const route = `${init?.method ?? "GET"} ${new URL(String(input)).pathname}`;
    this.requests.push(route);
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    if (route === "POST /api/auth/register") {
      if (this.registerStatus) return new Response(null, { status: this.registerStatus });
      if (this.account) return new Response(null, { status: 401 });
      this.account = body;
      return Response.json({}, { status: 201 });
    }
    if (route === "POST /api/auth/login") {
      if (body.email !== this.account?.email || body.password !== this.account?.password) return new Response(null, { status: 401 });
      return Response.json({}, { status: 201, headers: { "Set-Cookie": `notes_access_token=${TOKEN}; HttpOnly` } });
    }
    if (new Headers(init?.headers).get("Authorization") !== `Bearer ${TOKEN}`) return new Response(null, { status: 401 });
    if (route === "GET /api/notes") return Response.json(this.notes);
    if (route === "POST /api/notes") return Response.json({ note: this.addNote(body.title, body.body) }, { status: 201 });
    return new Response(null, { status: 404 });
  };
}

describe("addDemoData", () => {
  let fake: FakeApi;
  let lines: string[];
  const run = () => addDemoData(
    new NotesApi({ baseUrl: "http://localhost:3001", email: EMAIL, password: PASSWORD, fetch: fake.fetch }),
    (line) => lines.push(line),
  );

  beforeEach(() => {
    fake = new FakeApi();
    lines = [];
  });

  it("creates the account and all example notes, without printing login data", async () => {
    await run();
    expect(fake.account).toEqual({ email: EMAIL, password: PASSWORD });
    expect(fake.notes.map(({ title, body }) => ({ title, body }))).toEqual(DEMO_NOTES);
    expect(lines).toEqual(["Created the demo account.", ...titles.map((title) => `Added note: ${title}`)]);
  });

  it("adds only what is missing and leaves other notes alone", async () => {
    fake.account = { email: EMAIL, password: PASSWORD };
    const own = [fake.addNote("My own note", "text"), fake.addNote(titles[0]!, "changed by the user")];
    await run();
    expect(fake.notes.slice(0, 2)).toEqual(own);
    expect(fake.notes.slice(2).map(({ title }) => title)).toEqual(titles.slice(1));

    fake.requests = [];
    lines = [];
    await run();
    expect(fake.requests).toEqual(["POST /api/auth/register", "POST /api/auth/login", "GET /api/notes"]);
    expect(lines).toEqual(["The demo account already exists.", "All example notes are already there."]);
  });

  it("stops with a readable message without login data if something is wrong", async () => {
    const cases: [() => void, string][] = [
      [() => { fake.account = { email: EMAIL, password: "another-password" }; }, "Login to the notes API failed"],
      [() => { fake.registerStatus = 400; }, "rejected the account"],
      [() => { fake.registerStatus = 500; }, "Check that LocalStack is running"],
      [() => { fake.down = true; }, "Cannot reach the notes API"],
    ];
    for (const [setUp, message] of cases) {
      fake = new FakeApi();
      setUp();
      const error = await run().catch((reason: Error) => reason);
      expect(error).toBeInstanceOf(Error);
      expect(String(error)).toContain(message);
      for (const secret of [EMAIL, PASSWORD, TOKEN]) expect(String(error)).not.toContain(secret);
      expect(fake.notes).toEqual([]);
    }
    expect(lines).toEqual([]);
  });

  it("reports too many registration attempts readably without login data", async () => {
    fake.registerStatus = 429;
    const error = await run().catch((reason: Error) => reason);
    expect(error).toBeInstanceOf(Error);
    expect(String(error)).toContain("The notes API refused to create the account after too many attempts. Try again later.");
    expect(String(error)).not.toContain("LocalStack");
    for (const secret of [EMAIL, PASSWORD, TOKEN]) expect(String(error)).not.toContain(secret);
    expect(fake.requests).toEqual(["POST /api/auth/register"]);
    expect(fake.notes).toEqual([]);
    expect(lines).toEqual([]);
  });
});

describe("isLocalApiUrl", () => {
  it("accepts only addresses on this computer", () => {
    for (const url of ["http://localhost:3001", "http://127.0.0.1:3001", "http://[::1]:3001", "https://localhost"]) expect(isLocalApiUrl(url)).toBe(true);
    for (const url of ["https://notes.example.com", "http://localhost.example.com", "http://localhost@example.com", "http://192.168.1.5:3001", "ftp://localhost", "not a url"]) {
      expect(isLocalApiUrl(url)).toBe(false);
    }
  });
});
