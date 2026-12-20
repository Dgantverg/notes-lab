<script setup lang="ts">
import type { NoteDto } from "~/stores/notes";

const props = defineProps<{ note: NoteDto }>();
defineEmits<{ remove: [id: string]; edit: [id: string] }>();

const created = computed(() =>
  new Date(props.note.createdAt).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }),
);
</script>

<template>
  <article class="note">
    <header>
      <h2>{{ note.title }}</h2>
      <time :datetime="note.createdAt">{{ created }}</time>
    </header>
    <p v-if="note.body">{{ note.body }}</p>
    <img v-if="note.imageUrl" :src="note.imageUrl" :alt="`Image for ${note.title}`" loading="lazy" />
    <button type="button" @click="$emit('remove', note.id)">Delete</button>
    <button type="button" @click="$emit('edit', note.id)">Edit</button>
  </article>
</template>

<style scoped>
.note { padding: 1.25rem 0; border-bottom: 1px solid var(--line); }
header { display: flex; justify-content: space-between; align-items: baseline; gap: 1rem; }
h2 { margin: 0; font-size: 1.2rem; }
time { color: var(--muted); font-size: 0.85rem; white-space: nowrap; }
p { margin: 0.5rem 0; white-space: pre-wrap; }
img { display: block; max-width: 100%; max-height: 22rem; margin: 0.75rem 0; border-radius: 4px; }
button { padding: 0; border: 0; background: none; color: var(--danger); cursor: pointer; text-decoration: underline; }
</style>
