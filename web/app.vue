<template>
  <main class="shell">
    <h1>Notes lab</h1>
    <p class="lede">Notes live in DynamoDB. Images go from your browser straight to S3.</p>
    <NuxtPage />
  </main>
</template>

<style>
.shell { max-width: 40rem; margin: 0 auto; padding: 2.5rem 1.25rem 4rem; }
h1 { margin: 0; font-size: 2rem; letter-spacing: -0.01em; }
.lede { margin: 0.25rem 0 2rem; color: var(--muted); }
</style>
