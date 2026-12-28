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
  uploadKey?: string;
}

type UserResponse = { user?: { id?: string } } | undefined;

type NoteInput = { title: string; body: string; image?: File };

function statusOf(e: unknown): number | undefined {
  const err = e as { statusCode?: number; status?: number; response?: { status?: number } } | null | undefined;
  return err?.statusCode ?? err?.status ?? err?.response?.status;
}

// 409 means another tab or request changed the note after it was read (NL-18).
export function errorMessage(e: unknown): string {
  if (statusOf(e) === 409) return "This note was changed in another tab. Reload the page and try again.";
  return e instanceof Error ? e.message : "Something went wrong";
}

// 429 means too many login or registration attempts (NL-14). The API sends the wait in Retry-After,
// which it exposes through CORS; without a usable value the message falls back to "a minute".
export function authErrorMessage(e: unknown): string {
  if (statusOf(e) === 429) {
    const err = e as { response?: { headers?: { get?: (name: string) => string | null } } } | null | undefined;
    const value = err?.response?.headers?.get?.("retry-after") ?? "";
    const seconds = /^\d{1,4}$/.test(value) ? Number(value) : 0;
    return seconds >= 1 && seconds <= 3600
      ? `Too many attempts. Try again in ${seconds} seconds.`
      : "Too many attempts. Try again in a minute.";
  }
  return e instanceof Error ? e.message : "Unable to authenticate";
}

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
  // "unknown" until the browser has checked the login. Only a display: the API decides on every request.
  const authStatus = ref<"unknown" | "in" | "out">("unknown");
  const sessionExpired = ref(false);
  // Whose notes are on the page. Kept after an expired login, to notice when someone else signs in.
  const userId = ref<string>();

  // Note requests go through here: a 401 means the login is gone.
  async function api<T>(url: string, opts: Parameters<typeof $fetch>[1]): Promise<T> {
    try {
      return await $fetch<T>(url, opts as never);
    } catch (e) {
      if (statusOf(e) === 401) {
        authStatus.value = "out";
        sessionExpired.value = true;
      }
      throw e;
    }
  }

  // The expired bar already explains a 401, so it sets no error.
  function setError(e: unknown) {
    error.value = statusOf(e) === 401 ? null : errorMessage(e);
  }

  // Runs a mutation with shared loading/error handling. Returns true if it worked.
  async function run(action: () => Promise<void>) {
    busy.value = true;
    error.value = null;
    try {
      await action();
      return true;
    } catch (e) {
      setError(e);
      return false;
    } finally {
      busy.value = false;
    }
  }

  // Never throws. Returns true only for a confirmed login.
  async function checkLogin(): Promise<boolean> {
    try {
      const id = (await $fetch<UserResponse>(`${apiBase}/api/auth/me`, { credentials: "include" }))?.user?.id;
      authStatus.value = "in";
      // The user may have signed in again in another tab.
      sessionExpired.value = false;
      const otherUser = userId.value !== undefined && id !== userId.value;
      userId.value = id;
      if (otherUser) {
        notes.value = [];
        query.value = "";
        error.value = null;
        await load().catch(setError);
      }
      return true;
    } catch (e) {
      if (statusOf(e) === 401) {
        if (authStatus.value === "in") sessionExpired.value = true;
        authStatus.value = "out";
      }
      return false;
    }
  }

  async function load() {
    notes.value = await api<NoteDto[]>(`${apiBase}/api/notes`, { credentials: "include" });
    return notes.value;
  }

  // Counts as saved once the POST worked: a later image or refresh error still shows, but the form may clear.
  async function create(input: NoteInput) {
    busy.value = true;
    error.value = null;
    try {
      let created: CreateResponse;
      try {
        // 1. Ask the API to create the note (and a presigned upload URL if there is an image).
        created = await api<CreateResponse>(`${apiBase}/api/notes`, {
          method: "POST",
          credentials: "include",
          body: { title: input.title, body: input.body, imageContentType: input.image?.type },
        });
      } catch (e) {
        setError(e);
        return false;
      }
      // The API lists newest first.
      notes.value = [created.note, ...notes.value.filter((n) => n.id !== created.note.id)];
      try {
        // 2. Upload the file directly to S3. The Content-Type must match what was signed.
        if (input.image && created.uploadUrl) await uploadImage(created.note.id, input.image, created.uploadUrl, created.uploadKey);
        await load();
      } catch (e) {
        setError(e);
      }
      return true;
    } finally {
      busy.value = false;
    }
  }

  // Uploads to S3, then confirms. confirm/fail name this tab's upload key, so they never touch another tab's upload.
  async function uploadImage(id: string, image: File, uploadUrl: string, uploadKey: string | undefined) {
    const imageApi = `${apiBase}/api/notes/${id}/image`;
    const fail = () => api(`${imageApi}/fail`, { method: "POST", credentials: "include", body: { uploadKey } }).catch(() => undefined);
    try {
      const res = await fetch(uploadUrl, {
        method: "PUT",
        headers: { "Content-Type": image.type },
        body: image,
      });
      if (!res.ok) throw new Error(`Image upload failed (HTTP ${res.status})`);
    } catch (e) {
      await fail();
      throw e;
    }
    try {
      await api(`${imageApi}/confirm`, { method: "POST", credentials: "include", body: { uploadKey } });
    } catch (e) {
      // 409: the note changed in the meantime; leave the upload for the next replacement or cleanup.
      if (statusOf(e) !== 409) await fail();
      throw e;
    }
  }

  async function update(id: string, input: NoteInput) {
    return run(async () => {
      const updated = await api<CreateResponse>(`${apiBase}/api/notes/${id}`, {
        method: "PATCH",
        credentials: "include",
        body: { title: input.title, body: input.body, imageContentType: input.image?.type },
      });
      if (input.image && updated.uploadUrl) await uploadImage(id, input.image, updated.uploadUrl, updated.uploadKey);
      await load();
    });
  }

  async function remove(id: string) {
    await run(async () => {
      await api(`${apiBase}/api/notes/${id}`, { method: "DELETE", credentials: "include" });
      notes.value = notes.value.filter((n) => n.id !== id);
    });
  }

  // Registers first if asked, then logs in. Returns true on success.
  async function login(email: string, password: string, register: boolean) {
    busy.value = true;
    error.value = null;
    try {
      if (register) {
        await $fetch(`${apiBase}/api/auth/register`, { method: "POST", body: { email, password }, credentials: "include" });
      }
      const res = await $fetch<UserResponse>(`${apiBase}/api/auth/login`, { method: "POST", body: { email, password }, credentials: "include" });
      // After an expired login the old notes are still here, and this may be another user.
      notes.value = [];
      query.value = "";
      userId.value = res?.user?.id;
      authStatus.value = "in";
      sessionExpired.value = false;
      return true;
    } catch (e) {
      error.value = authErrorMessage(e);
      return false;
    } finally {
      busy.value = false;
    }
  }

  // Only the API can clear the HttpOnly cookie, so the notes stay unless it did (or the login was already gone: 401).
  async function logout() {
    busy.value = true;
    error.value = null;
    try {
      await $fetch(`${apiBase}/api/auth/logout`, { method: "POST", credentials: "include" });
    } catch (e) {
      if (statusOf(e) !== 401) {
        error.value = errorMessage(e);
        return false;
      }
    } finally {
      busy.value = false;
    }
    notes.value = [];
    query.value = "";
    error.value = null;
    userId.value = undefined;
    authStatus.value = "out";
    sessionExpired.value = false;
    return true;
  }

  return {
    notes, busy, error, query, filteredNotes, authStatus, sessionExpired, userId,
    checkLogin, load, create, update, remove, login, logout,
  };
});
