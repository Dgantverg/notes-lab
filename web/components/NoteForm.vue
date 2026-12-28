<script setup lang="ts">
import type { NoteDto } from "~/stores/notes";

type Payload = { title: string; body: string; image?: File };

const emit = defineEmits<{ cancel: [] }>();
// save resolves true only when the note was saved. props.note is read once, when the form mounts.
const props = defineProps<{ busy: boolean; note?: NoteDto; save: (p: Payload) => Promise<boolean> }>();

const title = ref(props.note?.title ?? "");
const body = ref(props.note?.body ?? "");
const image = ref<File>();
const fileInput = ref<HTMLInputElement | null>(null);

function onFile(event: Event) {
  image.value = (event.target as HTMLInputElement).files?.[0];
}

// Title, text and image stay unless the save worked.
async function onSubmit() {
  if ((await props.save({ title: title.value, body: body.value, image: image.value })) && !props.note) reset();
}

function reset() {
  title.value = "";
  body.value = "";
  image.value = undefined;
  if (fileInput.value) fileInput.value.value = "";
}

function onCancel() {
  emit("cancel");
  reset();
}
</script>

<template>
  <form class="form" @submit.prevent="onSubmit">
    <label>
      Title
      <input v-model="title" required maxlength="100" />
    </label>
    <label>
      Note
      <textarea v-model="body" rows="3" maxlength="2000" />
    </label>
    <label>
      Image (JPEG or PNG)
      <input ref="fileInput" type="file" accept="image/jpeg,image/png" @change="onFile" />
    </label>
    <div class="actions">
      <button type="submit" class="btn btn-primary" :disabled="busy">{{ busy ? "Saving…" : note ? "Update note" : "Save note" }}</button>
      <button v-if="note" type="button" class="btn btn-secondary" :disabled="busy" @click="onCancel">Cancel</button>
    </div>
  </form>
</template>

<style scoped>
.form { display: grid; gap: 0.9rem; }
label { display: grid; gap: 0.25rem; color: var(--muted); font-size: 0.9rem; }
input[type="text"], input:not([type]), textarea {
  padding: 0.5rem 0.65rem; border: 1px solid var(--line); border-radius: 4px; background: #fff; color: var(--ink);
}
.actions { display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: center; }
</style>
