export const IMAGE_TYPES = ["image/jpeg", "image/png"] as const;
export type ImageType = (typeof IMAGE_TYPES)[number];
export const IMAGE_STATUSES = ["none", "pending", "ready", "failed"] as const;
export type ImageStatus = (typeof IMAGE_STATUSES)[number];

export interface Note {
  id: string;
  userId: string;
  title: string;
  body: string;
  imageKey?: string;
  imageStatus: ImageStatus;
  pendingImageKey?: string; // replacement upload waiting for confirm/fail; imageKey stays visible until then
  createdAt: string; // ISO 8601
  version?: number; // optimistic lock; missing on items saved before NL-18
}

// A conditional write succeeds only if the item exists, belongs to userId and
// still has expectedVersion. undefined means "the item must have no version attribute".
export interface WriteCondition {
  userId: string;
  expectedVersion: number | undefined;
}

// Thrown by NoteStore.put/remove when the WriteCondition does not hold.
export class VersionConflictError extends Error {}

// The app depends on these interfaces, not on AWS. That is what makes it
// testable (in-memory fakes) and lets you swap DynamoDB/S3 for something else.
export interface NoteStore {
  put(note: Note, condition?: WriteCondition): Promise<void>; // without a condition: unconditional (create only)
  get(id: string): Promise<Note | undefined>;
  list(userId: string): Promise<Note[]>;
  remove(id: string, condition?: WriteCondition): Promise<void>;
}

export interface User {
  id: string;
  email: string;
  passwordHash: string;
}

// Thrown by UserStore.put when a user with this email already exists.
export class EmailTakenError extends Error {}

export interface UserStore {
  getByEmail(email: string): Promise<User | undefined>;
  put(user: User): Promise<void>; // creates the user; throws EmailTakenError if the email exists
}

export interface ImageStorage {
  uploadUrl(key: string, contentType: ImageType): Promise<string>;
  downloadUrl(key: string): Promise<string>;
  remove(key: string): Promise<void>;
  // Deletes the thumbnail that the Lambda made for this image. Succeeds if there is none.
  removeThumbnail(imageKey: string): Promise<void>;
  // true only if the object is in S3; false if S3 answers 403 or 404; throws on any other error.
  exists(key: string): Promise<boolean>;
}

export interface Deps {
  notes: NoteStore;
  images: ImageStorage;
  users: UserStore;
  corsOrigin: string;
  jwtSecret: string;
  trustProxyHops?: number; // proxies whose X-Forwarded-For is trusted; default 0
  now?: () => number; // clock for the attempt limits; default Date.now
}
