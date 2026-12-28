<script setup lang="ts">
import type { NoteDto } from "~/stores/notes";

const props = defineProps<{ note: NoteDto; busy: boolean; editing: boolean }>();
const emit = defineEmits<{ remove: [id: string]; edit: [id: string]; cancel: [] }>();
const store = useNotesStore();
// Delete asks first; only the second click deletes.
const confirming = ref(false);

const created = computed(() =>
  new Date(props.note.createdAt).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }),
);

// On a failure the card stays in edit mode with the typed text.
async function saveEdit(p: { title: string; body: string; image?: File }) {
  const ok = await store.update(props.note.id, p);
  if (ok) emit("cancel");
  return ok;
}
</script>

<template>
  <article class="card">
    <NoteForm v-if="editing" :note="note" :busy="busy" :save="saveEdit" @cancel="emit('cancel')" />
    <template v-else>
      <header>
        <h2>{{ note.title }}</h2>
        <time :datetime="note.createdAt">{{ created }}</time>
      </header>
      <p v-if="note.body">{{ note.body }}</p>
      <img v-if="note.imageUrl" :src="note.imageUrl" :alt="`Image for ${note.title}`" loading="lazy" />
      <div v-if="confirming" class="actions">
        <p class="confirm">Delete this note?</p>
        <button type="button" class="btn btn-danger" :disabled="busy" @click="emit('remove', note.id)">Delete</button>
        <button type="button" class="btn btn-secondary" @click="confirming = false">Cancel</button>
      </div>
      <div v-else class="actions">
        <button type="button" class="btn btn-secondary" @click="emit('edit', note.id)">Edit</button>
        <button type="button" class="btn btn-danger" @click="confirming = true">Delete</button>
      </div>
    </template>
  </article>
</template>

<style scoped>
header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 0.25rem 1rem; }
h2 { margin: 0; font-size: 1.2rem; overflow-wrap: anywhere; }
time { color: var(--muted); font-size: 0.85rem; white-space: nowrap; }
p { margin: 0.5rem 0; white-space: pre-wrap; overflow-wrap: anywhere; }
img { display: block; max-width: 100%; max-height: 22rem; margin: 0.75rem 0; border-radius: 4px; }
.actions { display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: center; margin-top: 0.75rem; }
.confirm { margin: 0; flex-basis: 100%; }
</style>
