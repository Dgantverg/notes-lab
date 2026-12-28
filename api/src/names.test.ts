import { describe, expect, it } from "vitest";
import { NAME_LIST } from "./name-list.js";
import { isValidName, nameCandidates, nameKey, normalizeName, randomName } from "./names.js";

const valid = (raw: string) => isValidName(normalizeName(raw));

describe("names", () => {
  it("normalizes with NFKC, trims and joins spaces, and compares names ignoring case", () => {
    expect(normalizeName("  Tom    Bombadil ")).toBe("Tom Bombadil");
    expect(normalizeName("Ｆｒｏｄｏ")).toBe("Frodo");
    expect(new Set(["Frodo", "frodo", " Frodo "].map(nameKey))).toEqual(new Set(["frodo"]));
  });

  it("accepts 2 to 40 letters of any language, digits, spaces and . ' - _ with at least one letter", () => {
    for (const name of ["Al", "Ghân-buri-Ghân", "Мария", "山田 太郎", "J.R.R. O'Neil_2", "a".repeat(40)]) expect(valid(name)).toBe(true);
    for (const name of ["A", "a".repeat(41), "12", "--", ""]) expect(valid(name)).toBe(false);
  });

  it("rejects invisible characters, tabs, symbols, names without a letter and the reserved names You and Unnamed user", () => {
    for (const name of ["Fro\u200Bdo", "Fro\u00ADdo", "Fro\tdo", "Fro\ndo", "<b>Frodo</b>", "Frodo!", "Frodo\u2019s", "x\u0301x", "123 456", "You", " you ", "Unnamed  user"]) {
      expect(valid(name)).toBe(false);
    }
  });

  it("rejects the invisible letters U+3164, U+FFA0 and U+115F after normalizing", () => {
    for (const filler of ["\u3164", "\uFFA0", "\u115F"]) {
      expect(valid(`Frodo${filler}`)).toBe(false);
      expect(valid(`${filler}${filler}`)).toBe(false);
    }
  });

  it("has 60 valid, distinct, unreserved names in the list and numbers them from 2 when the list is used up", () => {
    expect(NAME_LIST).toHaveLength(60);
    expect(new Set(NAME_LIST.map(nameKey)).size).toBe(60);
    for (const name of NAME_LIST) expect(normalizeName(name) === name && isValidName(name)).toBe(true);
    expect(nameCandidates(1)).toEqual([...NAME_LIST]);
    expect(nameCandidates(2)[0]).toBe("Frodo 2");
    expect(nameCandidates(20).every((name) => isValidName(name))).toBe(true);
  });

  it("adds a random number from 1000 to 999999 to a list name", () => {
    expect(randomName(() => 0)).toBe("Frodo 1000");
    expect(randomName(() => 0.9999999)).toBe("Glóin 999999");
    expect(NAME_LIST.every((name) => isValidName(`${name} 999999`))).toBe(true);
  });
});
