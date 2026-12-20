<script setup lang="ts">
import type { NoteDto } from "~/stores/notes";

const store = useNotesStore();
const editingNote = ref<NoteDto>();
definePageMeta({ middleware: "auth" });

async function submitNote(payload: { title: string; body: string; image?: File }) {
  if (editingNote.value) {
    await store.update(editingNote.value.id, payload);
    if (!store.error) editingNote.value = undefined;
    return;
  }
  await store.create(payload);
}

// Runs on the server for the first render, then the state is hydrated in the browser.
if (import.meta.client) await useAsyncData("notes", () => store.load());
</script>

<template>
  <NoteForm
    :busy="store.busy"
    :note="editingNote"
    @submit="submitNote"
    @cancel="editingNote = undefined"
  />
  <p v-if="store.error" class="error" role="alert">{{ store.error }}</p>

  <p v-if="store.notes.length === 0" class="empty">No notes yet. Write your first one above.</p>
  <NoteCard
    v-for="note in store.notes"
    :key="note.id"
    :note="note"
    @remove="store.remove"
    @edit="editingNote = note"
  />
</template>

<style scoped>
.error { color: var(--danger); }
.empty { color: var(--muted); padding-top: 1.5rem; }
</style>
