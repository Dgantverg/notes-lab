import { beforeEach, describe, expect, it } from "vitest";
import { findLeftovers, parseCleanupArgs, runCleanup, type CleanupStorage, type NoteFiles, type StoredFile } from "./cleanup.js";

const NOW = new Date("2026-01-10T12:00:00.000Z");
const HOUR = 60 * 60 * 1000;
const file = (key: string, ageHours = 48): StoredFile => ({ key, lastModified: new Date(NOW.getTime() - ageHours * HOUR) });

class FakeStorage implements CleanupStorage {
  removed: string[] = [];
  files: StoredFile[] = [file("images/used.png"), file("images/left.png"), file("thumbnails/used.jpg"), file("thumbnails/left.jpg")];
  notes: NoteFiles[] = [{ imageKey: "images/used.png" }, {}];
  filesError?: Error;
  notesError?: Error;
  undeletable?: string;
  async listFiles() { if (this.filesError) throw this.filesError; return this.files; }
  async listNotes() { if (this.notesError) throw this.notesError; return this.notes; }
  async removeFile(key: string) {
    if (key === this.undeletable) throw s3Error();
    this.removed.push(key);
  }
}
const s3Error = () => Object.assign(new Error("https://s3.test/images/left.png?X-Amz-Signature=abc arn:aws:s3:::internal-bucket"), {
  name: "AccessDenied", $metadata: { httpStatusCode: 403 },
});

describe("findLeftovers", () => {
  it("finds files and thumbnails that no note uses", () => {
    expect(findLeftovers([file("images/a.png"), file("thumbnails/a.jpg")], [{}], NOW)).toEqual(["images/a.png", "thumbnails/a.jpg"]);
  });

  it("keeps the image, the pending image and their thumbnails", () => {
    const files = ["images/a.png", "images/a-new.png", "thumbnails/a.jpg", "thumbnails/a-new.jpg"].map((key) => file(key));
    expect(findLeftovers(files, [{ imageKey: "images/a.png", pendingImageKey: "images/a-new.png" }], NOW)).toEqual([]);
  });

  it("keeps files younger than one day and files without a date", () => {
    const files = [file("images/new.png", 23.9), file("images/future.png", -5), { key: "images/unknown.png" }, file("images/old.png", 24)];
    expect(findLeftovers(files, [{}], NOW)).toEqual(["images/old.png"]);
  });

  it("ignores files outside images/ and thumbnails/", () => {
    expect(findLeftovers([file("backup/a.png"), file("images/"), file("x/images/a.png")], [{}], NOW)).toEqual([]);
  });
});

describe("parseCleanupArgs", () => {
  it("lists by default and deletes only with exactly --delete", () => {
    expect(parseCleanupArgs([])).toEqual({ deleteFiles: false });
    expect(parseCleanupArgs(["--delete"])).toEqual({ deleteFiles: true });
    for (const args of [["--Delete"], ["-d"], ["--delete=false"], ["--delete", "--dry-run"]]) {
      expect(() => parseCleanupArgs(args)).toThrow("Unknown option");
    }
  });
});

describe("runCleanup", () => {
  let storage: FakeStorage;
  let lines: string[];
  const run = (deleteFiles: boolean) => runCleanup(storage, { deleteFiles, now: NOW, log: (line) => lines.push(line) });

  beforeEach(() => {
    storage = new FakeStorage();
    lines = [];
  });

  it("only lists the leftover files without --delete", async () => {
    expect(await run(false)).toBe(true);
    expect(storage.removed).toEqual([]);
    expect(lines).toContain("Would delete images/left.png");
    expect(lines).toContain("Would delete thumbnails/left.jpg");
  });

  it("deletes only the leftover files with --delete", async () => {
    expect(await run(true)).toBe(true);
    expect(storage.removed).toEqual(["images/left.png", "thumbnails/left.jpg"]);
  });

  it("deletes nothing if it cannot read all files or notes", async () => {
    for (const field of ["filesError", "notesError"] as const) {
      storage = new FakeStorage();
      storage[field] = s3Error();
      expect(await run(true)).toBe(false);
      expect(storage.removed).toEqual([]);
    }
    expect(lines).toEqual(Array(2).fill("Stopped, nothing was deleted. Could not read all files and notes: AccessDenied, status 403"));
  });

  it("deletes nothing if no note uses any of the files, as with a wrong table", async () => {
    for (const notes of [[], [{}, {}], [{ imageKey: "images/other.png" }]]) {
      storage.notes = notes;
      lines = [];
      expect(await run(true)).toBe(false);
      expect(storage.removed).toEqual([]);
      expect(lines.at(-1)).toBe("Stopped, nothing was deleted. No note uses any of the files: check TABLE_NAME and BUCKET_NAME.");
    }
  });

  it("still lists the files if no note uses any of them, with a warning", async () => {
    storage.notes = [{}];
    expect(await run(false)).toBe(true);
    expect(storage.removed).toEqual([]);
    expect(lines).toContain("Would delete images/left.png");
    expect(lines.at(-1)).toBe("Nothing was deleted, and --delete would refuse to. No note uses any of the files: check TABLE_NAME and BUCKET_NAME.");
  });

  it("logs a failed deletion without links and deletes the rest", async () => {
    storage.undeletable = "images/left.png";
    expect(await run(true)).toBe(false);
    expect(storage.removed).toEqual(["thumbnails/left.jpg"]);
    expect(lines).toContain("Could not delete images/left.png: AccessDenied, status 403");
    expect(lines.join("\n")).not.toMatch(/https?:|X-Amz|arn:/);
  });
});
