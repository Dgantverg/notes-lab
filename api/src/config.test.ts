import { randomBytes } from "node:crypto";
import { afterEach, expect, it, vi } from "vitest";

const strong = randomBytes(32).toString("base64");

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

it.each([undefined, "", "change-me", "too-short", "local-development-secret-change-me"])(
  "does not start with a missing, short or published JWT secret: %s",
  async (secret) => {
    vi.stubEnv("JWT_SECRET", secret);
    await expect(import("./config.js")).rejects.toThrow("Set JWT_SECRET");
  },
);

it("starts with a strong JWT secret", async () => {
  vi.stubEnv("JWT_SECRET", strong);
  expect((await import("./config.js")).config.jwtSecret).toBe(strong);
});
