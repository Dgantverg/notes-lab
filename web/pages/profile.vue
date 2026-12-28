<script setup lang="ts">
const store = useNotesStore();
// Only one note is edited at a time.
const editingId = ref<string>();
definePageMeta({ middleware: "auth" });

// Only the browser has the login cookie, so the profile and the notes load there.
await useAsyncData("profile", () => Promise.all([store.loadProfile(), store.load()]), { server: false });

// Only this user's own profile: never an earlier user's email after a switch in another tab.
const email = computed(() => (store.profile && store.profile.userId === store.userId ? store.profile.email : ""));
</script>

<template>
  <h1>Profile</h1>
  <!-- The key refills the form when another user signs in. -->
  <ProfileNameForm :key="store.userId" />
  <p class="profile-email">
    <span>Email: {{ email }}</span>
    <span class="hint">Only you can see this</span>
  </p>

  <h2 class="profile-notes">Your notes</h2>
  <p v-if="store.notes.length === 0" class="empty">No notes yet.</p>
  <NoteCard
    v-for="note in store.notes"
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
.empty { color: var(--muted); padding-top: 1rem; }
</style>
