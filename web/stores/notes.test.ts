import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { ref } from "vue";
import { useNotesStore, type NoteDto } from "./notes";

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
});