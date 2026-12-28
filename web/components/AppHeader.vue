<script setup lang="ts">
const store = useNotesStore();

// Loads the name for the header once per user, and only when logged in.
watch(() => [store.authStatus, store.userId], () => {
  if (store.authStatus === "in") store.ensureProfile();
}, { immediate: true });

async function logOut() {
  if (await store.logout()) await navigateTo("/login");
}
</script>

<template>
  <header class="site-header">
    <NuxtLink to="/" class="site-name">Notes lab</NuxtLink>
    <!-- Empty in the server HTML and until the browser has checked the login. -->
    <ClientOnly>
      <div v-if="store.authStatus === 'in'" class="site-status">
        <NuxtLink to="/profile" class="profile-link">{{ store.profile?.name ?? "Profile" }}</NuxtLink>
        <button type="button" class="btn btn-secondary" :disabled="store.busy" @click="logOut">Log out</button>
      </div>
      <NuxtLink v-else-if="store.authStatus === 'out'" to="/login" class="btn-link">Sign in</NuxtLink>
    </ClientOnly>
  </header>
</template>
