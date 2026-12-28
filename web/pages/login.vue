<script setup lang="ts">
const store = useNotesStore();
const email = ref("");
const password = ref("");
const register = ref(false);
const name = ref("");
// The notes page shares store.error: start without its old error.
store.error = null;

// The fields keep what was typed when this fails.
async function submit() {
  if (await store.login(email.value, password.value, register.value, register.value ? name.value : undefined)) await navigateTo("/");
}
</script>

<template>
  <div class="auth-shell">
    <form class="auth-form" @submit.prevent="submit">
      <h1>{{ register ? "Create your account" : "Sign in to Notes Lab" }}</h1>
      <label>Email <input v-model="email" type="email" required autocomplete="email" /></label>
      <label>Password <input v-model="password" type="password" required minlength="8" autocomplete="current-password" /></label>
      <label v-if="register">
        Name (optional)
        <input v-model="name" type="text" maxlength="40" autocomplete="nickname" aria-describedby="name-hint" />
        <span id="name-hint" class="hint">Leave it empty and a name is chosen for you.</span>
      </label>
      <p v-if="store.error" class="error" role="alert">{{ store.error }}</p>
      <button type="submit" class="btn btn-primary" :disabled="store.busy">{{ store.busy ? "Working..." : register ? "Create account" : "Sign in" }}</button>
      <button type="button" class="btn btn-link" @click="register = !register">
        {{ register ? "Already have an account? Sign in" : "Need an account? Register" }}
      </button>
    </form>
  </div>
</template>