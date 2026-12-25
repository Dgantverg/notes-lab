import { describe, expect, it } from "vitest";
import { addressKey, AttemptLimiter } from "./rate-limit.js";

function limiter(options: { limit?: number; maxEntries?: number } = {}) {
  const clock = { now: 1_000_000 };
  const instance = new AttemptLimiter({ limit: options.limit ?? 5, windowMs: 60_000, maxEntries: options.maxEntries ?? 100, now: () => clock.now });
  return { clock, limiter: instance };
}

describe("AttemptLimiter", () => {
  it("allows the limit within a window and blocks the next attempt with the remaining seconds", () => {
    const { clock, limiter: l } = limiter();
    for (let i = 0; i < 5; i++) expect(l.hit("a")).toEqual({ allowed: true });
    expect(l.hit("a")).toEqual({ allowed: false, retryAfterSeconds: 60 });
    clock.now += 20_500;
    expect(l.hit("a")).toEqual({ allowed: false, retryAfterSeconds: 40 });
    clock.now += 39_000;
    expect(l.hit("a")).toEqual({ allowed: false, retryAfterSeconds: 1 });
    // Other keys have their own counter.
    expect(l.hit("b")).toEqual({ allowed: true });
  });

  it("does not extend the window for blocked attempts and allows again after 60 seconds", () => {
    const { clock, limiter: l } = limiter();
    for (let i = 0; i < 5; i++) l.hit("a");
    for (let i = 0; i < 50; i++) {
      clock.now += 1_000;
      expect(l.hit("a").allowed).toBe(false);
    }
    clock.now += 9_999;
    expect(l.hit("a")).toEqual({ allowed: false, retryAfterSeconds: 1 });
    clock.now += 1;
    expect(l.hit("a")).toEqual({ allowed: true });
    for (let i = 0; i < 4; i++) expect(l.hit("a")).toEqual({ allowed: true });
    expect(l.hit("a")).toEqual({ allowed: false, retryAfterSeconds: 60 });

    // clear() starts the key again.
    l.clear("a");
    expect(l.hit("a")).toEqual({ allowed: true });
  });

  it("removes expired entries and never keeps more than the cap", () => {
    const { clock, limiter: l } = limiter({ limit: 1, maxEntries: 3 });
    for (const key of ["a", "b", "c"]) l.hit(key);
    expect(l.size).toBe(3);

    clock.now += 60_000;
    l.hit("d");
    // a, b and c had expired and were removed.
    expect(l.size).toBe(1);

    clock.now += 1_000;
    for (const key of ["e", "f"]) l.hit(key);
    expect(l.size).toBe(3);
    // Full and nothing expired: the oldest entry (d) is dropped.
    l.hit("g");
    expect(l.size).toBe(3);
    expect(l.hit("d")).toEqual({ allowed: true });
    expect(l.size).toBe(3);
    // e was the oldest and was dropped for d; f and g are still counted.
    expect(l.hit("f").allowed).toBe(false);
    expect(l.hit("g").allowed).toBe(false);
    for (let i = 0; i < 1_000; i++) l.hit(`key-${i}`);
    expect(l.size).toBe(3);
  });
});

describe("addressKey", () => {
  it("groups IPv6 addresses by /64 and counts IPv4 written as IPv6 as IPv4", () => {
    const sameNetwork = ["2001:db8:1:2::1", "2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:0DB8:0001:0002:0:0:0:9", "fe80::1%eth0"];
    expect(addressKey(sameNetwork[0])).toBe("2001:0db8:0001:0002::/64");
    expect(addressKey(sameNetwork[1])).toBe("2001:0db8:0001:0002::/64");
    expect(addressKey(sameNetwork[2])).toBe("2001:0db8:0001:0002::/64");
    expect(addressKey(sameNetwork[3])).toBe("fe80:0000:0000:0000::/64");
    expect(addressKey("2001:db8:1:3::1")).toBe("2001:0db8:0001:0003::/64");
    expect(addressKey("::1")).toBe("0000:0000:0000:0000::/64");

    for (const mapped of ["::ffff:203.0.113.7", "::FFFF:203.0.113.7", "::ffff:cb00:7107", "0:0:0:0:0:ffff:203.0.113.7", "203.0.113.7"]) {
      expect(addressKey(mapped), mapped).toBe("203.0.113.7");
    }
    for (const invalid of [undefined, "", "not-an-ip", "203.0.113.256", "1:2:3:4:5:6:7:8:9", "1::2::3"]) {
      expect(addressKey(invalid), String(invalid)).toBe("unknown");
    }
  });
});
