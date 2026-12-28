<script setup lang="ts">
const store = useNotesStore();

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
        <span>Logged in</span>
        <button type="button" class="btn btn-secondary" :disabled="store.busy" @click="logOut">Log out</button>
      </div>
      <NuxtLink v-else-if="store.authStatus === 'out'" to="/login" class="btn-link">Sign in</NuxtLink>
    </ClientOnly>
  </header>
</template>
