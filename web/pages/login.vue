<script setup lang="ts">
const { public: { apiBase } } = useRuntimeConfig();
const email = ref("");
const password = ref("");
const register = ref(false);
const error = ref<string | null>(null);
const busy = ref(false);

async function submit() {
  busy.value = true;
  error.value = null;
  try {
    await $fetch(`${apiBase}/api/auth/${register.value ? "register" : "login"}`, {
      method: "POST",
      body: { email: email.value, password: password.value },
      credentials: "include",
    });
    if (register.value) {
      await $fetch(`${apiBase}/api/auth/login`, {
        method: "POST",
        body: { email: email.value, password: password.value },
        credentials: "include",
      });
    }
    await navigateTo("/");
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "Unable to authenticate";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <main class="auth-shell">
    <form class="auth-form" @submit.prevent="submit">
      <h1>{{ register ? "Create your account" : "Sign in to Notes Lab" }}</h1>
      <label>Email <input v-model="email" type="email" required autocomplete="email" /></label>
      <label>Password <input v-model="password" type="password" required minlength="8" autocomplete="current-password" /></label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button type="submit" :disabled="busy">{{ busy ? "Working..." : register ? "Create account" : "Sign in" }}</button>
      <button type="button" class="link-button" @click="register = !register">
        {{ register ? "Already have an account? Sign in" : "Need an account? Register" }}
      </button>
    </form>
  </main>
</template>