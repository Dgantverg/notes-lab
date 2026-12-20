import argon2 from "argon2";
import { jwtVerify, SignJWT } from "jose";
import { Injectable, UnauthorizedException } from "@nestjs/common";
import { randomUUID } from "node:crypto";
import type { User, UserStore } from "./types.js";

const ACCESS_TOKEN_TTL = "15m";
const COOKIE_NAME = "notes_access_token";

export interface AuthenticatedUser {
  id: string;
  email: string;
}

function secretBytes(secret: string) {
  return new TextEncoder().encode(secret);
}

@Injectable()
export class AuthService {
  constructor(private readonly users: UserStore, private readonly jwtSecret: string) {}

  async register(email: string, password: string): Promise<AuthenticatedUser> {
    const normalizedEmail = email.trim().toLowerCase();
    if (await this.users.getByEmail(normalizedEmail)) throw new UnauthorizedException("Unable to create account");
    const user: User = { id: randomUUID(), email: normalizedEmail, passwordHash: await argon2.hash(password) };
    await this.users.put(user);
    return { id: user.id, email: user.email };
  }

  async login(email: string, password: string) {
    const user = await this.users.getByEmail(email.trim().toLowerCase());
    if (!user || !(await argon2.verify(user.passwordHash, password))) throw new UnauthorizedException("Invalid email or password");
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