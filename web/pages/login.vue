<script setup lang="ts">
const store = useNotesStore();
const email = ref("");
const password = ref("");
const register = ref(false);
// The notes page shares store.error: start without its old error.
store.error = null;

async function submit() {
  if (await store.login(email.value, password.value, register.value)) await navigateTo("/");
}
</script>

<template>
  <div class="auth-shell">
    <form class="auth-form" @submit.prevent="submit">
      <h1>{{ register ? "Create your account" : "Sign in to Notes Lab" }}</h1>
      <label>Email <input v-model="email" type="email" required autocomplete="email" /></label>
      <label>Password <input v-model="password" type="password" required minlength="8" autocomplete="current-password" /></label>
      <p v-if="store.error" class="error" role="alert">{{ store.error }}</p>
      <button type="submit" class="btn btn-primary" :disabled="store.busy">{{ store.busy ? "Working..." : register ? "Create account" : "Sign in" }}</button>
      <button type="button" class="btn btn-link" @click="register = !register">
        {{ register ? "Already have an account? Sign in" : "Need an account? Register" }}
      </button>
    </form>
  </div>
</template>