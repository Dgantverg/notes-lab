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
}

// The app depends on these interfaces, not on AWS. That is what makes it
// testable (in-memory fakes) and lets you swap DynamoDB/S3 for something else.
export interface NoteStore {
  put(note: Note): Promise<void>;
  get(id: string): Promise<Note | undefined>;
  list(userId: string): Promise<Note[]>;
  remove(id: string): Promise<void>;
}

export interface User {
  id: string;
  email: string;
  passwordHash: string;
}

export interface UserStore {
  getByEmail(email: string): Promise<User | undefined>;
  put(user: User): Promise<void>;
}

export interface ImageStorage {
  uploadUrl(key: string, contentType: ImageType): Promise<string>;
  downloadUrl(key: string): Promise<string>;
  remove(key: string): Promise<void>;
}

export interface Deps {
  notes: NoteStore;
  images: ImageStorage;
  users: UserStore;
  corsOrigin: string;
  jwtSecret: string;
}
