<script setup lang="ts">
import type { NoteDto } from "~/stores/notes";

const emit = defineEmits<{
  submit: [payload: { title: string; body: string; image?: File }];
  cancel: [];
}>();
const props = defineProps<{ busy: boolean; note?: NoteDto }>();

const title = ref(props.note?.title ?? "");
const body = ref(props.note?.body ?? "");
const image = ref<File>();
const fileInput = ref<HTMLInputElement | null>(null);

watch(() => props.note, (note) => {
  title.value = note?.title ?? "";
  body.value = note?.body ?? "";
  image.value = undefined;
  if (fileInput.value) fileInput.value.value = "";
});

function onFile(event: Event) {
  image.value = (event.target as HTMLInputElement).files?.[0];
}

function onSubmit() {
  emit("submit", { title: title.value, body: body.value, image: image.value });
  if (!props.note) reset();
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
      <button type="submit" :disabled="busy">{{ busy ? "Saving…" : note ? "Update note" : "Save note" }}</button>
      <button v-if="note" type="button" class="cancel" :disabled="busy" @click="onCancel">Cancel</button>
    </div>
  </form>
</template>

<style scoped>
.form { display: grid; gap: 0.9rem; padding-bottom: 1.5rem; border-bottom: 1px solid var(--line); }
label { display: grid; gap: 0.25rem; color: var(--muted); font-size: 0.9rem; }
input[type="text"], input:not([type]), textarea {
  padding: 0.5rem 0.65rem; border: 1px solid var(--line); border-radius: 4px; background: #fff; color: var(--ink);
}
button {
  justify-self: start; padding: 0.5rem 1.1rem; border: 0; border-radius: 4px;
  background: var(--accent); color: #fff; cursor: pointer;
}
button:disabled { opacity: 0.6; cursor: progress; }
.actions { display: flex; gap: 0.75rem; align-items: center; }
.cancel { background: none; color: var(--ink); text-decoration: underline; }
</style>
