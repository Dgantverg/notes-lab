# Notes lab: Nuxt 4 + NestJS + AWS

See [documentation/notes-lab-guide.md](documentation/notes-lab-guide.md) for a complete walkthrough of the implemented features, commands, architecture, and learning exercises.

A small project for learning this stack: **Vue 3 / Nuxt 4 / Pinia**, a **NestJS 11 REST API** in TypeScript, and **AWS** (S3, DynamoDB, IAM concepts), with **Docker** and **GitHub Actions CI**. AWS runs locally on LocalStack, so there is no account or billing.

```
Browser (Nuxt 4, Vue 3, Pinia)
   |  1. POST /api/notes  -> API (NestJS on Express 5, zod) -> DynamoDB (notes)
   |  2. PUT file to a presigned URL ------------------------------> S3 (images)
   |  3. GET /api/notes   -> API returns notes + presigned image URLs
```

Notes need a login, and each user sees only their own. Each user also has a unique name, which they can change on their profile page. The image file never goes through the API. The API signs a short-lived URL and the browser talks to S3 directly.

## Run it

Needs Node 22.22.3+ (or 24.15+) and Docker.

```bash
docker compose up                      # terminal 1: LocalStack + creates bucket and tables
cp api/.env.example api/.env          # once: local config; then set JWT_SECRET (openssl rand -base64 32)
cd api && npm install && npm run dev   # terminal 2: API on :3001
cd web && npm install && npm run dev   # terminal 3: Nuxt on :3000
```

Open http://localhost:3000 and create an account. LocalStack loses all data when it stops; `npm run demo-data` in `mcp/` recreates a demo account with example notes (see [mcp/README.md](mcp/README.md)). `cd api && npm test` runs the API tests (no AWS needed).

## What each part teaches

| Where | Concept |
|---|---|
| `api/src/types.ts`, `app.ts` | Dependency injection: the app depends on `NoteStore`/`ImageStorage` interfaces, not on AWS |
| `api/src/app.test.ts` | Testing with in-memory fakes and supertest |
| `api/src/aws.ts` | AWS SDK v3, DynamoDB document client, paginated Query, conditional writes, presigned URLs, LocalStack vs real AWS |
| `api/src/auth.ts` | Passwords hashed with Argon2, a 15-minute JWT in an httpOnly cookie |
| `api/src/profiles.ts`, `transactions.ts` | Unique names with DynamoDB transactions, conditions and a limited retry |
| `api/src/rate-limit.ts` | Limit on login and registration attempts, counted in memory |
| `api/src/config.ts` | Environment-based config; one build runs locally, in Docker and on AWS |
| `api/Dockerfile` | Multi-stage build, production-only dependencies, non-root user |
| `localstack/init.sh` | Bucket, CORS, tables and indexes (infrastructure as a script) |
| `lambda/` | S3-triggered TypeScript thumbnail Lambda (see the known limits) |
| `mcp/` | MCP server that lets an AI assistant search, read and add notes through the API; see [mcp/README.md](mcp/README.md) |
| `web/stores/notes.ts` | Pinia setup store, async actions, the browser to S3 upload flow |
| `web/pages/index.vue` | Nuxt `useAsyncData` (loads in the browser, after hydration) |
| `web/components/*` | `<script setup lang="ts">`, typed props, typed emits, `v-model`, scoped CSS |
| `factory/` | Development tool: AI agents that build tickets, with a human approving every plan; see [factory/README.md](factory/README.md) |
| `.github/workflows/ci.yml` | CI: typecheck, test, build, factory tests, dependency audit |

## Exercises

1. Read `aws.ts` and explain why there are two S3 clients (`s3` and `signer`).
2. Replace the API's own login with Amazon Cognito.

These earlier exercises are already built. Read the code to see one solution:

| Exercise | Where |
|---|---|
| Update a note, with an edit mode on the website | `update` in `api/src/app.ts`, `web/components/NoteForm.vue` |
| Test the Pinia store with `$fetch` mocked | `web/stores/notes.test.ts` |
| Read a user's notes with a Query on an index instead of a Scan | `list` in `api/src/aws.ts`, `localstack/init.sh` |
| Track the image status and confirm uploads | `confirm` in `api/src/app.ts` |
| Create thumbnails with an S3-triggered Lambda | `lambda/src/handler.ts` |
| Rewrite the API in NestJS, keeping the interfaces | `api/src/app.ts` |
| Add a login and limit notes to their owner | `api/src/auth.ts`, `ownedNote` in `api/src/app.ts` |

## Going to real AWS

**Read the [known limits](#known-limits) first.** This is a learning project. Login and registration are protected against repeated attempts, but other gaps remain.

1. Create the resources as in `localstack/init.sh`: the notes table with its two indexes, the users and profiles tables, and an S3 bucket. Add a CORS rule for your frontend origin. If the notes table already exists, add `feed-createdAt-index` to it. The app does not use this index yet; NL-26 will.
2. Remove `AWS_ENDPOINT_URL` and `PUBLIC_S3_ENDPOINT` from the environment. The SDK then uses real AWS.
3. Give the API an IAM role, not access keys. Minimum permissions:
   - `dynamodb:PutItem`, `GetItem`, `DeleteItem` on the notes table
   - `dynamodb:Query` on its indexes, `<notes table ARN>/index/userId-createdAt-index` and `<notes table ARN>/index/feed-createdAt-index`
   - `dynamodb:PutItem`, `GetItem` on the users table
   - `dynamodb:PutItem`, `GetItem`, `DeleteItem`, `BatchGetItem` on the profiles table
   - `s3:PutObject`, `GetObject`, `DeleteObject` on `arn:aws:s3:::<bucket>/images/*`
   - `s3:DeleteObject` on `arn:aws:s3:::<bucket>/thumbnails/*`

   A presigned URL has only the permissions of the identity that signed it.
4. Push the API image to ECR and run it on ECS Fargate or App Runner. Set `CORS_ORIGIN` to the site's URL, and `TRUST_PROXY_HOPS` as described below.
5. Build the Nuxt app with `NUXT_PUBLIC_API_BASE` pointing at the API, and deploy `.output` to a Node host or container.

### Login limits behind a proxy

In 60 seconds the API accepts 20 login and registration attempts per address and 5 per account. After that it answers 429 and says how long to wait.

Behind a load balancer or proxy, the API sees the proxy's address instead of the user's. It then needs the `X-Forwarded-For` header, the only header it can trust for this. `TRUST_PROXY_HOPS` says how many proxies stand in front of the API, from 0 to 5:

- **0 (default):** the header is ignored. Correct if clients connect directly.
- **1:** one proxy, such as a single load balancer that adds the client's address to the header.
- **Too low:** all users share one address, so a few of them can block everyone.
- **Too high:** clients can invent an address and avoid the limit per address.

Make sure the API can be reached only through the proxy. Otherwise a client can connect directly and send its own header.

The limit does not stop an attacker with very many addresses, such as a botnet. For a public API, also add a rate limit for `/api/auth/*` in front of it, for example an AWS WAF rule.

## Cleaning up leftover files

The API deletes an image and its thumbnail together with the note. If S3 fails at that moment, the API logs the file name and the file stays. Uploads that lost a race, and thumbnails made after a deletion, can stay as well. The cleanup finds files that no note uses:

```bash
cd api
npm run cleanup               # only lists the files
npm run cleanup -- --delete   # deletes them
```

It uses the bucket and table from `api/.env` and prints their names first. It keeps every image and pending image that a note names, their thumbnails, and all files younger than one day. It deletes nothing if it cannot read all files and notes, or if no note uses any of the files, because that can mean a wrong table or bucket.

On AWS, run `node dist/cleanup-cli.js` with its own role, not the API's:

- `dynamodb:Scan` on the notes table
- `s3:ListBucket` on `arn:aws:s3:::<bucket>`, limited to the prefixes `images/*` and `thumbnails/*` (condition `StringLike` on `s3:prefix`)
- `s3:DeleteObject` on `arn:aws:s3:::<bucket>/images/*` and `thumbnails/*`

The shared configuration also requires `JWT_SECRET`, although the cleanup does not use it. Give it a random value of its own, not the API's secret.

## Known limits

- A presigned PUT cannot enforce a maximum file size. Use a presigned POST policy for that.
- The login limits are counted in memory: each API instance counts separately, and a restart sets the counters to zero.
- Someone who keeps sending wrong passwords for an account can keep blocking its login, for at most a minute at a time.
- Logging out clears the cookie. A copied token still works until it expires, at most 15 minutes after the login.
- Registration refuses an email that already has an account, so it reveals that the account exists. Avoiding this needs email confirmation.
- Registration and the profile page reveal whether a name is taken. Names are meant to be visible to all users; the email is shown only to its owner.
- Names can imitate each other with similar letters from other alphabets, such as a Cyrillic "о" in "Frodo".
- Names cannot contain combining marks, so many names in scripts such as Hindi or Thai are refused.
- A user's notes are loaded all at once, without pages. Only the cleanup command scans the whole table.
- The thumbnail Lambda cannot be deployed with this LocalStack setup, because `docker-compose.yml` starts only S3 and DynamoDB. The website does not show thumbnails yet.
- The API tests use in-memory fakes. CI does not run the app against LocalStack.

## Troubleshooting

- **Browser upload fails with a CORS error:** the init script did not run. Check the LocalStack logs for "notes-lab resources created".
- **Login returns 500:** the API cannot read the `users` or `profiles` table when LocalStack is stopped or initialization failed. Start LocalStack, then confirm that the `notes`, `users` and `profiles` tables exist with `awslocal dynamodb list-tables` (or `aws --endpoint-url http://localhost:4566 dynamodb list-tables --region us-east-1`). The initialization script is safe to run again.
- **Upload returns 403:** the `Content-Type` header must match the file type the API signed.
- **LocalStack image will not start:** newer LocalStack images may require an account. Keep the pinned tag, or create a free account and add an auth token.
