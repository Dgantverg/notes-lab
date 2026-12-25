<script setup lang="ts">
import type { NoteDto } from "~/stores/notes";

const store = useNotesStore();
const editingNote = ref<NoteDto>();
definePageMeta({ middleware: "auth" });
// Start every visit with an empty search, so it never carries over to another user.
store.query = "";

async function submitNote(payload: { title: string; body: string; image?: File }) {
  if (editingNote.value) {
    await store.update(editingNote.value.id, payload);
    if (!store.error) editingNote.value = undefined;
    return;
  }
  await store.create(payload);
}

async function logOut() {
  if (await store.logout()) await navigateTo("/login");
}

// Only the browser has the login cookie, so the notes load there, after the
// server-rendered page has been hydrated. After a login, await keeps the page
// hidden until this user's notes have replaced those of an earlier user.
await useAsyncData("notes", () => store.load(), { server: false });
</script>

<template>
  <div class="toolbar">
    <button type="button" class="logout-button" :disabled="store.busy" @click="logOut">Log out</button>
  </div>
  <NoteForm
    :busy="store.busy"
    :note="editingNote"
    @submit="submitNote"
    @cancel="editingNote = undefined"
  />
  <p v-if="store.error" class="error" role="alert">{{ store.error }}</p>

  <input v-model="store.query" type="search" placeholder="Search notes" aria-label="Search notes" class="search">

  <p v-if="store.notes.length === 0" class="empty">No notes yet. Write your first one above.</p>
  <p v-else-if="store.filteredNotes.length === 0" class="empty">No notes match your search.</p>
  <NoteCard
    v-for="note in store.filteredNotes"
    :key="note.id"
    :note="note"
    @remove="store.remove"
    @edit="editingNote = note"
  />
</template>

<style scoped>
.error { color: var(--danger); }
.empty { color: var(--muted); padding-top: 1.5rem; }
.search {
  width: 100%; margin: 1.5rem 0 0.75rem; padding: 0.5rem 0.65rem;
  border: 1px solid var(--line); border-radius: 4px; background: #fff; color: var(--ink);
}
</style>
