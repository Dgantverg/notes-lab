import { z } from "zod";

const COOKIE_NAME = "notes_access_token";
const TIMEOUT_MS = 10_000;
const LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]"];
const UNREACHABLE = "Cannot reach the notes API. Check that it is running and that NOTES_API_URL is correct.";
const MAYBE_SAVED = "The note may already be saved: check with search_notes before trying again.";

// Unknown fields are dropped, so presigned image URLs never get past this point.
const noteSchema = z.object({
  id: z.string(),
  title: z.string(),
  body: z.string(),
  createdAt: z.string(),
  imageStatus: z.string(),
});
export type Note = z.infer<typeof noteSchema>;

export interface ApiOptions {
  baseUrl: string;
  email: string;
  password: string;
  fetch?: typeof fetch;
}

// The password is sent to this URL, so plain HTTP is only allowed on this computer.
export function isSafeApiUrl(value: string): boolean {
  if (!URL.canParse(value)) return false;
  const { protocol, hostname } = new URL(value);
  return protocol === "https:" || (protocol === "http:" && LOCAL_HOSTS.includes(hostname));
}

export function isLocalApiUrl(value: string): boolean {
  return isSafeApiUrl(value) && LOCAL_HOSTS.includes(new URL(value).hostname);
}

// The waiting time for a 429. Only a whole number from Retry-After is used, never the response body,
// so no server-written text reaches the AI model.
function tooManyAttempts(response: Response): string {
  const value = response.headers.get("Retry-After") ?? "";
  const seconds = /^\d{1,4}$/.test(value) ? Number(value) : 0;
  return seconds >= 1 && seconds <= 3600 ? `Try again in ${seconds} seconds.` : "Try again later.";
}

// Talks to the notes REST API as one user. Error messages reach the AI model,
// so they must never contain the credentials or the token.
export class NotesApi {
  private token?: string;
  private pendingLogin?: Promise<string>;

  constructor(private readonly options: ApiOptions) {}

  // Only for the demo data command, never a tool. Returns false if the API refuses the account,
  // which normally means that it exists; the login then shows whether the password is right.
  async register(): Promise<boolean> {
    const { email, password } = this.options;
    const response = await this.send("/api/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (response.status === 429) {
      throw new Error(`The notes API refused to create the account after too many attempts. ${tooManyAttempts(response)}`);
    }
    if (response.status === 401) return false;
    if (response.status === 400) {
      throw new Error("The notes API rejected the account. Check that NOTES_EMAIL is an email address and that NOTES_PASSWORD is long enough.");
    }
    if (!response.ok) throw new Error(`The notes API could not create the account (HTTP ${response.status}). Check that LocalStack is running.`);
    return true;
  }

  async listNotes(): Promise<Note[]> {
    const response = await this.authorized("/api/notes");
    if (!response.ok) throw new Error(`The notes API returned an error (HTTP ${response.status}).`);
    const notes = z.array(noteSchema).safeParse(await response.json().catch(() => undefined));
    if (!notes.success) throw new Error("The notes API returned an unexpected response.");
    return notes.data;
  }

  async createNote(title: string, body: string): Promise<{ id: string; title: string }> {
    // Only title and body: without imageContentType the API returns no presigned upload URL.
    // If the request fails after it was sent, the API may have stored the note already.
    const response = await this.authorized(
      "/api/notes",
      { method: "POST", body: JSON.stringify({ title, body }) },
      `${UNREACHABLE} ${MAYBE_SAVED}`,
    );
    if (response.status === 400) {
      const error = z.object({ details: z.array(z.string()) }).safeParse(await response.json().catch(() => undefined));
      throw new Error(error.success ? `The notes API rejected the note: ${error.data.details.join("; ")}` : "The notes API rejected the note.");
    }
    if (!response.ok) {
      const maybeSaved = response.status >= 500 ? ` ${MAYBE_SAVED}` : "";
      throw new Error(`The notes API returned an error (HTTP ${response.status}).${maybeSaved}`);
    }
    // Unknown fields such as uploadUrl and imageUrl are dropped.
    const created = z.object({ note: noteSchema }).safeParse(await response.json().catch(() => undefined));
    if (!created.success) throw new Error(`The notes API returned an unexpected response. ${MAYBE_SAVED}`);
    return { id: created.data.note.id, title: created.data.note.title };
  }

  // The token lives for 15 minutes. After a 401, log in again and retry once.
  // This is also safe for a POST: the API's AuthGuard answers 401 before the handler runs,
  // so nothing was created. Retrying after any other failure could create a duplicate.
  private async authorized(
    path: string,
    init: { method?: string; body?: string } = {},
    unreachable = UNREACHABLE,
  ): Promise<Response> {
    const request = (token: string) => this.send(path, {
      ...init,
      headers: { Authorization: `Bearer ${token}`, ...(init.body ? { "Content-Type": "application/json" } : {}) },
    }, unreachable);
    const token = this.token ?? (await this.login());
    const response = await request(token);
    if (response.status !== 401) return response;
    // Another call may already have replaced the expired token.
    if (this.token === token) this.token = undefined;
    const fresh = this.token ?? (await this.login());
    return request(fresh);
  }

  // Parallel tool calls share one login.
  private login(): Promise<string> {
    this.pendingLogin ??= this.requestToken().finally(() => { this.pendingLogin = undefined; });
    return this.pendingLogin;
  }

  private async requestToken(): Promise<string> {
    const { email, password } = this.options;
    const response = await this.send("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (response.status === 429) {
      throw new Error(`Login to the notes API was refused after too many attempts. ${tooManyAttempts(response)}`);
    }
    if (response.status === 400 || response.status === 401) {
      throw new Error("Login to the notes API failed. Check NOTES_EMAIL and NOTES_PASSWORD in mcp/.env.");
    }
    if (!response.ok) throw new Error(`Login to the notes API failed (HTTP ${response.status}).`);
    // The API returns the token only as a cookie.
    const cookie = response.headers.getSetCookie().find((value) => value.startsWith(`${COOKIE_NAME}=`));
    const token = cookie?.slice(COOKIE_NAME.length + 1).split(";")[0];
    if (!token) throw new Error("The notes API did not return a login token.");
    this.token = token;
    return token;
  }

  private async send(path: string, init: RequestInit, unreachable = UNREACHABLE): Promise<Response> {
    const request = this.options.fetch ?? fetch;
    try {
      return await request(new URL(path, this.options.baseUrl), {
        ...init,
        redirect: "error", // a redirect could send the password to another host
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
    } catch {
      throw new Error(unreachable);
    }
  }
}
