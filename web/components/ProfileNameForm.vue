<script setup lang="ts">
const store = useNotesStore();
const typed = ref("");
// Start every visit without an old error.
store.nameError = null;

// Refills from a newly loaded profile or after a successful save. A failed save leaves the profile
// unchanged, so the typed name stays.
watch(() => store.profile, (p) => {
  if (p && p.userId === store.userId) typed.value = p.name ?? "";
}, { immediate: true });

async function submit() {
  await store.saveName(typed.value);
}
</script>

<template>
  <form class="profile-name" @submit.prevent="submit">
    <label>
      Name
      <input v-model="typed" type="text" required maxlength="40" autocomplete="nickname" />
    </label>
    <button type="submit" class="btn btn-primary" :disabled="store.busy">{{ store.busy ? "Saving..." : "Save name" }}</button>
    <p v-if="store.nameError" class="error" role="alert">{{ store.nameError }}</p>
  </form>
</template>
