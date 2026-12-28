import { ConflictException } from "@nestjs/common";
import { MAX_CLAIM_ATTEMPTS, MAX_NAME_ROUNDS, nameCandidates, nameKey, randomName } from "./names.js";
import { NameTakenError, ProfileBusyError, ProfileChangedError, type ProfileStore } from "./types.js";
import type { AuthenticatedUser } from "./auth.js";

export const NAME_TAKEN = "This name is already taken.";
export const NAME_CHANGED = "Your name was changed in another request. Reload and try again.";
export const NAME_BUSY = "Too many changes at the same moment. Try again.";

export class ProfileService {
  constructor(private readonly profiles: ProfileStore, private readonly random: () => number) {}

  // Gives an account without a name a free one. null if none could be claimed: the next login tries again.
  async ensureName(userId: string): Promise<string | null> {
    const current = await this.profiles.get(userId);
    if (current) return current.name;
    const tried = new Set<string>();
    let round = 1;
    for (let attempt = 0; attempt < MAX_CLAIM_ATTEMPTS; attempt++) {
      let name: string | undefined;
      while (name === undefined && round <= MAX_NAME_ROUNDS) {
        const candidates = nameCandidates(round).filter((n) => !tried.has(nameKey(n)));
        const free = await this.profiles.freeKeys(candidates.map(nameKey));
        const options = candidates.filter((n) => free.has(nameKey(n)));
        name = options[round === 1 ? Math.floor(this.random() * options.length) : 0];
        if (name === undefined) round++;
      }
      // Every listed and numbered name is taken. The claim itself checks whether this one is free.
      name ??= randomName(this.random);
      const key = nameKey(name);
      tried.add(key);
      try {
        await this.profiles.claim({ userId, name, nameKey: key }, undefined);
        return name;
      } catch (error) {
        // Another login of this account was faster: both return its name.
        if (error instanceof ProfileChangedError) return (await this.profiles.get(userId))?.name ?? null;
        if (error instanceof NameTakenError || error instanceof ProfileBusyError) continue;
        throw error;
      }
    }
    return null;
  }

  // Only the logged-in user's own data: there is no user id in the request.
  async get(user: AuthenticatedUser) {
    const profile = await this.profiles.get(user.id);
    return { name: profile?.name ?? null, email: user.email };
  }

  // Expects a valid, normalized name.
  async rename(user: AuthenticatedUser, name: string) {
    const current = await this.profiles.get(user.id);
    if (current?.name !== name) {
      try {
        await this.profiles.claim({ userId: user.id, name, nameKey: nameKey(name) }, current);
      } catch (error) {
        throw nameConflict(error);
      }
    }
    return { name, email: user.email };
  }
}

export function nameConflict(error: unknown) {
  if (error instanceof NameTakenError) return new ConflictException(NAME_TAKEN);
  if (error instanceof ProfileChangedError) return new ConflictException(NAME_CHANGED);
  if (error instanceof ProfileBusyError) return new ConflictException(NAME_BUSY);
  return error;
}
