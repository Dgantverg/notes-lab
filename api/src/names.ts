import { NAME_LIST } from "./name-list.js";

export const NAME_MIN = 2;
export const NAME_MAX = 40;
// Raw characters before NFKC, which can make text up to 18 times longer.
export const NAME_INPUT_MAX = 200;
// Each round is one BatchGet of 60 keys (DynamoDB allows 100).
// After the last round, names get a random number, so they cannot run out and a login does few reads.
export const MAX_NAME_ROUNDS = 3;
// Claims per login, so a login does bounded work.
export const MAX_CLAIM_ATTEMPTS = 5;
export const NAME_RULES = "Use 2 to 40 letters, digits, spaces or . ' - _, with at least one letter.";
// The website uses these as labels (NL-26).
const RESERVED = ["you", "unnamed user"];

export function normalizeName(raw: string) {
  return raw.normalize("NFKC").replace(/ +/g, " ").trim();
}

// Names are compared by this key: "Frodo", "frodo" and " Frodo " are the same name.
export function nameKey(name: string) {
  return normalizeName(name).toLowerCase();
}

// Expects a normalized name. Invisible letters such as U+3164 are \p{L} but Default_Ignorable.
export function isValidName(name: string) {
  const length = [...name].length;
  return length >= NAME_MIN
    && length <= NAME_MAX
    && /^[\p{L}\p{Nd} .'_-]+$/u.test(name)
    && /\p{L}/u.test(name)
    && !/\p{Default_Ignorable_Code_Point}/u.test(name)
    && !RESERVED.includes(nameKey(name));
}

// Round 1 is the list; later rounds number it: "Frodo 2", "Samwise 2", ...
export function nameCandidates(round: number): string[] {
  return round === 1 ? [...NAME_LIST] : NAME_LIST.map((name) => `${name} ${round}`);
}

// A list name with a random number from 1000 to 999999. `random` returns 0 to below 1, like Math.random.
export function randomName(random: () => number) {
  const name = NAME_LIST[Math.floor(random() * NAME_LIST.length)]!;
  return `${name} ${1000 + Math.floor(random() * 999_000)}`;
}
