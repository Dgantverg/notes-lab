import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { ref } from "vue";
import { authErrorMessage, errorMessage, filterNotes, useNotesStore, type NoteDto } from "./notes";

const fetchMock = vi.fn();

const notes: NoteDto[] = [
  { id: "1", title: "First note", body: "Hello", imageStatus: "none", createdAt: "2026-01-01T00:00:00.000Z" },
];

beforeEach(() => {
  setActivePinia(createPinia());
  fetchMock.mockReset();
  vi.stubGlobal("ref", ref);
  vi.stubGlobal("useRuntimeConfig", () => ({ public: { apiBase: "http://api.test" } }));
  vi.stubGlobal("$fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useNotesStore", () => {
  it("loads notes through $fetch", async () => {
    fetchMock.mockResolvedValueOnce(notes);
    const store = useNotesStore();

    await expect(store.load()).resolves.toEqual(notes);

    expect(fetchMock).toHaveBeenCalledWith("http://api.test/api/notes", { credentials: "include" });
    expect(store.notes).toEqual(notes);
  });

  it("creates a note and refreshes the list", async () => {
    fetchMock.mockResolvedValueOnce({ note: notes[0] }).mockResolvedValueOnce(notes);
    const store = useNotesStore();

    await store.create({ title: "First note", body: "Hello" });

    expect(fetchMock).toHaveBeenNthCalledWith(1, "http://api.test/api/notes", {
      method: "POST",
      credentials: "include",
      body: { title: "First note", body: "Hello", imageContentType: undefined },
    });
    expect(fetchMock).toHaveBeenNthCalledWith(2, "http://api.test/api/notes", { credentials: "include" });
    expect(store.notes).toEqual(notes);
    expect(store.error).toBeNull();
    expect(store.busy).toBe(false);
  });

  it("removes a note after the API call succeeds", async () => {
    fetchMock.mockResolvedValueOnce(undefined);
    const store = useNotesStore();
    store.notes.push(...notes);

    await store.remove("1");

    expect(fetchMock).toHaveBeenCalledWith("http://api.test/api/notes/1", { method: "DELETE", credentials: "include" });
    expect(store.notes).toEqual([]);
  });

  const CONFLICT = "This note was changed in another tab. Reload the page and try again.";
  const conflict = () => Object.assign(new Error("[POST] http://api.test: 409 Conflict"), { statusCode: 409 });
  const image = () => new File(["x"], "a.png", { type: "image/png" });

  it("shows a readable message when the API answers 409", async () => {
    fetchMock.mockRejectedValueOnce(conflict());
    const store = useNotesStore();

    await store.update("1", { title: "t", body: "" });

    expect(store.error).toBe(CONFLICT);
    expect(store.busy).toBe(false);
    expect(errorMessage({ response: { status: 409 } })).toBe(CONFLICT);
    expect(errorMessage({ status: 409 })).toBe(CONFLICT);
    expect(errorMessage(new Error("Image upload failed (HTTP 403)"))).toBe("Image upload failed (HTTP 403)");
    expect(errorMessage("boom")).toBe("Something went wrong");
  });

  it("sends its own upload key to fail after a failed image upload", async () => {
    const s3 = vi.fn().mockResolvedValue({ ok: false, status: 403 });
    vi.stubGlobal("fetch", s3);
    const store = useNotesStore();

    fetchMock
      .mockResolvedValueOnce({ note: notes[0], uploadUrl: "https://s3.test/upload/images/1.png", uploadKey: "images/1.png" })
      .mockResolvedValueOnce(undefined);
    await store.create({ title: "First note", body: "Hello", image: image() });
    expect(s3).toHaveBeenCalledWith("https://s3.test/upload/images/1.png", expect.objectContaining({ method: "PUT" }));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenNthCalledWith(2, "http://api.test/api/notes/1/image/fail", {
      method: "POST",
      credentials: "include",
      body: { uploadKey: "images/1.png" },
    });
    expect(store.error).toBe("Image upload failed (HTTP 403)");

    fetchMock.mockReset();
    fetchMock
      .mockResolvedValueOnce({ note: notes[0], uploadUrl: "https://s3.test/upload/images/1-abc.png", uploadKey: "images/1-abc.png" })
      .mockResolvedValueOnce(undefined);
    await store.update("1", { title: "First note", body: "Hello", image: image() });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenNthCalledWith(2, "http://api.test/api/notes/1/image/fail", {
      method: "POST",
      credentials: "include",
      body: { uploadKey: "images/1-abc.png" },
    });
    expect(store.error).toBe("Image upload failed (HTTP 403)");
  });

  it("does not call fail when confirm answers 409", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200 }));
    const store = useNotesStore();

    fetchMock
      .mockResolvedValueOnce({ note: notes[0], uploadUrl: "https://s3.test/upload/images/1.png", uploadKey: "images/1.png" })
      .mockRejectedValueOnce(conflict());
    await store.create({ title: "First note", body: "Hello", image: image() });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenNthCalledWith(2, "http://api.test/api/notes/1/image/confirm", {
      method: "POST",
      credentials: "include",
      body: { uploadKey: "images/1.png" },
    });
    expect(store.error).toBe(CONFLICT);

    fetchMock.mockReset();
    fetchMock
      .mockResolvedValueOnce({ note: notes[0], uploadUrl: "https://s3.test/upload/images/1-abc.png", uploadKey: "images/1-abc.png" })
      .mockRejectedValueOnce(conflict());
    await store.update("1", { title: "First note", body: "Hello", image: image() });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenNthCalledWith(2, "http://api.test/api/notes/1/image/confirm", {
      method: "POST",
      credentials: "include",
      body: { uploadKey: "images/1-abc.png" },
    });
    expect(store.error).toBe(CONFLICT);
  });

  // Like ofetch's FetchError: the status and the Response with its headers.
  const httpError = (status: number, headers: Record<string, string> = {}) =>
    Object.assign(new Error(`[POST] http://api.test/api/auth/login: ${status}`), {
      statusCode: status,
      response: { status, headers: new Headers(headers) },
    });

  it("shows the waiting time when login or registration answers 429", async () => {
    const store = useNotesStore();
    const body = { email: "one@example.com", password: "password-one" };

    fetchMock.mockRejectedValueOnce(httpError(429, { "Retry-After": "42" }));
    await expect(store.login("one@example.com", "password-one", false)).resolves.toBe(false);
    expect(fetchMock).toHaveBeenCalledWith("http://api.test/api/auth/login", { method: "POST", body, credentials: "include" });
    expect(store.error).toBe("Too many attempts. Try again in 42 seconds.");
    expect(store.busy).toBe(false);

    fetchMock.mockReset();
    fetchMock.mockRejectedValueOnce(httpError(429, { "Retry-After": "7" }));
    await expect(store.login("one@example.com", "password-one", true)).resolves.toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("http://api.test/api/auth/register", { method: "POST", body, credentials: "include" });
    expect(store.error).toBe("Too many attempts. Try again in 7 seconds.");

    // Without a usable Retry-After (for example not exposed by CORS) the message still reads well.
    fetchMock.mockReset();
    fetchMock.mockRejectedValueOnce(httpError(429));
    await store.login("one@example.com", "password-one", false);
    expect(store.error).toBe("Too many attempts. Try again in a minute.");
    expect(authErrorMessage(httpError(429, { "Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT" }))).toBe("Too many attempts. Try again in a minute.");
    expect(authErrorMessage(httpError(429, { "Retry-After": "0" }))).toBe("Too many attempts. Try again in a minute.");

    // Other errors keep today's text.
    const denied = httpError(401);
    expect(authErrorMessage(denied)).toBe(denied.message);
    expect(authErrorMessage("boom")).toBe("Unable to authenticate");

    // Register, then log in; a success clears the old error.
    fetchMock.mockReset();
    fetchMock.mockResolvedValueOnce({ user: {} }).mockResolvedValueOnce({ user: {} });
    await expect(store.login("one@example.com", "password-one", true)).resolves.toBe(true);
    expect(fetchMock).toHaveBeenNthCalledWith(1, "http://api.test/api/auth/register", { method: "POST", body, credentials: "include" });
    expect(fetchMock).toHaveBeenNthCalledWith(2, "http://api.test/api/auth/login", { method: "POST", body, credentials: "include" });
    expect(store.error).toBeNull();
  });

  it("logs out and clears the notes and the search", async () => {
    fetchMock.mockResolvedValueOnce(undefined);
    const store = useNotesStore();
    store.notes.push(...notes);
    store.query = "first";
    store.error = "an old error";

    await expect(store.logout()).resolves.toBe(true);

    expect(fetchMock).toHaveBeenCalledWith("http://api.test/api/auth/logout", { method: "POST", credentials: "include" });
    expect(store.notes).toEqual([]);
    expect(store.query).toBe("");
    expect(store.error).toBeNull();
    expect(store.busy).toBe(false);
  });

  it("treats a 401 on logout as logged out", async () => {
    fetchMock.mockRejectedValueOnce(httpError(401));
    const store = useNotesStore();
    store.notes.push(...notes);
    store.query = "first";

    await expect(store.logout()).resolves.toBe(true);

    expect(store.notes).toEqual([]);
    expect(store.query).toBe("");
    expect(store.error).toBeNull();
    expect(store.busy).toBe(false);
  });

  it("keeps the notes and shows an error when logout fails otherwise", async () => {
    const failure = httpError(500);
    fetchMock.mockRejectedValueOnce(failure);
    const store = useNotesStore();
    store.notes.push(...notes);
    store.query = "first";

    await expect(store.logout()).resolves.toBe(false);

    expect(store.notes).toEqual(notes);
    expect(store.query).toBe("first");
    expect(store.error).toBe(failure.message);
    expect(store.busy).toBe(false);
  });

  const ME = "http://api.test/api/auth/me";
  const loginBody = { email: "one@example.com", password: "password-one" };

  it("starts with an unknown login status and sets it from GET /api/auth/me", async () => {
    const store = useNotesStore();
    expect(store.authStatus).toBe("unknown");
    expect(store.sessionExpired).toBe(false);

    fetchMock.mockResolvedValueOnce({ user: {} });
    await expect(store.checkLogin()).resolves.toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(ME, { credentials: "include" });
    expect(store.authStatus).toBe("in");

    // A 401 from the very first check is not an expired login.
    const fresh = (setActivePinia(createPinia()), useNotesStore());
    fetchMock.mockRejectedValueOnce(httpError(401));
    await expect(fresh.checkLogin()).resolves.toBe(false);
    expect(fresh.authStatus).toBe("out");
    expect(fresh.sessionExpired).toBe(false);
  });

  it("keeps the login status when the check fails for another reason than 401", async () => {
    const store = useNotesStore();
    fetchMock.mockRejectedValueOnce(new Error("Network down"));
    await expect(store.checkLogin()).resolves.toBe(false);
    expect(store.authStatus).toBe("unknown");

    fetchMock.mockResolvedValueOnce({ user: {} });
    await store.checkLogin();
    fetchMock.mockRejectedValueOnce(httpError(500));
    await expect(store.checkLogin()).resolves.toBe(false);
    expect(store.authStatus).toBe("in");
    expect(store.sessionExpired).toBe(false);
  });

  it("marks the user as logged in after a login and not after a failed one", async () => {
    const store = useNotesStore();
    fetchMock.mockRejectedValueOnce(new Error("Server error"));
    await expect(store.login(loginBody.email, loginBody.password, false)).resolves.toBe(false);
    expect(store.authStatus).toBe("unknown");

    fetchMock.mockResolvedValueOnce({ user: {} });
    await expect(store.login(loginBody.email, loginBody.password, false)).resolves.toBe(true);
    expect(store.authStatus).toBe("in");
    expect(store.sessionExpired).toBe(false);
  });

  it("marks the user as logged out after a logout, also when logout answers 401", async () => {
    const store = useNotesStore();
    store.authStatus = "in";
    fetchMock.mockResolvedValueOnce(undefined);
    await expect(store.logout()).resolves.toBe(true);
    expect(store.authStatus).toBe("out");
    expect(store.sessionExpired).toBe(false);

    store.authStatus = "in";
    fetchMock.mockRejectedValueOnce(httpError(401));
    await expect(store.logout()).resolves.toBe(true);
    expect(store.authStatus).toBe("out");
    expect(store.sessionExpired).toBe(false);
    expect(store.error).toBeNull();

    // Any other failure keeps the status.
    store.authStatus = "in";
    fetchMock.mockRejectedValueOnce(httpError(500));
    await expect(store.logout()).resolves.toBe(false);
    expect(store.authStatus).toBe("in");
  });

  it("shows an expired login when a note request answers 401", async () => {
    const requests: Array<[string, (s: ReturnType<typeof useNotesStore>) => Promise<unknown>]> = [
      ["load", (s) => s.load().catch(() => undefined)],
      ["create", (s) => s.create({ title: "t", body: "" })],
      ["update", (s) => s.update("1", { title: "t", body: "" })],
      ["remove", (s) => s.remove("1")],
    ];
    for (const [name, request] of requests) {
      setActivePinia(createPinia());
      const store = useNotesStore();
      store.authStatus = "in";
      fetchMock.mockReset();
      fetchMock.mockRejectedValueOnce(httpError(401));

      await request(store);

      expect(store.authStatus, name).toBe("out");
      expect(store.sessionExpired, name).toBe(true);
      expect(store.error, name).toBeNull();
      expect(store.busy, name).toBe(false);
    }
  });

  it("shows an expired login when the check answers 401 after being logged in", async () => {
    const store = useNotesStore();
    fetchMock.mockResolvedValueOnce({ user: {} });
    await store.checkLogin();

    fetchMock.mockRejectedValueOnce(httpError(401));
    await expect(store.checkLogin()).resolves.toBe(false);
    expect(store.authStatus).toBe("out");
    expect(store.sessionExpired).toBe(true);
  });

  it("does not treat a 401 from login or registration as an expired login", async () => {
    const store = useNotesStore();
    fetchMock.mockRejectedValueOnce(httpError(401));
    await expect(store.login(loginBody.email, loginBody.password, false)).resolves.toBe(false);
    expect(store.authStatus).toBe("unknown");
    expect(store.sessionExpired).toBe(false);

    store.authStatus = "out";
    fetchMock.mockRejectedValueOnce(httpError(401));
    await expect(store.login(loginBody.email, loginBody.password, true)).resolves.toBe(false);
    expect(fetchMock).toHaveBeenLastCalledWith("http://api.test/api/auth/register", { method: "POST", body: loginBody, credentials: "include" });
    expect(store.authStatus).toBe("out");
    expect(store.sessionExpired).toBe(false);
  });

  it("clears the expired login when a check finds a new login from another tab", async () => {
    const store = useNotesStore();
    fetchMock.mockRejectedValueOnce(httpError(401));
    await store.create({ title: "t", body: "" });
    expect(store.sessionExpired).toBe(true);

    fetchMock.mockResolvedValueOnce({ user: { id: "u1", email: "one@example.com" } });
    await expect(store.checkLogin()).resolves.toBe(true);

    expect(store.authStatus).toBe("in");
    expect(store.sessionExpired).toBe(false);
  });

  it("replaces the notes when a check finds another user from another tab, and keeps them for the same user", async () => {
    const store = useNotesStore();
    const me = (id: string) => ({ user: { id, email: `${id}@example.com` } });
    fetchMock.mockResolvedValueOnce(me("u1"));
    await store.checkLogin();
    store.notes.push(...notes);
    store.query = "first";

    // The same user, also after an expired login: nothing is loaded or cleared.
    fetchMock.mockRejectedValueOnce(httpError(401)).mockResolvedValueOnce(me("u1"));
    await store.checkLogin();
    await store.checkLogin();
    expect(store.notes).toEqual(notes);
    expect(store.query).toBe("first");
    expect(fetchMock).toHaveBeenCalledTimes(3);

    const others = [{ ...notes[0]!, id: "2", title: "Note of the other user" }];
    fetchMock.mockResolvedValueOnce(me("u2")).mockResolvedValueOnce(others);
    await expect(store.checkLogin()).resolves.toBe(true);
    expect(store.notes).toEqual(others);
    expect(store.query).toBe("");

    // The old notes go away even if the new ones cannot be loaded.
    fetchMock.mockResolvedValueOnce(me("u3")).mockRejectedValueOnce(new Error("Server error"));
    await store.checkLogin();
    expect(store.notes).toEqual([]);
    expect(store.error).toBe("Server error");
  });

  it("removes an earlier user's notes and search when someone signs in after an expired login", async () => {
    const store = useNotesStore();
    store.notes.push(...notes);
    store.query = "first";
    fetchMock.mockRejectedValueOnce(httpError(401));
    await store.create({ title: "t", body: "" });
    expect(store.notes).toEqual(notes);

    fetchMock.mockRejectedValueOnce(httpError(401));
    await expect(store.login("two@example.com", "password-two", false)).resolves.toBe(false);
    expect(store.notes).toEqual(notes);

    fetchMock.mockResolvedValueOnce(undefined);
    await expect(store.login("two@example.com", "password-two", false)).resolves.toBe(true);
    expect(store.notes).toEqual([]);
    expect(store.query).toBe("");
  });

  it("clears the expired login after a new login", async () => {
    const store = useNotesStore();
    store.authStatus = "in";
    fetchMock.mockRejectedValueOnce(httpError(401));
    await store.load().catch(() => undefined);
    expect(store.sessionExpired).toBe(true);

    fetchMock.mockResolvedValueOnce({ user: {} });
    await expect(store.login(loginBody.email, loginBody.password, false)).resolves.toBe(true);
    expect(store.authStatus).toBe("in");
    expect(store.sessionExpired).toBe(false);
  });

  it("reports a failed save as failed and a successful save as saved", async () => {
    const store = useNotesStore();

    fetchMock.mockRejectedValueOnce(new Error("Server error"));
    await expect(store.create({ title: "t", body: "" })).resolves.toBe(false);
    expect(store.notes).toEqual([]);
    expect(store.error).toBe("Server error");

    fetchMock.mockRejectedValueOnce(new Error("Server error"));
    await expect(store.update("1", { title: "t", body: "" })).resolves.toBe(false);
    expect(store.error).toBe("Server error");

    fetchMock.mockResolvedValueOnce({ note: notes[0] }).mockResolvedValueOnce(notes);
    await expect(store.create({ title: "First note", body: "Hello" })).resolves.toBe(true);
    expect(store.notes).toEqual(notes);
    expect(store.error).toBeNull();

    fetchMock.mockResolvedValueOnce({ note: notes[0] }).mockResolvedValueOnce(notes);
    await expect(store.update("1", { title: "First note", body: "Hello" })).resolves.toBe(true);
    expect(store.error).toBeNull();
    expect(store.busy).toBe(false);
  });

  it("keeps a created note and reports it as saved when the image upload or refresh fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 403 }));
    const older: NoteDto = { id: "0", title: "Older", body: "", imageStatus: "none", createdAt: "2025-12-31T00:00:00.000Z" };
    const pending: NoteDto = { ...notes[0]!, imageStatus: "pending" };
    const store = useNotesStore();
    store.notes.push(older);

    fetchMock
      .mockResolvedValueOnce({ note: pending, uploadUrl: "https://s3.test/upload/images/1.png", uploadKey: "images/1.png" })
      .mockResolvedValueOnce(undefined);
    await expect(store.create({ title: "First note", body: "Hello", image: image() })).resolves.toBe(true);
    expect(store.notes).toEqual([pending, older]);
    expect(store.error).toBe("Image upload failed (HTTP 403)");
    // Exactly one POST to create the note, then the fail call; no second create.
    expect(fetchMock.mock.calls.filter(([url]) => url === "http://api.test/api/notes")).toHaveLength(1);
    expect(fetchMock).toHaveBeenNthCalledWith(1, "http://api.test/api/notes", expect.objectContaining({ method: "POST" }));
    expect(store.busy).toBe(false);

    // The refresh fails: the note stays in the list and the save still counts.
    setActivePinia(createPinia());
    const second = useNotesStore();
    fetchMock.mockReset();
    fetchMock.mockResolvedValueOnce({ note: notes[0] }).mockRejectedValueOnce(new Error("Refresh failed"));
    await expect(second.create({ title: "First note", body: "Hello" })).resolves.toBe(true);
    expect(second.notes).toEqual(notes);
    expect(second.error).toBe("Refresh failed");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("reports an update as failed when the image upload or refresh fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 403 }));
    const store = useNotesStore();

    fetchMock
      .mockResolvedValueOnce({ note: notes[0], uploadUrl: "https://s3.test/upload/images/1.png", uploadKey: "images/1.png" })
      .mockResolvedValueOnce(undefined);
    await expect(store.update("1", { title: "First note", body: "Hello", image: image() })).resolves.toBe(false);
    expect(store.error).toBe("Image upload failed (HTTP 403)");

    fetchMock.mockReset();
    fetchMock.mockResolvedValueOnce({ note: notes[0] }).mockRejectedValueOnce(new Error("Refresh failed"));
    await expect(store.update("1", { title: "First note", body: "Hello" })).resolves.toBe(false);
    expect(store.error).toBe("Refresh failed");
    expect(store.busy).toBe(false);
  });
});

describe("filterNotes", () => {
  const list: NoteDto[] = [
    { id: "1", title: "Shopping List", body: "Milk and eggs", imageStatus: "none", createdAt: "2026-01-01T00:00:00.000Z" },
    { id: "2", title: "Meeting", body: "Discuss the Budget", imageStatus: "none", createdAt: "2026-01-02T00:00:00.000Z" },
  ];

  it("shows all notes when the search is empty or only spaces", () => {
    expect(filterNotes(list, "")).toEqual(list);
    expect(filterNotes(list, "   ")).toEqual(list);
  });

  it("matches the title ignoring case and surrounding spaces", () => {
    expect(filterNotes(list, "  shopping LIST  ")).toEqual([list[0]]);
  });

  it("matches the body ignoring case", () => {
    expect(filterNotes(list, "BUDGET")).toEqual([list[1]]);
  });

  it("returns no notes when nothing matches", () => {
    expect(filterNotes(list, "holiday")).toEqual([]);
  });

  it("filteredNotes follows query and loaded notes", () => {
    const store = useNotesStore();
    expect(store.filteredNotes).toEqual([]);

    store.notes.push(...list);
    expect(store.filteredNotes).toEqual(list);

    store.query = "milk";
    expect(store.filteredNotes).toEqual([list[0]]);

    store.query = "nothing here";
    expect(store.filteredNotes).toEqual([]);

    store.query = "";
    expect(store.filteredNotes).toEqual(list);
  });
});
