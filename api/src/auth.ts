import argon2 from "argon2";
import { jwtVerify, SignJWT } from "jose";
import { Injectable, UnauthorizedException } from "@nestjs/common";
import { randomBytes, randomUUID } from "node:crypto";
import { EmailTakenError, type ProfileStore, type User, type UserStore } from "./types.js";
import { nameKey } from "./names.js";
import { nameConflict } from "./profiles.js";

const ACCESS_TOKEN_TTL = "15m";
const COOKIE_NAME = "notes_access_token";
// The library defaults, made explicit: registration and the dummy hash must use the same settings.
const HASH_OPTIONS = { type: argon2.argon2id } as const;

export function normalizeEmail(email: string) {
  return email.trim().toLowerCase();
}

// Login and logout build the cookie here, so logout clears it with the same attributes.
export function sessionCookie(token: string, maxAge: number) {
  const secure = process.env.NODE_ENV === "production" ? "; Secure" : "";
  return `${COOKIE_NAME}=${token}; HttpOnly; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`;
}

export interface AuthenticatedUser {
  id: string;
  email: string;
}

function secretBytes(secret: string) {
  return new TextEncoder().encode(secret);
}

@Injectable()
export class AuthService {
  // Made at startup. An unknown email is checked against it, so it costs the same Argon2 check as a known one.
  private readonly dummyHash: Promise<string>;

  constructor(private readonly users: UserStore, private readonly jwtSecret: string, private readonly profiles: ProfileStore) {
    this.dummyHash = argon2.hash(randomBytes(32).toString("hex"), HASH_OPTIONS);
  }

  // Always hashes once; the store's condition decides whether the email is taken (no check-then-write race).
  // With a name (valid and normalized), one transaction creates the user and the name, or nothing.
  async register(email: string, password: string, name?: string): Promise<AuthenticatedUser> {
    const user: User = { id: randomUUID(), email: normalizeEmail(email), passwordHash: await argon2.hash(password, HASH_OPTIONS) };
    try {
      if (name === undefined) await this.users.put(user);
      else await this.profiles.createUserWithName(user, { userId: user.id, name, nameKey: nameKey(name) });
    } catch (error) {
      // mcp/src/api.ts relies on this status and message for an existing account.
      if (error instanceof EmailTakenError) throw new UnauthorizedException("Unable to create account");
      throw nameConflict(error);
    }
    return { id: user.id, email: user.email };
  }

  async login(email: string, password: string) {
    const user = await this.users.getByEmail(normalizeEmail(email));
    const valid = await argon2.verify(user?.passwordHash ?? (await this.dummyHash), password);
    if (!user || !valid) throw new UnauthorizedException("Invalid email or password");
    return { id: user.id, email: user.email };
  }

  async issueToken(user: AuthenticatedUser) {
    return new SignJWT({ email: user.email })
      .setProtectedHeader({ alg: "HS256", typ: "JWT" })
      .setSubject(user.id)
      .setIssuedAt()
      .setExpirationTime(ACCESS_TOKEN_TTL)
      .sign(secretBytes(this.jwtSecret));
  }

  async verify(token: string): Promise<AuthenticatedUser> {
    try {
      const { payload } = await jwtVerify(token, secretBytes(this.jwtSecret), { algorithms: ["HS256"] });
      if (typeof payload.sub !== "string" || typeof payload.email !== "string") throw new Error("Invalid claims");
      return { id: payload.sub, email: payload.email };
    } catch {
      throw new UnauthorizedException("Invalid or expired token");
    }
  }
}

export function tokenFromRequest(request: { headers: Record<string, string | string[] | undefined> }) {
  const authorization = request.headers.authorization;
  if (typeof authorization === "string" && authorization.startsWith("Bearer ")) return authorization.slice(7);
  const cookieHeader = request.headers.cookie;
  const cookie = typeof cookieHeader === "string"
    ? cookieHeader.split(";").map((part: string) => part.trim()).find((part: string) => part.startsWith(`${COOKIE_NAME}=`))
    : undefined;
  return cookie?.slice(COOKIE_NAME.length + 1);
}

export { COOKIE_NAME };