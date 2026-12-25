import request from "supertest";
import argon2 from "argon2";
import { SignJWT } from "jose";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { INestApplication } from "@nestjs/common";
import { createApp } from "./app.js";
import { thumbnailKey } from "./thumbnails.js";
import { VersionConflictError, type ImageStorage, type Note, type NoteStore, type User, type UserStore, type WriteCondition } from "./types.js";

// In-memory fakes: tests need neither AWS nor LocalStack.
// Like DynamoDB, the notes fake hands out copies and checks the same condition as noteCondition().
class MemoryNotes implements NoteStore {
  items = new Map<string, Note>();
  private check(id: string, condition?: WriteCondition) {
    if (!condition) return;
    const stored = this.items.get(id);
    if (!stored || stored.userId !== condition.userId || stored.version !== condition.expectedVersion) {
      throw new VersionConflictError();
    }
  }
  async put(n: Note, condition?: WriteCondition) { this.check(n.id, condition); this.items.set(n.id, structuredClone(n)); }
  async get(id: string) { const n = this.items.get(id); return n && structuredClone(n); }
  async list(userId: string) {
    return [...this.items.values()]
      .filter((note) => note.userId === userId)
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
      .map((note) => structuredClone(note));
  }
  async remove(id: string, condition?: WriteCondition) { this.check(id, condition); this.items.delete(id); }
}
class FakeImages implements ImageStorage {
  removed: string[] = [];
  // Every key exists unless it is in `missing`; `existsError` makes the check throw like an S3 failure.
  missing = new Set<string>();
  existsError?: Error;
  checked: string[] = [];
  async uploadUrl(key: string) { return `https://s3.test/upload/${key}`; }
  async downloadUrl(key: string) { return `https://s3.test/download/${key}`; }
  // Deleting a key or thumbnail in `undeletable` fails like S3 does, with details that must not be logged.
  undeletable = new Set<string>();
  removedThumbnails: string[] = [];
  async remove(key: string) { this.failIfUndeletable(key); this.removed.push(key); }
  async removeThumbnail(imageKey: string) {
    const key = thumbnailKey(imageKey);
    this.failIfUndeletable(key);
    this.removedThumbnails.push(key);
  }
  private failIfUndeletable(key: string) {
    if (!this.undeletable.has(key)) return;
    throw Object.assign(new Error(`https://s3.test/${key}?X-Amz-Signature=abc arn:aws:s3:::internal-bucket`), {
      name: "SlowDown", $metadata: { httpStatusCode: 503 },
    });
  }
  async exists(key: string) {
    this.checked.push(key);
    if (this.existsError) throw this.existsError;
    return !this.missing.has(key);
  }
}
class MemoryUsers implements UserStore {
  items = new Map<string, User>();
  async getByEmail(email: string) { return this.items.get(email); }
  async put(user: User) { this.items.set(user.email, user); }
}

describe("notes API", () => {
  let notes: MemoryNotes;
  let images: FakeImages;
  let users: MemoryUsers;
  let app: INestApplication;
  let client: ReturnType<typeof request.agent>;

  beforeEach(async () => {
    notes = new MemoryNotes();
    images = new FakeImages();
    users = new MemoryUsers();
    await users.put({ id: "user-1", email: "one@example.com", passwordHash: await argon2.hash("password-one") });
    await users.put({ id: "user-2", email: "two@example.com", passwordHash: await argon2.hash("password-two") });
    app = await createApp({ notes, images, users, corsOrigin: "http://localhost:3000", jwtSecret: "test-secret" });
    client = request.agent(app.getHttpServer());
    await client.post("/api/auth/login").send({ email: "one@example.com", password: "password-one" });
  });

  afterEach(() => { vi.restoreAllMocks(); });

  it("rejects missing and invalid authentication", async () => {
    expect((await request(app.getHttpServer()).get("/api/notes")).status).toBe(401);
    expect((await request(app.getHttpServer()).get("/api/notes").set("Authorization", "Bearer tampered")).status).toBe(401);
    const expired = await new SignJWT({ email: "one@example.com" })
      .setProtectedHeader({ alg: "HS256", typ: "JWT" })
      .setSubject("user-1")
      .setExpirationTime("0s")
      .sign(new TextEncoder().encode("test-secret"));
    expect((await request(app.getHttpServer()).get("/api/notes").set("Authorization", `Bearer ${expired}`)).status).toBe(401);
  });

  it("creates a note without an image and returns no upload URL", async () => {
    const res = await client.post("/api/notes").send({ title: "Hello", body: "World" });
    expect(res.status).toBe(201);
    expect(res.body.uploadUrl).toBeUndefined();
    expect(notes.items.size).toBe(1);
    expect([...notes.items.values()][0].userId).toBe("user-1");
  });

  it("returns a presigned upload URL when an image type is given", async () => {
    const res = await client
      .post("/api/notes")
      .send({ title: "With image", imageContentType: "image/png" });
    expect(res.status).toBe(201);
    expect(res.body.uploadUrl).toMatch(/images\/.+\.png$/);
    expect(res.body.note.imageStatus).toBe("pending");
    expect(res.body.note.imageUrl).toBeUndefined();
  });

  it("only exposes an image URL after the upload is confirmed", async () => {
    const created = await client
      .post("/api/notes")
      .send({ title: "With image", imageContentType: "image/png" });
    const id = created.body.note.id;

    const pending = await client.get("/api/notes");
    expect(pending.body[0].imageStatus).toBe("pending");
    expect(pending.body[0].imageUrl).toBeUndefined();

    const confirmed = await client.post(`/api/notes/${id}/image/confirm`);
    expect(confirmed.status).toBe(200);
    expect(confirmed.body.note.imageStatus).toBe("ready");
    expect(confirmed.body.note.imageUrl).toBe(`https://s3.test/download/images/${id}.png`);
  });

  it("marks an unuploadable image as failed without exposing a URL", async () => {
    const created = await client
      .post("/api/notes")
      .send({ title: "Failed image", imageContentType: "image/png" });

    const failed = await client.post(`/api/notes/${created.body.note.id}/image/fail`);
    expect(failed.status).toBe(200);
    expect(failed.body.note.imageStatus).toBe("failed");
    expect(failed.body.note.imageUrl).toBeUndefined();
  });

  it("updates a note and returns a new upload URL if an image is added", async () => {
    await notes.put({ id: "1", userId: "user-1", title: "old", body: "", imageStatus: "none", createdAt: "2026-01-01T00:00:00.000Z" });
    const res = await client
      .patch("/api/notes/1")
      .send({ imageContentType: "image/png" });
    expect(res.status).toBe(200);
    expect(res.body.uploadUrl).toMatch(/images\/1\.png$/);
  });

  it("rejects an empty title and an unsupported image type", async () => {
    expect((await client.post("/api/notes").send({ title: "  " })).status).toBe(400);
    const bad = await client.post("/api/notes").send({ title: "x", imageContentType: "image/gif" });
    expect(bad.status).toBe(400);
  });

  it("lists newest first", async () => {
    await notes.put({ id: "1", userId: "user-1", title: "old", body: "", imageStatus: "none", createdAt: "2026-01-01T00:00:00.000Z" });
    await notes.put({ id: "2", userId: "user-1", title: "new", body: "", imageStatus: "none", createdAt: "2026-02-01T00:00:00.000Z" });
    await notes.put({ id: "3", userId: "other-user", title: "private", body: "", imageStatus: "none", createdAt: "2026-03-01T00:00:00.000Z" });
    const res = await client.get("/api/notes");
    expect(res.body.map((n: { title: string }) => n.title)).toEqual(["new", "old"]);
  });

  it("deletes a note and its image, and 404s for unknown ids", async () => {
    await notes.put({ id: "1", userId: "user-1", title: "t", body: "", imageKey: "images/1.jpg", imageStatus: "ready", createdAt: "2026-01-01T00:00:00.000Z" });
    expect((await client.delete("/api/notes/1")).status).toBe(204);
    expect(images.removed).toEqual(["images/1.jpg"]);
    expect((await client.delete("/api/notes/1")).status).toBe(404);
  });

  it("does not allow another user to read or delete a note", async () => {
    await notes.put({ id: "private", userId: "user-1", title: "private", body: "", imageStatus: "none", createdAt: "2026-01-01T00:00:00.000Z" });
    await client.post("/api/auth/login").send({ email: "two@example.com", password: "password-two" });
    expect((await client.patch("/api/notes/private").send({ title: "stolen" })).status).toBe(404);
    expect((await client.delete("/api/notes/private")).status).toBe(404);
  });

  const readyNote = (extra: Partial<Note> = {}): Note => ({
    id: "1", userId: "user-1", title: "t", body: "", imageKey: "images/1.png", imageStatus: "ready", createdAt: "2026-01-01T00:00:00.000Z", ...extra,
  });

  it("keeps the old image until a same-type replacement is confirmed, then deletes only the old key", async () => {
    await notes.put(readyNote());
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    expect(replaced.status).toBe(200);
    expect(replaced.body.uploadUrl).not.toBe("https://s3.test/upload/images/1.png");
    expect(replaced.body.uploadUrl).toMatch(/images\/1-[0-9a-f-]+\.png$/);
    expect(replaced.body.note).not.toHaveProperty("pendingImageKey");
    const newKey = replaced.body.uploadUrl.replace("https://s3.test/upload/", "");

    const listed = await client.get("/api/notes");
    expect(listed.body[0].imageStatus).toBe("ready");
    expect(listed.body[0].imageUrl).toBe("https://s3.test/download/images/1.png");
    expect(images.removed).toEqual([]);

    const confirmed = await client.post("/api/notes/1/image/confirm");
    expect(confirmed.status).toBe(200);
    expect(confirmed.body.note.imageStatus).toBe("ready");
    expect(confirmed.body.note.imageUrl).toBe(`https://s3.test/download/${newKey}`);
    expect(confirmed.body.note).not.toHaveProperty("pendingImageKey");
    expect(images.removed).toEqual(["images/1.png"]);
    expect(notes.items.get("1")?.imageKey).toBe(newKey);
    expect(notes.items.get("1")?.pendingImageKey).toBeUndefined();
  });

  it("keeps the old image visible when a replacement upload fails and deletes only the pending key", async () => {
    await notes.put(readyNote());
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/jpeg" });
    const pendingKey = replaced.body.uploadUrl.replace("https://s3.test/upload/", "");
    expect(pendingKey).toMatch(/^images\/1-[0-9a-f-]+\.jpg$/);

    const failed = await client.post("/api/notes/1/image/fail");
    expect(failed.status).toBe(200);
    expect(failed.body.note.imageStatus).toBe("ready");
    expect(failed.body.note.imageUrl).toBe("https://s3.test/download/images/1.png");
    expect(images.removed).toEqual([pendingKey]);
    expect(notes.items.get("1")?.imageKey).toBe("images/1.png");
    expect(notes.items.get("1")?.pendingImageKey).toBeUndefined();
  });

  it("deletes an unconfirmed pending upload when the image is replaced again", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-abandoned.png" }));
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    expect(replaced.status).toBe(200);
    expect(images.removed).toEqual(["images/1-abandoned.png"]);
    expect(notes.items.get("1")?.imageKey).toBe("images/1.png");
    expect(notes.items.get("1")?.pendingImageKey).not.toBe("images/1-abandoned.png");
    expect(replaced.body.note.imageUrl).toBe("https://s3.test/download/images/1.png");
  });

  it("deletes the image and a pending replacement when a note is deleted", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-pending.png" }));
    expect((await client.delete("/api/notes/1")).status).toBe(204);
    expect(images.removed).toEqual(["images/1.png", "images/1-pending.png"]);
    expect(notes.items.has("1")).toBe(false);
  });

  it("replaces the image of a stored note that has no imageStatus or pendingImageKey", async () => {
    const legacy = { id: "1", userId: "user-1", title: "t", body: "", imageKey: "images/1.jpg", createdAt: "2026-01-01T00:00:00.000Z" } as unknown as Note;
    await notes.put(legacy);
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/jpeg" });
    expect(replaced.status).toBe(200);
    expect(replaced.body.note.imageStatus).toBe("ready");
    expect(replaced.body.note.imageUrl).toBe("https://s3.test/download/images/1.jpg");
    expect(images.removed).toEqual([]);
    const newKey = replaced.body.uploadUrl.replace("https://s3.test/upload/", "");
    expect(newKey).toMatch(/^images\/1-[0-9a-f-]+\.jpg$/);

    const confirmed = await client.post("/api/notes/1/image/confirm");
    expect(confirmed.status).toBe(200);
    expect(confirmed.body.note.imageUrl).toBe(`https://s3.test/download/${newKey}`);
    expect(images.removed).toEqual(["images/1.jpg"]);
  });

  it("does not allow another user to replace, confirm or fail an image", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-pending.png" }));
    const before = structuredClone(notes.items.get("1"));
    await client.post("/api/auth/login").send({ email: "two@example.com", password: "password-two" });
    expect((await client.patch("/api/notes/1").send({ imageContentType: "image/png" })).status).toBe(404);
    expect((await client.post("/api/notes/1/image/confirm")).status).toBe(404);
    expect((await client.post("/api/notes/1/image/fail")).status).toBe(404);
    expect(images.removed).toEqual([]);
    expect(notes.items.get("1")).toEqual(before);
  });

  it("deletes nothing from S3 when saving the note fails", async () => {
    // Start every call from the same stored notes.
    const reset = () => {
      notes.items.set("1", readyNote({ pendingImageKey: "images/1-pending.png" }));
      notes.items.set("2", { id: "2", userId: "user-1", title: "t", body: "", imageKey: "images/2.png", imageStatus: "failed", createdAt: "2026-01-01T00:00:00.000Z" });
    };
    notes.put = async () => { throw new Error("save failed"); };
    reset();
    expect((await client.patch("/api/notes/1").send({ imageContentType: "image/png" })).status).toBe(500);
    reset();
    expect((await client.post("/api/notes/1/image/confirm")).status).toBe(500);
    reset();
    expect((await client.post("/api/notes/1/image/fail")).status).toBe(500);
    reset();
    expect((await client.patch("/api/notes/2").send({ imageContentType: "image/jpeg" })).status).toBe(500);
    expect(images.removed).toEqual([]);
  });

  // Snapshots note `id` now. Calling the returned function makes the next get of `id` return that
  // snapshot, which simulates a request that read the note before another request wrote it.
  const staleRead = (id: string) => {
    const snapshot = structuredClone(notes.items.get(id));
    return () => {
      const realGet = notes.get;
      notes.get = async (key: string) => {
        if (key !== id) return realGet.call(notes, key);
        notes.get = realGet;
        return structuredClone(snapshot);
      };
    };
  };

  it("returns 409 and deletes nothing when a replacement starts after a stale read while the previous one is confirmed", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-first.png", version: 1 }));
    const replaceRead = staleRead("1");

    const confirmed = await client.post("/api/notes/1/image/confirm");
    expect(confirmed.status).toBe(200);
    expect(images.removed).toEqual(["images/1.png"]);
    const saved = structuredClone(notes.items.get("1"));
    expect(saved).toEqual(readyNote({ imageKey: "images/1-first.png", version: 2 }));

    replaceRead();
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    expect(replaced.status).toBe(409);
    expect(replaced.body.uploadUrl).toBeUndefined();
    expect(images.removed).toEqual(["images/1.png"]);
    expect(notes.items.get("1")).toEqual(saved);
  });

  it("returns 409 and deletes nothing when a confirm runs on a stale read after the image was replaced again", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-first.png", version: 1 }));
    const confirmRead = staleRead("1");

    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    expect(replaced.status).toBe(200);
    expect(images.removed).toEqual(["images/1-first.png"]);
    const saved = structuredClone(notes.items.get("1"));
    expect(saved).toEqual(readyNote({ pendingImageKey: replaced.body.uploadKey, version: 2 }));

    confirmRead();
    const confirmed = await client.post("/api/notes/1/image/confirm");
    expect(confirmed.status).toBe(409);
    expect(images.removed).toEqual(["images/1-first.png"]);
    expect(notes.items.get("1")).toEqual(saved);
  });

  it("keeps the first of two simultaneous text updates and answers the second with 409", async () => {
    await notes.put(readyNote({ version: 1 }));
    const secondRead = staleRead("1");

    expect((await client.patch("/api/notes/1").send({ title: "first" })).status).toBe(200);
    secondRead();
    const second = await client.patch("/api/notes/1").send({ title: "second" });
    expect(second.status).toBe(409);
    expect(second.body.message).toBe("This note was changed by another request. Reload it and try again.");
    expect(notes.items.get("1")).toEqual(readyNote({ title: "first", version: 2 }));
    expect(images.removed).toEqual([]);
  });

  it("does not bring back a note deleted during an update or a confirm", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-pending.png", version: 1 }));
    const updateRead = staleRead("1");
    const confirmRead = staleRead("1");

    expect((await client.delete("/api/notes/1")).status).toBe(204);
    expect(images.removed).toEqual(["images/1.png", "images/1-pending.png"]);

    updateRead();
    expect((await client.patch("/api/notes/1").send({ title: "back", imageContentType: "image/png" })).status).toBe(409);
    expect(notes.items.has("1")).toBe(false);

    confirmRead();
    expect((await client.post("/api/notes/1/image/confirm")).status).toBe(409);
    expect(notes.items.has("1")).toBe(false);
    expect(images.removed).toEqual(["images/1.png", "images/1-pending.png"]);
  });

  it("returns 409 for a delete based on a stale read and keeps the note and its files", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-pending.png", version: 1 }));
    const deleteRead = staleRead("1");

    expect((await client.post("/api/notes/1/image/confirm")).status).toBe(200);
    expect(images.removed).toEqual(["images/1.png"]);
    const saved = structuredClone(notes.items.get("1"));

    deleteRead();
    expect((await client.delete("/api/notes/1")).status).toBe(409);
    expect(notes.items.get("1")).toEqual(saved);
    expect(saved).toEqual(readyNote({ imageKey: "images/1-pending.png", version: 2 }));
    expect(images.removed).toEqual(["images/1.png"]);
  });

  it("updates a note without a version, saves version 1, and rejects a second stale write to it", async () => {
    const legacy: Note = { id: "1", userId: "user-1", title: "t", body: "", imageStatus: "none", createdAt: "2026-01-01T00:00:00.000Z" };
    await notes.put(legacy);
    const secondRead = staleRead("1");

    expect((await client.patch("/api/notes/1").send({ title: "first" })).status).toBe(200);
    expect(notes.items.get("1")).toEqual({ ...legacy, title: "first", version: 1 });

    secondRead();
    expect((await client.patch("/api/notes/1").send({ title: "second" })).status).toBe(409);
    expect(notes.items.get("1")).toEqual({ ...legacy, title: "first", version: 1 });
    expect(images.removed).toEqual([]);
  });

  it("never returns the version in create, update, confirm or list responses", async () => {
    const created = await client.post("/api/notes").send({ title: "With image", imageContentType: "image/png" });
    expect(created.status).toBe(201);
    const id = created.body.note.id;
    expect(created.body.uploadKey).toBe(`images/${id}.png`);
    const updated = await client.patch(`/api/notes/${id}`).send({ title: "renamed" });
    expect(updated.status).toBe(200);
    expect(updated.body.uploadKey).toBeUndefined();
    const confirmed = await client.post(`/api/notes/${id}/image/confirm`).send({ uploadKey: created.body.uploadKey });
    expect(confirmed.status).toBe(200);
    const listed = await client.get("/api/notes");
    expect(listed.status).toBe(200);

    expect(notes.items.get(id)?.version).toBe(3);
    for (const body of [created.body, updated.body, confirmed.body]) {
      expect(body).not.toHaveProperty("version");
      expect(body.note).not.toHaveProperty("version");
    }
    expect(listed.body).toHaveLength(1);
    expect(listed.body[0]).not.toHaveProperty("version");
  });

  it("answers 404, not 409, for another user's note", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-pending.png", version: 1 }));
    const staleUpdate = staleRead("1");
    const stored = notes.items.get("1")!;
    stored.version = 2;
    const before = structuredClone(stored);
    await client.post("/api/auth/login").send({ email: "two@example.com", password: "password-two" });

    staleUpdate();
    expect((await client.patch("/api/notes/1").send({ title: "stolen" })).status).toBe(404);
    expect((await client.post("/api/notes/1/image/confirm").send({ uploadKey: "images/1-other.png" })).status).toBe(404);
    expect((await client.post("/api/notes/1/image/fail").send({ uploadKey: "images/1-other.png" })).status).toBe(404);
    expect((await client.delete("/api/notes/1")).status).toBe(404);
    expect(images.removed).toEqual([]);
    expect(notes.items.get("1")).toEqual(before);
  });

  it("returns 409 and deletes nothing when fail or confirm names an upload that is no longer pending", async () => {
    // Tab A creates a note with an image; tab B replaces the still pending upload with the same type.
    const created = await client.post("/api/notes").send({ title: "t", imageContentType: "image/png" });
    const id = created.body.note.id;
    const keyA = created.body.uploadKey;
    expect(keyA).toBe(`images/${id}.png`);
    const replaced = await client.patch(`/api/notes/${id}`).send({ imageContentType: "image/png" });
    expect(replaced.status).toBe(200);
    const keyB = replaced.body.uploadKey;
    expect(keyB).toMatch(new RegExp(`^images/${id}-[0-9a-f-]+\\.png$`));
    expect(replaced.body.uploadUrl).toBe(`https://s3.test/upload/${keyB}`);
    expect(images.removed).toEqual([keyA]);
    const saved = structuredClone(notes.items.get(id));
    expect(saved).toMatchObject({ imageKey: keyB, imageStatus: "pending", version: 2 });

    const failA = await client.post(`/api/notes/${id}/image/fail`).send({ uploadKey: keyA });
    expect(failA.status).toBe(409);
    expect(failA.body.message).toBe("This upload is no longer pending.");
    expect((await client.post(`/api/notes/${id}/image/confirm`).send({ uploadKey: keyA })).status).toBe(409);
    expect((await client.post(`/api/notes/${id}/image/confirm`).send({ uploadKey: "x".repeat(201) })).status).toBe(400);
    expect(notes.items.get(id)).toEqual(saved);
    expect(images.removed).toEqual([keyA]);

    // A replacement of a visible image: a key other than the pending one is rejected too.
    await notes.put(readyNote({ pendingImageKey: "images/1-pending.png", version: 1 }));
    const before = structuredClone(notes.items.get("1"));
    expect((await client.post("/api/notes/1/image/fail").send({ uploadKey: "images/1.png" })).status).toBe(409);
    expect((await client.post("/api/notes/1/image/confirm").send({ uploadKey: "images/1-old.png" })).status).toBe(409);
    expect(notes.items.get("1")).toEqual(before);
    expect(images.removed).toEqual([keyA]);

    // Tab B's own key still works.
    const confirmedB = await client.post(`/api/notes/${id}/image/confirm`).send({ uploadKey: keyB });
    expect(confirmedB.status).toBe(200);
    expect(confirmedB.body.note.imageUrl).toBe(`https://s3.test/download/${keyB}`);
  });

  const textNote = (extra: Partial<Note> = {}): Note => ({
    id: "1", userId: "user-1", title: "t", body: "secret text", imageStatus: "none", createdAt: "2026-01-01T00:00:00.000Z", version: 1, ...extra,
  });

  it("keeps the text when an update changes only the title", async () => {
    await notes.put(textNote());
    const res = await client.patch("/api/notes/1").send({ title: "renamed" });
    expect(res.status).toBe(200);
    expect(res.body.note.title).toBe("renamed");
    expect(res.body.note.body).toBe("secret text");
    expect(notes.items.get("1")).toEqual(textNote({ title: "renamed", version: 2 }));
  });

  it("keeps the text when an update only adds an image", async () => {
    await notes.put(textNote());
    const res = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    expect(res.status).toBe(200);
    expect(res.body.uploadUrl).toBe("https://s3.test/upload/images/1.png");
    expect(res.body.note.body).toBe("secret text");
    expect(notes.items.get("1")).toEqual(textNote({ imageKey: "images/1.png", imageStatus: "pending", version: 2 }));
  });

  it("clears the text when an update sends an empty body", async () => {
    await notes.put(textNote());
    const res = await client.patch("/api/notes/1").send({ body: "" });
    expect(res.status).toBe(200);
    expect(res.body.note.body).toBe("");
    expect(notes.items.get("1")).toEqual(textNote({ body: "", version: 2 }));
  });

  it("saves an empty text when a note is created without a body", async () => {
    const res = await client.post("/api/notes").send({ title: "No body" });
    expect(res.status).toBe(201);
    expect(res.body.note.body).toBe("");
    const saved = notes.items.get(res.body.note.id);
    expect(saved?.body).toBe("");
    expect(saved?.title).toBe("No body");
  });

  it("rejects a too long title or text in an update and leaves the saved note unchanged", async () => {
    await notes.put(textNote());
    const before = structuredClone(notes.items.get("1"));
    expect((await client.patch("/api/notes/1").send({ title: "x".repeat(101) })).status).toBe(400);
    expect((await client.patch("/api/notes/1").send({ body: "x".repeat(2001) })).status).toBe(400);
    expect((await client.patch("/api/notes/1").send({ title: "   " })).status).toBe(400);
    expect(notes.items.get("1")).toEqual(before);

    const maxed = await client.patch("/api/notes/1").send({ title: "x".repeat(100), body: "y".repeat(2000) });
    expect(maxed.status).toBe(200);
    expect(notes.items.get("1")).toEqual(textNote({ title: "x".repeat(100), body: "y".repeat(2000), version: 2 }));
  });

  it("rejects a too long text when creating a note and accepts the maximum length", async () => {
    expect((await client.post("/api/notes").send({ title: "t", body: "x".repeat(2001) })).status).toBe(400);
    expect((await client.post("/api/notes").send({ title: "x".repeat(101) })).status).toBe(400);
    expect(notes.items.size).toBe(0);

    const res = await client.post("/api/notes").send({ title: "x".repeat(100), body: "y".repeat(2000) });
    expect(res.status).toBe(201);
    const saved = notes.items.get(res.body.note.id);
    expect(saved?.title).toBe("x".repeat(100));
    expect(saved?.body).toBe("y".repeat(2000));
  });

  const NOT_UPLOADED = "The image file has not been uploaded yet.";
  const CHECK_FAILED = "Could not check the uploaded image. Try again later.";

  it("returns 409 and keeps the note pending when a first image is confirmed before its file is uploaded", async () => {
    const created = await client.post("/api/notes").send({ title: "t", imageContentType: "image/png" });
    const id = created.body.note.id;
    const key = created.body.uploadKey;
    images.missing.add(key);
    const before = structuredClone(notes.items.get(id));

    for (const body of [{}, { uploadKey: key }]) {
      const res = await client.post(`/api/notes/${id}/image/confirm`).send(body);
      expect(res.status).toBe(409);
      expect(res.body.message).toBe(NOT_UPLOADED);
    }
    expect(notes.items.get(id)).toEqual(before);
    expect(images.removed).toEqual([]);
    expect(images.checked).toEqual([key, key]);
    const listed = await client.get("/api/notes");
    expect(listed.body[0].imageStatus).toBe("pending");
    expect(listed.body[0].imageUrl).toBeUndefined();
  });

  it("returns 409, deletes nothing and keeps the old image visible when a replacement is confirmed before its file is uploaded", async () => {
    await notes.put(readyNote({ version: 1 }));
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    const pendingKey = replaced.body.uploadKey;
    images.missing.add(pendingKey);
    const before = structuredClone(notes.items.get("1"));

    for (const body of [{}, { uploadKey: pendingKey }]) {
      const res = await client.post("/api/notes/1/image/confirm").send(body);
      expect(res.status).toBe(409);
      expect(res.body.message).toBe(NOT_UPLOADED);
    }
    expect(notes.items.get("1")).toEqual(before);
    expect(images.removed).toEqual([]);
    const listed = await client.get("/api/notes");
    expect(listed.body[0].imageStatus).toBe("ready");
    expect(listed.body[0].imageUrl).toBe("https://s3.test/download/images/1.png");
  });

  it("does not switch to another tab's replacement that is not uploaded yet", async () => {
    await notes.put(readyNote({ version: 1 }));
    const tabA = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    const keyA = tabA.body.uploadKey;
    const tabB = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    const keyB = tabB.body.uploadKey;
    expect(keyB).not.toBe(keyA);
    expect(images.removed).toEqual([keyA]);
    images.missing.add(keyB);
    const before = structuredClone(notes.items.get("1"));

    // Tab A confirms without naming its key: the API must not switch to tab B's missing file.
    const confirmA = await client.post("/api/notes/1/image/confirm");
    expect(confirmA.status).toBe(409);
    expect(confirmA.body.message).toBe(NOT_UPLOADED);
    // Tab A names its own key: stale, refused without asking S3.
    const checkedBefore = images.checked.length;
    expect((await client.post("/api/notes/1/image/confirm").send({ uploadKey: keyA })).status).toBe(409);
    expect(images.checked).toHaveLength(checkedBefore);

    expect(images.checked).toEqual([keyB]);
    expect(notes.items.get("1")).toEqual(before);
    expect(images.removed).toEqual([keyA]);
    const listed = await client.get("/api/notes");
    expect(listed.body[0].imageStatus).toBe("ready");
    expect(listed.body[0].imageUrl).toBe("https://s3.test/download/images/1.png");
  });

  it("confirms the same upload once its file is there", async () => {
    // First image.
    const created = await client.post("/api/notes").send({ title: "t", imageContentType: "image/png" });
    const id = created.body.note.id;
    const firstKey = created.body.uploadKey;
    images.missing.add(firstKey);
    expect((await client.post(`/api/notes/${id}/image/confirm`).send({ uploadKey: firstKey })).status).toBe(409);
    images.missing.delete(firstKey);
    const confirmedFirst = await client.post(`/api/notes/${id}/image/confirm`).send({ uploadKey: firstKey });
    expect(confirmedFirst.status).toBe(200);
    expect(confirmedFirst.body.note.imageStatus).toBe("ready");
    expect(confirmedFirst.body.note.imageUrl).toBe(`https://s3.test/download/${firstKey}`);
    expect(images.removed).toEqual([]);

    // Replacement.
    await notes.put(readyNote({ version: 1 }));
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    const pendingKey = replaced.body.uploadKey;
    images.missing.add(pendingKey);
    expect((await client.post("/api/notes/1/image/confirm").send({ uploadKey: pendingKey })).status).toBe(409);
    expect(images.removed).toEqual([]);
    images.missing.delete(pendingKey);
    const confirmedReplacement = await client.post("/api/notes/1/image/confirm").send({ uploadKey: pendingKey });
    expect(confirmedReplacement.status).toBe(200);
    expect(confirmedReplacement.body.note.imageUrl).toBe(`https://s3.test/download/${pendingKey}`);
    expect(images.removed).toEqual(["images/1.png"]);
    expect(notes.items.get("1")?.imageKey).toBe(pendingKey);
  });

  it("returns 503 with a fixed message and changes nothing when S3 cannot say whether the file exists", async () => {
    await notes.put(readyNote({ version: 1 }));
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    const created = await client.post("/api/notes").send({ title: "t", imageContentType: "image/png" });
    const id = created.body.note.id;
    const beforeReplacement = structuredClone(notes.items.get("1"));
    const beforeFirst = structuredClone(notes.items.get(id));
    images.existsError = new Error("InternalError: arn:aws:s3:::internal-bucket/images/1.png");

    for (const [url, uploadKey] of [["/api/notes/1/image/confirm", replaced.body.uploadKey], [`/api/notes/${id}/image/confirm`, created.body.uploadKey]]) {
      const res = await client.post(url).send({ uploadKey });
      expect(res.status).toBe(503);
      expect(res.body.message).toBe(CHECK_FAILED);
      expect(JSON.stringify(res.body)).not.toContain("internal-bucket");
      expect(JSON.stringify(res.body)).not.toContain("arn:aws");
    }
    expect(notes.items.get("1")).toEqual(beforeReplacement);
    expect(notes.items.get(id)).toEqual(beforeFirst);
    expect(notes.items.get(id)?.imageStatus).toBe("pending");
    expect(images.removed).toEqual([]);
  });

  it("never confirms the file of an earlier failed first upload when the upload is retried", async () => {
    const created = await client.post("/api/notes").send({ title: "t", imageContentType: "image/png" });
    const id = created.body.note.id;
    const firstKey = created.body.uploadKey;
    expect(firstKey).toBe(`images/${id}.png`);
    expect((await client.post(`/api/notes/${id}/image/fail`).send({ uploadKey: firstKey })).status).toBe(200);

    const retried = await client.patch(`/api/notes/${id}`).send({ imageContentType: "image/png" });
    expect(retried.status).toBe(200);
    const retryKey = retried.body.uploadKey;
    expect(retryKey).not.toBe(firstKey);
    expect(retryKey).toMatch(new RegExp(`^images/${id}-[0-9a-f-]+\\.png$`));

    // The earlier file exists, the retry's file does not.
    images.missing.add(retryKey);
    expect((await client.post(`/api/notes/${id}/image/confirm`).send({ uploadKey: firstKey })).status).toBe(409);
    const withoutKey = await client.post(`/api/notes/${id}/image/confirm`);
    expect(withoutKey.status).toBe(409);
    expect(withoutKey.body.message).toBe(NOT_UPLOADED);
    expect(notes.items.get(id)).toMatchObject({ imageKey: retryKey, imageStatus: "pending" });
    expect(images.checked).not.toContain(firstKey);

    images.missing.delete(retryKey);
    const confirmed = await client.post(`/api/notes/${id}/image/confirm`);
    expect(confirmed.status).toBe(200);
    expect(confirmed.body.note.imageUrl).toBe(`https://s3.test/download/${retryKey}`);
    expect(images.checked).not.toContain(firstKey);
  });

  it("answers 404 without asking S3 when another user confirms an image", async () => {
    await notes.put(readyNote({ pendingImageKey: "images/1-pending.png", version: 1 }));
    await notes.put({ id: "2", userId: "user-1", title: "t", body: "", imageKey: "images/2.png", imageStatus: "pending", createdAt: "2026-01-01T00:00:00.000Z", version: 1 });
    const before1 = structuredClone(notes.items.get("1"));
    const before2 = structuredClone(notes.items.get("2"));
    await client.post("/api/auth/login").send({ email: "two@example.com", password: "password-two" });

    expect((await client.post("/api/notes/1/image/confirm")).status).toBe(404);
    expect((await client.post("/api/notes/1/image/confirm").send({ uploadKey: "images/1-pending.png" })).status).toBe(404);
    expect((await client.post("/api/notes/2/image/confirm")).status).toBe(404);
    expect(images.checked).toEqual([]);
    expect(images.removed).toEqual([]);
    expect(notes.items.get("1")).toEqual(before1);
    expect(notes.items.get("2")).toEqual(before2);
  });

  it("never asks S3 when an upload is marked as failed", async () => {
    images.existsError = new Error("S3 down");
    const created = await client.post("/api/notes").send({ title: "t", imageContentType: "image/png" });
    const failedFirst = await client.post(`/api/notes/${created.body.note.id}/image/fail`);
    expect(failedFirst.status).toBe(200);
    expect(failedFirst.body.note.imageStatus).toBe("failed");

    await notes.put(readyNote({ version: 1 }));
    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    const failedReplacement = await client.post("/api/notes/1/image/fail").send({ uploadKey: replaced.body.uploadKey });
    expect(failedReplacement.status).toBe(200);
    expect(failedReplacement.body.note.imageUrl).toBe("https://s3.test/download/images/1.png");
    expect(images.removed).toEqual([replaced.body.uploadKey]);
    expect(images.checked).toEqual([]);
  });

  it("deletes the thumbnails of a replaced, a failed and a deleted image", async () => {
    await notes.put(readyNote({ version: 1 }));
    const failed = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    await client.post("/api/notes/1/image/fail").send({ uploadKey: failed.body.uploadKey });
    expect(images.removedThumbnails).toEqual([thumbnailKey(failed.body.uploadKey)]);

    const replaced = await client.patch("/api/notes/1").send({ imageContentType: "image/png" });
    await client.post("/api/notes/1/image/confirm").send({ uploadKey: replaced.body.uploadKey });
    expect(images.removedThumbnails.slice(1)).toEqual(["thumbnails/1.jpg"]);

    expect((await client.delete("/api/notes/1")).status).toBe(204);
    expect(images.removedThumbnails.slice(2)).toEqual([thumbnailKey(replaced.body.uploadKey)]);
  });

  it("logs a failed deletion without links or note text and still deletes the rest", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    await notes.put(readyNote({ title: "private title", body: "secret text", pendingImageKey: "images/1-pending.png", version: 1 }));
    images.undeletable.add("images/1.png").add("thumbnails/1-pending.jpg");

    expect((await client.delete("/api/notes/1")).status).toBe(204);
    expect(images.removed).toEqual(["images/1-pending.png"]);
    expect(images.removedThumbnails).toEqual(["thumbnails/1.jpg"]);
    // The exact lines: nothing else, so no link, token, bucket or note text.
    expect(warn.mock.calls).toEqual([
      ["Could not delete images/1.png: SlowDown, status 503"],
      ["Could not delete thumbnails/1-pending.jpg: SlowDown, status 503"],
    ]);
  });
});
