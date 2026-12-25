import { isIP } from "node:net";

// Limits for login and registration (NL-14). They share the counters.
// The counters live in this API instance's memory and start again after a restart.
export const WINDOW_MS = 60_000;
export const ADDRESS_LIMIT = 20;
export const ACCOUNT_LIMIT = 5;
// Per counter: bounds memory to a few MB, far above normal use.
export const MAX_ENTRIES = 10_000;

export type AttemptResult = { allowed: true } | { allowed: false; retryAfterSeconds: number };

interface Entry {
  count: number;
  resetAt: number;
}

export interface LimiterOptions {
  limit: number;
  windowMs: number;
  maxEntries: number;
  now: () => number;
}

// A fixed window per key. A blocked attempt does not change the entry, so it never extends the wait.
// hit() is synchronous: parallel requests cannot slip past the limit.
export class AttemptLimiter {
  private readonly entries = new Map<string, Entry>();

  constructor(private readonly options: LimiterOptions) {}

  get size() {
    return this.entries.size;
  }

  hit(key: string): AttemptResult {
    const now = this.options.now();
    const entry = this.entries.get(key);
    if (!entry || entry.resetAt <= now) {
      if (entry) this.entries.delete(key);
      this.makeRoom(now);
      // Map keeps insertion order, so the first entry is always the oldest.
      this.entries.set(key, { count: 1, resetAt: now + this.options.windowMs });
      return { allowed: true };
    }
    if (entry.count >= this.options.limit) {
      return { allowed: false, retryAfterSeconds: Math.max(1, Math.ceil((entry.resetAt - now) / 1000)) };
    }
    entry.count += 1;
    return { allowed: true };
  }

  clear(key: string) {
    this.entries.delete(key);
  }

  // Removes expired entries; if the counter is still full, drops the oldest one.
  // Refusing new keys instead would let an attacker with many addresses lock everyone out.
  private makeRoom(now: number) {
    if (this.entries.size < this.options.maxEntries) return;
    for (const [key, entry] of this.entries) if (entry.resetAt <= now) this.entries.delete(key);
    while (this.entries.size >= this.options.maxEntries) {
      const oldest = this.entries.keys().next().value;
      if (oldest === undefined) break;
      this.entries.delete(oldest);
    }
  }
}

// Expands an IPv6 address (without zone id) to 8 groups of 4 hex digits, or undefined.
function expandIpv6(ip: string): string[] | undefined {
  let address = ip.toLowerCase();
  const embedded = /^(.*:)(\d+\.\d+\.\d+\.\d+)$/.exec(address);
  if (embedded) {
    const bytes = embedded[2]!.split(".").map(Number);
    address = `${embedded[1]}${((bytes[0]! << 8) | bytes[1]!).toString(16)}:${((bytes[2]! << 8) | bytes[3]!).toString(16)}`;
  }
  const halves = address.split("::");
  if (halves.length > 2) return undefined;
  const head = halves[0] ? halves[0].split(":") : [];
  const tail = halves.length === 2 && halves[1] ? halves[1].split(":") : [];
  const missing = 8 - head.length - tail.length;
  if (halves.length === 1 ? missing !== 0 : missing < 1) return undefined;
  const groups = [...head, ...Array<string>(halves.length === 2 ? missing : 0).fill("0"), ...tail];
  return groups.map((group) => group.padStart(4, "0"));
}

// The key for the address counter. IPv6 addresses are grouped by /64, because one user usually
// gets a whole /64. IPv4 written as IPv6 (::ffff:a.b.c.d) counts as plain IPv4.
export function addressKey(ip: string | undefined): string {
  if (!ip) return "unknown";
  const address = ip.split("%")[0]!;
  const version = isIP(address);
  if (version === 4) return address;
  if (version !== 6) return "unknown";
  const groups = expandIpv6(address);
  if (!groups) return "unknown";
  if (groups.slice(0, 5).every((group) => group === "0000") && groups[5] === "ffff") {
    const [high, low] = [parseInt(groups[6]!, 16), parseInt(groups[7]!, 16)];
    return [high >> 8, high & 255, low >> 8, low & 255].join(".");
  }
  return `${groups.slice(0, 4).join(":")}::/64`;
}
