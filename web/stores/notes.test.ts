import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { ref } from "vue";
import { errorMessage, filterNotes, useNotesStore, type NoteDto } from "./notes";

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
