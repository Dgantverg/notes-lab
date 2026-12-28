<script setup lang="ts">
const store = useNotesStore();
// Only one note is edited at a time.
const editingId = ref<string>();
definePageMeta({ middleware: "auth" });
// Start every visit with an empty search, so it never carries over to another user.
store.query = "";

// Only the browser has the login cookie, so the notes load there, after the
// server-rendered page has been hydrated. After a login, await keeps the page
// hidden until this user's notes have replaced those of an earlier user.
await useAsyncData("notes", () => store.load(), { server: false });
</script>

<template>
  <h1>Notes</h1>
  <p class="lede">Notes live in DynamoDB. Images go from your browser straight to S3.</p>
  <!-- The key empties the form when another user signs in, but not when a login expires. -->
  <NoteForm :key="store.userId" class="new-note" :busy="store.busy" :save="store.create" />

  <input v-model="store.query" type="search" placeholder="Search notes" aria-label="Search notes" class="search">

  <p v-if="store.notes.length === 0" class="empty">No notes yet. Write your first one above.</p>
  <p v-else-if="store.filteredNotes.length === 0" class="empty">No notes match your search.</p>
  <NoteCard
    v-for="note in store.filteredNotes"
    :key="note.id"
    :note="note"
    :busy="store.busy"
    :editing="editingId === note.id"
    @edit="editingId = note.id"
    @cancel="editingId = undefined"
    @remove="store.remove"
  />
</template>

<style scoped>
.new-note { padding-bottom: 1.5rem; border-bottom: 1px solid var(--line); }
.empty { color: var(--muted); padding-top: 1.5rem; }
.search {
  width: 100%; margin: 1.5rem 0 0.75rem; padding: 0.5rem 0.65rem;
  border: 1px solid var(--line); border-radius: 4px; background: #fff; color: var(--ink);
}
</style>
