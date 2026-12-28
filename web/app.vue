<script setup lang="ts">
const store = useNotesStore();
const route = useRoute();

// Checked again when the tab becomes visible. No timer and no automatic redirect,
// so the user can copy unsaved text after the login has expired.
function onVisible() {
  if (document.visibilityState === "visible") store.checkLogin();
}

onMounted(() => {
  if (store.authStatus === "unknown") store.checkLogin();
  document.addEventListener("visibilitychange", onVisible);
});
onBeforeUnmount(() => document.removeEventListener("visibilitychange", onVisible));
</script>

<template>
  <AppHeader />
  <main class="shell">
    <div v-if="store.sessionExpired || (store.error && route.path !== '/login')" class="messages">
      <p v-if="store.sessionExpired" role="alert">Your login has expired. Sign in again.</p>
      <p v-if="store.error && route.path !== '/login'" class="error" role="alert">{{ store.error }}</p>
    </div>
    <NuxtPage />
  </main>
</template>

<style>
h1 { margin: 0; font-size: 2rem; letter-spacing: -0.01em; }
.lede { margin: 0.25rem 0 2rem; color: var(--muted); }
</style>
