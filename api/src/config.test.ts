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

it.each(["", "6", "-1", "01", " 1", "1 ", "1.0", "one", "10"])(
  "does not start with an invalid TRUST_PROXY_HOPS: %s",
  async (hops) => {
    vi.stubEnv("JWT_SECRET", strong);
    vi.stubEnv("TRUST_PROXY_HOPS", hops);
    await expect(import("./config.js")).rejects.toThrow("Set TRUST_PROXY_HOPS to a whole number from 0 to 5");
  },
);

it("uses 0 proxy hops by default and accepts 0 to 5", async () => {
  vi.stubEnv("JWT_SECRET", strong);
  vi.stubEnv("TRUST_PROXY_HOPS", undefined);
  const { config, parseTrustProxyHops } = await import("./config.js");
  expect(config.trustProxyHops).toBe(0);
  for (const hops of [0, 1, 2, 3, 4, 5]) expect(parseTrustProxyHops(String(hops))).toBe(hops);

  vi.resetModules();
  vi.stubEnv("TRUST_PROXY_HOPS", "2");
  expect((await import("./config.js")).config.trustProxyHops).toBe(2);
});
