import { describeError } from "./s3-errors.js";
import { thumbnailKey } from "./thumbnails.js";
import type { Note } from "./types.js";

export interface StoredFile {
  key: string;
  lastModified?: Date;
}
export type NoteFiles = Pick<Note, "imageKey" | "pendingImageKey">;

// Both lists must be complete: an implementation throws if it cannot read everything.
export interface CleanupStorage {
  listFiles(): Promise<StoredFile[]>;
  listNotes(): Promise<NoteFiles[]>;
  removeFile(key: string): Promise<void>;
}

// Upload links are valid for 5 minutes, so a file this old is not a running upload.
const MIN_AGE_MS = 24 * 60 * 60 * 1000;
const NONE_IN_USE = "No note uses any of the files: check TABLE_NAME and BUCKET_NAME.";

// The files that notes name as image or pending image, and their thumbnails.
function filesInUse(notes: NoteFiles[]): Set<string> {
  const used = new Set<string>();
  for (const { imageKey, pendingImageKey } of notes) {
    for (const key of [imageKey, pendingImageKey]) {
      if (key) used.add(key).add(thumbnailKey(key));
    }
  }
  return used;
}

// Files in images/ and thumbnails/ that no note names. When in doubt, a file is kept.
export function findLeftovers(files: StoredFile[], notes: NoteFiles[], now: Date): string[] {
  const used = filesInUse(notes);
  return files
    .filter(({ key }) => /^(images|thumbnails)\/./.test(key) && !used.has(key))
    .filter(({ lastModified }) => lastModified !== undefined && now.getTime() - lastModified.getTime() >= MIN_AGE_MS)
    .map(({ key }) => key);
}

// Lists by default. Only an exact --delete deletes.
export function parseCleanupArgs(args: string[]): { deleteFiles: boolean } {
  if (args.length === 0) return { deleteFiles: false };
  if (args.length === 1 && args[0] === "--delete") return { deleteFiles: true };
  throw new Error("Unknown option. Use no option to list leftover files, or --delete to delete them.");
}

// Returns false if anything went wrong.
export async function runCleanup(
  storage: CleanupStorage,
  { deleteFiles, now = new Date(), log = console.log }: { deleteFiles: boolean; now?: Date; log?: (line: string) => void },
): Promise<boolean> {
  let files: StoredFile[];
  let notes: NoteFiles[];
  try {
    // Files first: a note names its file before the upload, and never starts using an old one again.
    files = await storage.listFiles();
    notes = await storage.listNotes();
  } catch (error) {
    log(`Stopped, nothing was deleted. Could not read all files and notes: ${describeError(error)}`);
    return false;
  }

  const leftovers = findLeftovers(files, notes, now);
  log(`${files.length} files, ${notes.length} notes, ${leftovers.length} leftover files older than one day.`);
  // With a wrong table or bucket, every file looks unused.
  const used = filesInUse(notes);
  const noneInUse = leftovers.length > 0 && !files.some(({ key }) => used.has(key));
  if (noneInUse && deleteFiles) {
    log(`Stopped, nothing was deleted. ${NONE_IN_USE}`);
    return false;
  }

  let failed = 0;
  for (const key of leftovers) {
    if (!deleteFiles) {
      log(`Would delete ${key}`);
      continue;
    }
    try {
      await storage.removeFile(key);
      log(`Deleted ${key}`);
    } catch (error) {
      failed++;
      log(`Could not delete ${key}: ${describeError(error)}`);
    }
  }
  if (noneInUse) log(`Nothing was deleted, and --delete would refuse to. ${NONE_IN_USE}`);
  else if (!deleteFiles && leftovers.length > 0) log("Nothing was deleted. Run again with --delete to delete these files.");
  return failed === 0;
}
