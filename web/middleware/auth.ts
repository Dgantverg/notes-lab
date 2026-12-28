export default defineNuxtRouteMiddleware(async () => {
  if (import.meta.server) return;
  if (!(await useNotesStore().checkLogin())) return navigateTo("/login");
});
