import { defineStore } from "pinia";
import { computed } from "vue";

export interface NoteDto {
  id: string;
  title: string;
  body: string;
  createdAt: string;
  imageStatus: "none" | "pending" | "ready" | "failed";
  imageUrl?: string;
}

interface CreateResponse {
  note: NoteDto;
  uploadUrl?: string;
}

type NoteInput = { title: string; body: string; image?: File };

// Same rule as the assistant's search_notes tool in mcp/src/search.ts (NL-11):
// title or body, ignoring case and surrounding spaces. An empty query matches
// every note. The two must stay the same.
export function filterNotes(notes: NoteDto[], query: string): NoteDto[] {
  const needle = query.trim().toLowerCase();
  return notes.filter((n) => [n.title, n.body].some((t) => t.toLowerCase().includes(needle)));
}

export const useNotesStore = defineStore("notes", () => {
  const { public: { apiBase } } = useRuntimeConfig();

  const notes = ref<NoteDto[]>([]);
  const busy = ref(false);
  const error = ref<string | null>(null);
  const query = ref("");
  const filteredNotes = computed(() => filterNotes(notes.value, query.value));

  // Runs a mutation with shared loading/error handling.
  async function run(action: () => Promise<void>) {
    busy.value = true;
    error.value = null;
    try {
      await action();
    } catch (e) {
      error.value = e instanceof Error ? e.message : "Something went wrong";
    } finally {
      busy.value = false;
    }
  }

  async function load() {
    notes.value = await $fetch<NoteDto[]>(`${apiBase}/api/notes`, { credentials: "include" });
    return notes.value;
  }

  async function create(input: NoteInput) {
    await run(async () => {
      // 1. Ask the API to create the note (and a presigned upload URL if there is an image).
      const created = await $fetch<CreateResponse>(`${apiBase}/api/notes`, {
        method: "POST",
        credentials: "include",
        body: { title: input.title, body: input.body, imageContentType: input.image?.type },
      });
      // 2. Upload the file directly to S3. The Content-Type must match what was signed.
      if (input.image && created.uploadUrl) {
        try {
          const res = await fetch(created.uploadUrl, {
            method: "PUT",
            headers: { "Content-Type": input.image.type },
            body: input.image,
          });
          if (!res.ok) throw new Error(`Image upload failed (HTTP ${res.status})`);
          await $fetch(`${apiBase}/api/notes/${created.note.id}/image/confirm`, { method: "POST", credentials: "include" });
        } catch (e) {
          await $fetch(`${apiBase}/api/notes/${created.note.id}/image/fail`, { method: "POST", credentials: "include" }).catch(() => undefined);
          throw e;
        }
      }
      await load();
    });
  }

  async function update(id: string, input: NoteInput) {
    await run(async () => {
      const updated = await $fetch<CreateResponse>(`${apiBase}/api/notes/${id}`, {
        method: "PATCH",
        credentials: "include",
        body: { title: input.title, body: input.body, imageContentType: input.image?.type },
      });
      if (input.image && updated.uploadUrl) {
        try {
          const res = await fetch(updated.uploadUrl, {
            method: "PUT",
            headers: { "Content-Type": input.image.type },
            body: input.image,
          });
          if (!res.ok) throw new Error(`Image upload failed (HTTP ${res.status})`);
          await $fetch(`${apiBase}/api/notes/${id}/image/confirm`, { method: "POST", credentials: "include" });
        } catch (e) {
          await $fetch(`${apiBase}/api/notes/${id}/image/fail`, { method: "POST", credentials: "include" }).catch(() => undefined);
          throw e;
        }
      }
      await load();
    });
  }

  async function remove(id: string) {
    await run(async () => {
      await $fetch(`${apiBase}/api/notes/${id}`, { method: "DELETE", credentials: "include" });
      notes.value = notes.value.filter((n) => n.id !== id);
    });
  }

  return { notes, busy, error, query, filteredNotes, load, create, update, remove };
});
