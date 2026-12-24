import { z } from "zod";

const COOKIE_NAME = "notes_access_token";
const TIMEOUT_MS = 10_000;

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
  return protocol === "https:" || (protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(hostname));
}

// Talks to the notes REST API as one user. Error messages reach the AI model,
// so they must never contain the credentials or the token.
export class NotesApi {
  private token?: string;
  private pendingLogin?: Promise<string>;

  constructor(private readonly options: ApiOptions) {}

  async listNotes(): Promise<Note[]> {
    const response = await this.authorized("/api/notes");
    if (!response.ok) throw new Error(`The notes API returned an error (HTTP ${response.status}).`);
    const notes = z.array(noteSchema).safeParse(await response.json().catch(() => undefined));
    if (!notes.success) throw new Error("The notes API returned an unexpected response.");
    return notes.data;
  }

  // The token lives for 15 minutes. After a 401, log in again and retry once.
  private async authorized(path: string): Promise<Response> {
    const token = this.token ?? (await this.login());
    const response = await this.send(path, { headers: { Authorization: `Bearer ${token}` } });
    if (response.status !== 401) return response;
    // Another call may already have replaced the expired token.
    if (this.token === token) this.token = undefined;
    const fresh = this.token ?? (await this.login());
    return this.send(path, { headers: { Authorization: `Bearer ${fresh}` } });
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

  private async send(path: string, init: RequestInit): Promise<Response> {
    const request = this.options.fetch ?? fetch;
    try {
      return await request(new URL(path, this.options.baseUrl), {
        ...init,
        redirect: "error", // a redirect could send the password to another host
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
    } catch {
      throw new Error("Cannot reach the notes API. Check that it is running and that NOTES_API_URL is correct.");
    }
  }
}
