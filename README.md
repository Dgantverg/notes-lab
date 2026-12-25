# Notes lab: Nuxt 4 + Node/TypeScript + AWS

See [documentation/notes-lab-guide.md](documentation/notes-lab-guide.md) for a complete walkthrough of the implemented features, commands, architecture, and learning exercises.

A small project for learning this stack: **Vue 3 / Nuxt 4 / Pinia**, a **Node.js + TypeScript REST API**, and **AWS** (S3, DynamoDB, IAM concepts), with **Docker** and **GitHub Actions CI**. AWS runs locally on LocalStack, so there is no account or billing.

```
Browser (Nuxt 4, Vue 3, Pinia)
   |  1. POST /api/notes  -> API (Express 5, TypeScript, zod) -> DynamoDB (note metadata)
   |  2. PUT file to a presigned URL ------------------------------> S3 (images)
   |  3. GET /api/notes   -> API returns notes + presigned image URLs
```

The file never goes through the API. The API signs a short-lived URL and the browser talks to S3 directly. This is the same idea as the pre-signed URLs in your BeUnreal exercise.

## Run it

Needs Node 22.22.3+ (or 24.15+) and Docker.

```bash
docker compose up                      # terminal 1: LocalStack + creates bucket and table
cp api/.env.example api/.env          # once: local config; then set JWT_SECRET (openssl rand -base64 32)
cd api && npm install && npm run dev   # terminal 2: API on :3001
cd web && npm install && npm run dev   # terminal 3: Nuxt on :3000
```

Open http://localhost:3000. `cd api && npm test` runs the API tests (no AWS needed).

## What each part teaches

| Where | Concept |
|---|---|
| `api/src/types.ts`, `app.ts` | Dependency injection: the app depends on `NoteStore`/`ImageStorage` interfaces, not on AWS |
| `api/src/app.test.ts` | Testing with in-memory fakes and supertest |
| `api/src/aws.ts` | AWS SDK v3, DynamoDB document client, paginated Scan, presigned URLs, LocalStack vs real AWS |
| `api/src/config.ts` | Environment-based config; one build runs locally, in Docker and on AWS |
| `api/Dockerfile` | Multi-stage build, production-only dependencies, non-root user |
| `localstack/init.sh` | Bucket, CORS and table setup (infrastructure as a script) |
| `lambda/` | S3-triggered TypeScript thumbnail Lambda; deploy locally with `./lambda/deploy-local.sh` |
| `mcp/` | MCP server that lets an AI assistant search and read notes through the API; see [mcp/README.md](mcp/README.md) |
| `web/stores/notes.ts` | Pinia setup store, async actions, the browser to S3 upload flow |
| `web/pages/index.vue` | Nuxt `useAsyncData` (loads in the browser, after hydration) |
| `web/components/*` | `<script setup lang="ts">`, typed props, typed emits, `v-model`, scoped CSS |
| `factory/` | Development tool: AI agents that build tickets, with a human approving every plan; see [factory/README.md](factory/README.md) |
| `.github/workflows/ci.yml` | CI: typecheck, test, build |

## Exercises, easiest first

1. Read `aws.ts` and explain why there are two S3 clients (`s3` and `signer`).
2. Add a `PATCH /api/notes/:id` route and a test for it. Add an edit mode in `NoteCard.vue`.
3. Add a Vitest test for the Pinia store, with `$fetch` mocked.
4. Replace the table Scan with a Query: add a `userId` key and a GSI sorted by `createdAt`.
5. A failed upload currently leaves a note whose image 404s. Add an `imageStatus` field and confirm the upload.
6. The S3-triggered TypeScript thumbnail Lambda is in `lambda/`. Its notification filters on `images/`, while thumbnails are written under `thumbnails/`.
7. Rewrite the API in NestJS, keeping the interfaces and tests.
8. Add authentication (JWT middleware, then Cognito) and scope notes per user.

## Going to real AWS

1. Create the table (partition key `id`, string) and an S3 bucket. Add a CORS rule for your frontend origin.
2. Remove `AWS_ENDPOINT_URL` and `PUBLIC_S3_ENDPOINT` from the environment. The SDK then uses real AWS.
3. Give the API an IAM role, not access keys. Minimum permissions:
   - `dynamodb:PutItem`, `GetItem`, `Scan`, `DeleteItem` on the table
   - `s3:PutObject`, `GetObject`, `DeleteObject` on `arn:aws:s3:::<bucket>/images/*`
   - `s3:DeleteObject` on `arn:aws:s3:::<bucket>/thumbnails/*`

   A presigned URL has only the permissions of the identity that signed it.
4. Push the API image to ECR and run it on ECS Fargate or App Runner. Set `CORS_ORIGIN` to the site's URL.
5. Build the Nuxt app with `NUXT_PUBLIC_API_BASE` pointing at the API, and deploy `.output` to a Node host or container.

## Cleaning up leftover files

The API deletes an image and its thumbnail together with the note. If S3 fails at that moment, the API logs the file name and the file stays. Uploads that lost a race, and thumbnails made after a deletion, can stay as well. The cleanup finds files that no note uses:

```bash
cd api
npm run cleanup               # only lists the files
npm run cleanup -- --delete   # deletes them
```

It uses the bucket and table from `api/.env` and prints their names first. It keeps every image and pending image that a note names, their thumbnails, and all files younger than one day. It deletes nothing if it cannot read all files and notes, or if no note uses any of the files, because that can mean a wrong table or bucket.

On AWS, run `node dist/cleanup-cli.js` with its own role, not the API's:

- `dynamodb:Scan` on the table
- `s3:ListBucket` on `arn:aws:s3:::<bucket>`, limited to the prefixes `images/*` and `thumbnails/*` (condition `StringLike` on `s3:prefix`)
- `s3:DeleteObject` on `arn:aws:s3:::<bucket>/images/*` and `thumbnails/*`

The shared configuration also requires `JWT_SECRET`, although the cleanup does not use it. Give it a random value of its own, not the API's secret.

## Known limits

- A presigned PUT cannot enforce a maximum file size. Use a presigned POST policy for that.
- `Scan` does not scale (see exercise 4).
- No authentication, so anyone can read and delete notes.
- Verified here: the API typechecks and its 5 tests pass, the presigned URLs point at `localhost:4566`, and the Nuxt app typechecks and builds. The full flow against LocalStack was not run in the build environment, since it needs Docker.

## Troubleshooting

- **Browser upload fails with a CORS error:** the init script did not run. Check the LocalStack logs for "notes-lab resources created".
- **Login returns 500:** the API cannot read the `users` table when LocalStack is stopped or initialization failed. Start LocalStack, then confirm both tables exist with `awslocal dynamodb list-tables` (or `aws --endpoint-url http://localhost:4566 dynamodb list-tables --region us-east-1`). The initialization script is safe to run again.
- **Upload returns 403:** the `Content-Type` header must match the file type the API signed.
- **LocalStack image will not start:** newer LocalStack images may require an account. Keep the pinned tag, or create a free account and add an auth token.
