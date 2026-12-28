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

// The logged-in user's own profile (NL-25). userId says whose it is, so a late answer for another user is never shown.
export interface Profile { userId: string | undefined; name: string | null; email: string }
type ProfileResponse = { name?: string | null; email?: string } | undefined;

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

export const NAME_RULES = "Use 2 to 40 letters, digits, spaces or . ' - _, with at least one letter.";
const NAME_SAVE_FAILED = "Could not save the name. Try again.";

// A taken name (409, with the API's message) or an invalid name (400 for the name field). undefined for anything else.
export function nameErrorMessage(e: unknown): string | undefined {
  const status = statusOf(e);
  const data = (e as { data?: { message?: unknown; details?: unknown } } | null | undefined)?.data;
  if (status === 409) return typeof data?.message === "string" ? data.message : "This name is already taken.";
  const details: unknown[] = Array.isArray(data?.details) ? data.details : [];
  if (status === 400 && details.some((d) => typeof d === "string" && d.startsWith("name:"))) return NAME_RULES;
  return undefined;
}

// 429 means too many login or registration attempts (NL-14). The API sends the wait in Retry-After,
// which it exposes through CORS; without a usable value the message falls back to "a minute".
export function authErrorMessage(e: unknown): string {
  const nameMessage = nameErrorMessage(e);
  if (nameMessage) return nameMessage;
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
  const profile = ref<Profile>();
  const nameError = ref<string | null>(null);
  let profileRequest: { forUser: string | undefined; promise: Promise<void> } | undefined;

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
        clearProfile();
        const loading = load().catch(setError);
        loadProfile().catch(() => {});
        await loading;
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

  function clearProfile() {
    profile.value = undefined;
    nameError.value = null;
  }

  // Ignores the answer if another user signed in while it was loading.
  async function loadProfile() {
    const forUser = userId.value;
    const res = await api<ProfileResponse>(`${apiBase}/api/profile`, { credentials: "include" });
    if (userId.value === forUser) profile.value = { userId: forUser, name: res?.name ?? null, email: res?.email ?? "" };
    return profile.value;
  }

  // For the header: loads once per user, only when logged in, reuses a running request and never throws.
  async function ensureProfile() {
    if (authStatus.value !== "in") return;
    if (profile.value && profile.value.userId === userId.value) return;
    if (!profileRequest || profileRequest.forUser !== userId.value) {
      const request = {
        forUser: userId.value,
        promise: loadProfile().then(() => undefined, () => undefined).finally(() => {
          if (profileRequest === request) profileRequest = undefined;
        }),
      };
      profileRequest = request;
    }
    await profileRequest.promise;
  }

  // Returns true if the name was saved. On failure the profile stays unchanged; a 401 shows the expired bar instead.
  async function saveName(name: string) {
    const forUser = userId.value;
    busy.value = true;
    nameError.value = null;
    try {
      const res = await api<ProfileResponse>(`${apiBase}/api/profile`, { method: "PATCH", credentials: "include", body: { name } });
      if (userId.value !== forUser) return false;
      profile.value = { userId: forUser, name: res?.name ?? null, email: res?.email ?? profile.value?.email ?? "" };
      return true;
    } catch (e) {
      if (userId.value === forUser && statusOf(e) !== 401) nameError.value = nameErrorMessage(e) ?? NAME_SAVE_FAILED;
      return false;
    } finally {
      busy.value = false;
    }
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
  // The name is sent only if one is typed; without it the API chooses one at login.
  async function login(email: string, password: string, register: boolean, name?: string) {
    busy.value = true;
    error.value = null;
    try {
      if (register) {
        const body = name?.trim() ? { email, password, name } : { email, password };
        await $fetch(`${apiBase}/api/auth/register`, { method: "POST", body, credentials: "include" });
      }
      const res = await $fetch<UserResponse>(`${apiBase}/api/auth/login`, { method: "POST", body: { email, password }, credentials: "include" });
      // After an expired login the old notes are still here, and this may be another user.
      notes.value = [];
      query.value = "";
      clearProfile();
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
    clearProfile();
    userId.value = undefined;
    authStatus.value = "out";
    sessionExpired.value = false;
    return true;
  }

  return {
    notes, busy, error, query, filteredNotes, authStatus, sessionExpired, userId, profile, nameError,
    checkLogin, load, loadProfile, ensureProfile, saveName, create, update, remove, login, logout,
  };
});
