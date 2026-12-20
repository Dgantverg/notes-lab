export default defineNuxtConfig({
  compatibilityDate: "2025-01-01",
  devtools: { enabled: true },
  modules: ["@pinia/nuxt"],
  css: ["~/assets/main.css"],
  typescript: { strict: true },
  // Override at runtime with NUXT_PUBLIC_API_BASE (e.g. your deployed API URL).
  runtimeConfig: { public: { apiBase: "http://localhost:3001" } },
});
