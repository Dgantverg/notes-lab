import "reflect-metadata";
import {
  BadRequestException,
  ConflictException,
  Controller,
  Delete,
  DynamicModule,
  Get,
  HttpCode,
  HttpStatus,
  Inject,
  Injectable,
  Module,
  NotFoundException,
  ServiceUnavailableException,
  UnauthorizedException,
  Param,
  Patch,
  Post,
  Body,
  CanActivate,
  ExecutionContext,
  UseGuards,
  Req,
} from "@nestjs/common";
import { NestFactory } from "@nestjs/core";
import type { INestApplication } from "@nestjs/common";
import express, { type Request } from "express";
import { randomUUID } from "node:crypto";
import { z } from "zod";
import { IMAGE_TYPES, VersionConflictError, type Deps, type ImageStatus, type ImageStorage, type Note, type NoteStore } from "./types.js";
import { describeError } from "./s3-errors.js";
import { thumbnailKey } from "./thumbnails.js";
import { AuthService, COOKIE_NAME, tokenFromRequest, type AuthenticatedUser } from "./auth.js";

const NOTES = Symbol("NOTES");
const IMAGES = Symbol("IMAGES");
const noteFields = {
  title: z.string().trim().min(1).max(100),
  body: z.string().max(2000),
  imageContentType: z.enum(IMAGE_TYPES).optional(),
};
const createNoteSchema = z.object({ ...noteFields, body: noteFields.body.default("") });
// Never add a default here: it would overwrite stored fields the client left out.
const updateNoteSchema = z.object(noteFields).partial();
// The longest key, images/<uuid>-<uuid>.jpg, has 84 characters.
const confirmSchema = z.object({ uploadKey: z.string().max(200) }).partial();
const EXTENSIONS = { "image/jpeg": "jpg", "image/png": "png" } as const;
const VERSION_CONFLICT = "This note was changed by another request. Reload it and try again.";
const IMAGE_NOT_UPLOADED = "The image file has not been uploaded yet.";
const IMAGE_CHECK_FAILED = "Could not check the uploaded image. Try again later.";
const authSchema = z.object({ email: z.string().email(), password: z.string().min(8).max(200) });
type AuthRequest = Request & { user?: AuthenticatedUser };

@Injectable()
class AuthGuard implements CanActivate {
  constructor(@Inject(AuthService) private readonly auth: AuthService) {}

  async canActivate(context: ExecutionContext) {
    const request = context.switchToHttp().getRequest<AuthRequest>();
    const token = tokenFromRequest(request);
    if (!token) throw new UnauthorizedException("Authentication required");
    request.user = await this.auth.verify(token);
    return true;
  }
}

function parse<T>(schema: z.ZodType<T>, value: unknown): T {
  const result = schema.safeParse(value);
  if (!result.success) {
    throw new BadRequestException({
      error: "Invalid request",
      details: result.error.issues.map((issue) => `${issue.path.join(".")}: ${issue.message}`),
    });
  }
  return result.data;
}

@Injectable()
class NotesService {
  constructor(
    @Inject(NOTES) private readonly notes: NoteStore,
    @Inject(IMAGES) private readonly images: ImageStorage,
  ) {}

  private async toDto(note: Note) {
    const imageStatus = note.imageStatus ?? (note.imageKey ? "ready" : "none") as ImageStatus;
    return {
      id: note.id,
      title: note.title,
      body: note.body,
      createdAt: note.createdAt,
      imageStatus,
      imageUrl: note.imageKey && imageStatus === "ready" ? await this.images.downloadUrl(note.imageKey) : undefined,
    };
  }

  async list(userId: string) {
    return Promise.all((await this.notes.list(userId)).map((note) => this.toDto(note)));
  }

  async create(userId: string, input: unknown) {
    const { title, body, imageContentType } = parse(createNoteSchema, input);
    const id = randomUUID();
    const imageKey = imageContentType ? `images/${id}.${EXTENSIONS[imageContentType]}` : undefined;
    const note: Note = {
      id,
      userId,
      title,
      body,
      imageKey,
      imageStatus: imageKey ? "pending" : "none",
      createdAt: new Date().toISOString(),
      version: 1,
    };
    await this.notes.put(note);
    const uploadUrl = imageKey && imageContentType ? await this.images.uploadUrl(imageKey, imageContentType) : undefined;
    return { note: await this.toDto(note), uploadUrl, uploadKey: uploadUrl ? imageKey : undefined };
  }

  private conflictOr(error: unknown) {
    return error instanceof VersionConflictError ? new ConflictException(VERSION_CONFLICT) : error;
  }

  // Saves only if the stored note still has readVersion (a legacy note without a version counts as 0).
  private async save(note: Note, readVersion: number | undefined) {
    note.version = (readVersion ?? 0) + 1;
    try {
      await this.notes.put(note, { userId: note.userId, expectedVersion: readVersion });
    } catch (error) {
      throw this.conflictOr(error);
    }
  }

  private async ownedNote(id: string, userId: string) {
    const note = await this.notes.get(id);
    if (!note || note.userId !== userId) throw new NotFoundException("Note not found");
    return note;
  }

  // Same fallback as toDto: legacy items without imageStatus count as visible.
  private hasVisibleImage(note: Note) {
    return Boolean(note.imageKey) && (note.imageStatus ?? "ready") === "ready";
  }

  // Only called after the note is saved: an S3 error can leave an orphan, never a note pointing at a deleted object.
  private async removeImagesQuietly(keys: (string | undefined)[]) {
    for (const key of keys) {
      if (!key) continue;
      await this.removeOrLog(key, () => this.images.remove(key));
      await this.removeOrLog(thumbnailKey(key), () => this.images.removeThumbnail(key));
    }
  }

  // Best effort: the cleanup (cleanup.ts) finds what is left behind.
  private async removeOrLog(key: string, remove: () => Promise<void>) {
    try {
      await remove();
    } catch (error) {
      console.warn(`Could not delete ${key}: ${describeError(error)}`);
    }
  }

  // The S3 error is dropped on purpose: its message (bucket, ARN) must never reach the browser.
  private async assertUploaded(key: string) {
    let uploaded: boolean;
    try {
      uploaded = await this.images.exists(key);
    } catch {
      throw new ServiceUnavailableException(IMAGE_CHECK_FAILED);
    }
    if (!uploaded) throw new ConflictException(IMAGE_NOT_UPLOADED);
  }

  async update(userId: string, id: string, input: unknown) {
    const note = await this.ownedNote(id, userId);
    const readVersion = note.version;
    const { title, body, imageContentType } = parse(updateNoteSchema, input);
    if (title !== undefined) note.title = title;
    if (body !== undefined) note.body = body;
    const obsoleteKeys: (string | undefined)[] = [];
    let uploadKey: string | undefined;
    if (imageContentType !== undefined) {
      if (this.hasVisibleImage(note)) {
        // Keep imageKey and imageStatus untouched; upload to a fresh key so the old object is never overwritten.
        obsoleteKeys.push(note.pendingImageKey);
        note.pendingImageKey = `images/${id}-${randomUUID()}.${EXTENSIONS[imageContentType]}`;
        uploadKey = note.pendingImageKey;
      } else {
        // A fixed key only for the first image: a stale tab's confirm/fail must never match a later upload.
        const newKey = note.imageKey
          ? `images/${id}-${randomUUID()}.${EXTENSIONS[imageContentType]}`
          : `images/${id}.${EXTENSIONS[imageContentType]}`;
        if (note.imageKey !== newKey) obsoleteKeys.push(note.imageKey);
        note.imageKey = newKey;
        note.imageStatus = "pending";
        uploadKey = note.imageKey;
      }
    }
    await this.save(note, readVersion);
    await this.removeImagesQuietly(obsoleteKeys);
    const uploadUrl = uploadKey && imageContentType ? await this.images.uploadUrl(uploadKey, imageContentType) : undefined;
    return { note: await this.toDto(note), uploadUrl, uploadKey: uploadUrl ? uploadKey : undefined };
  }

  async confirm(userId: string, id: string, status: "ready" | "failed", input: unknown) {
    const note = await this.ownedNote(id, userId);
    const readVersion = note.version;
    // Express 5 leaves req.body undefined when the request has no body.
    const { uploadKey } = parse(confirmSchema, input ?? {});
    const currentPendingKey = note.pendingImageKey ?? (note.imageStatus === "pending" ? note.imageKey : undefined);
    if (uploadKey !== undefined && uploadKey !== currentPendingKey) throw new ConflictException("This upload is no longer pending.");
    if (note.pendingImageKey) {
      const pendingKey = note.pendingImageKey;
      if (status === "ready") {
        // Before any change or delete: a refused confirm must leave the old image in place.
        await this.assertUploaded(pendingKey);
        const oldKey = note.imageKey;
        note.imageKey = pendingKey;
        note.pendingImageKey = undefined;
        note.imageStatus = "ready";
        await this.save(note, readVersion);
        if (oldKey && oldKey !== note.imageKey) await this.removeImagesQuietly([oldKey]);
      } else {
        note.pendingImageKey = undefined;
        await this.save(note, readVersion);
        await this.removeImagesQuietly([pendingKey]);
      }
      return { note: await this.toDto(note) };
    }
    if (!note.imageKey || note.imageStatus !== "pending") throw new ConflictException("Note has no pending image upload");
    if (status === "ready") await this.assertUploaded(note.imageKey);
    note.imageStatus = status;
    await this.save(note, readVersion);
    return { note: await this.toDto(note) };
  }

  async remove(userId: string, id: string) {
    const note = await this.ownedNote(id, userId);
    try {
      await this.notes.remove(id, { userId, expectedVersion: note.version });
    } catch (error) {
      throw this.conflictOr(error);
    }
    await this.removeImagesQuietly([note.imageKey, note.pendingImageKey]);
  }
}

@Controller("api/auth")
class AuthController {
  constructor(@Inject(AuthService) private readonly auth: AuthService) {}

  @Post("register")
  async register(@Body() body: unknown) {
    const { email, password } = parse(authSchema, body);
    return { user: await this.auth.register(email, password) };
  }

  @Post("login")
  async login(@Body() body: unknown, @Req() request: Request) {
    const { email, password } = parse(authSchema, body);
    const user = await this.auth.login(email, password);
    const token = await this.auth.issueToken(user);
    const secure = process.env.NODE_ENV === "production" ? "; Secure" : "";
    request.res?.setHeader("Set-Cookie", `${COOKIE_NAME}=${token}; HttpOnly; Path=/; Max-Age=900; SameSite=Lax${secure}`);
    return { user };
  }

  @Get("me")
  @UseGuards(AuthGuard)
  me(@Req() request: AuthRequest) { return { user: request.user }; }
}

@Controller()
class NotesController {
  constructor(@Inject(NotesService) private readonly service: NotesService) {}

  @Get("health") health() { return { status: "ok" }; }
  private user(request: AuthRequest) { return request.user!.id; }
  @Get("api/notes") @UseGuards(AuthGuard) list(@Req() request: AuthRequest) { return this.service.list(this.user(request)); }
  @Post("api/notes") @UseGuards(AuthGuard) create(@Req() request: AuthRequest, @Body() body: unknown) { return this.service.create(this.user(request), body); }
  @Patch("api/notes/:id") @UseGuards(AuthGuard) update(@Req() request: AuthRequest, @Param("id") id: string, @Body() body: unknown) { return this.service.update(this.user(request), id, body); }
  @Post("api/notes/:id/image/confirm") @UseGuards(AuthGuard) @HttpCode(HttpStatus.OK) confirm(@Req() request: AuthRequest, @Param("id") id: string, @Body() body: unknown) { return this.service.confirm(this.user(request), id, "ready", body); }
  @Post("api/notes/:id/image/fail") @UseGuards(AuthGuard) @HttpCode(HttpStatus.OK) fail(@Req() request: AuthRequest, @Param("id") id: string, @Body() body: unknown) { return this.service.confirm(this.user(request), id, "failed", body); }
  @Delete("api/notes/:id") @UseGuards(AuthGuard) @HttpCode(HttpStatus.NO_CONTENT) async remove(@Req() request: AuthRequest, @Param("id") id: string) { await this.service.remove(this.user(request), id); }
}

@Module({})
class NotesModule {
  static register(deps: Deps): DynamicModule {
    return {
      module: NotesModule,
      controllers: [NotesController, AuthController],
      providers: [
        NotesService,
        AuthGuard,
        { provide: AuthService, useFactory: () => new AuthService(deps.users, deps.jwtSecret) },
        { provide: NOTES, useValue: deps.notes },
        { provide: IMAGES, useValue: deps.images },
      ],
    };
  }
}

export async function createApp(deps: Deps): Promise<INestApplication> {
  const app = await NestFactory.create(NotesModule.register(deps), { bodyParser: false });
  app.enableCors({ origin: deps.corsOrigin, credentials: true });
  app.use(express.json({ limit: "10kb" }));
  await app.init();
  return app;
}
