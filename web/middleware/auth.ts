export default defineNuxtRouteMiddleware(async () => {
  if (import.meta.server) return;
  const { public: { apiBase } } = useRuntimeConfig();
  try {
    await $fetch(`${apiBase}/api/auth/me`, { credentials: "include" });
  } catch {
    return navigateTo("/login");
  }
});