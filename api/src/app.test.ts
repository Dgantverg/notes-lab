import request from "supertest";
import argon2 from "argon2";
import { SignJWT } from "jose";
import { beforeEach, describe, expect, it } from "vitest";
import type { INestApplication } from "@nestjs/common";
import { createApp } from "./app.js";
import type { ImageStorage, Note, NoteStore, User, UserStore } from "./types.js";

// In-memory fakes: tests need neither AWS nor LocalStack.
class MemoryNotes implements NoteStore {
  items = new Map<string, Note>();
  async put(n: Note) { this.items.set(n.id, n); }
  async get(id: string) { return this.items.get(id); }
  async list(userId: string) {
    return [...this.items.values()]
      .filter((note) => note.userId === userId)
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt));
  }
  async remove(id: string) { this.items.delete(id); }
}
class FakeImages implements ImageStorage {
  removed: string[] = [];
  async uploadUrl(key: string) { return `https://s3.test/upload/${key}`; }
  async downloadUrl(key: string) { return `https://s3.test/download/${key}`; }
  async remove(key: string) { this.removed.push(key); }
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
});
