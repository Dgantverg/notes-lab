# Notes Lab Guide

This project is a small full-stack notes application for learning Nuxt, Vue, Pinia, NestJS, DynamoDB, S3, LocalStack, Lambda, Docker, and testing.

## What Was Built

### Web application

The Nuxt application lives in `web/`.

- `web/pages/index.vue` loads notes with Nuxt `useAsyncData`.
- `web/stores/notes.ts` contains the Pinia store and all browser-side API actions.
- `web/components/NoteForm.vue` collects note text and an optional image.
- `web/components/NoteCard.vue` renders notes and confirmed images, and edits or deletes a note in place.
- `web/pages/profile.vue` shows your name, email and notes. `web/components/ProfileNameForm.vue` changes the name.
- `web/components/AppHeader.vue` shows your name on every page, linking to your profile, or a link to sign in.
- `web/stores/notes.test.ts` tests the store with `$fetch` mocked.

The store supports:

- Loading notes.
- Creating notes.
- Updating notes.
- Deleting notes.
- Uploading images directly to S3 with a presigned URL.
- Confirming successful image uploads.
- Reporting failed image uploads.
- Loading your profile and changing your name.

### NestJS API

The API lives in `api/`.

The HTTP layer was rewritten with NestJS in `api/src/app.ts` while keeping the existing interfaces:

- `NoteStore` abstracts DynamoDB.
- `ImageStorage` abstracts S3.
- `ProfileStore` abstracts the names in DynamoDB.
- `Note` is the persisted note model.
- `createApp()` still accepts fake dependencies, which keeps the tests independent of AWS.

The API routes are:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/api/notes` | List notes for the configured user |
| `POST` | `/api/notes` | Create a note and optionally get an upload URL |
| `PATCH` | `/api/notes/:id` | Update a note and optionally replace its image |
| `POST` | `/api/notes/:id/image/confirm` | Mark an uploaded image as ready |
| `POST` | `/api/notes/:id/image/fail` | Mark an image upload as failed |
| `DELETE` | `/api/notes/:id` | Delete a note and its image |
| `POST` | `/api/auth/register` | Create an account, optionally with a name |
| `POST` | `/api/auth/login` | Log in; an account without a name gets one |
| `GET` | `/api/auth/me` | Show who is logged in |
| `POST` | `/api/auth/logout` | Clear the login cookie |
| `GET` | `/api/profile` | Show your own name and email |
| `PATCH` | `/api/profile` | Change your name |

### Image lifecycle

Images use an explicit `imageStatus` field:

- `none`: the note has no image.
- `pending`: the API created an image key and the browser has not confirmed the upload.
- `ready`: the browser uploaded the image and confirmed it.
- `failed`: the browser upload failed.

The API only creates an `imageUrl` for `ready` images. This prevents a note from exposing a URL for an object that was never successfully uploaded.

The flow is:

1. The browser sends the note to the API.
2. The API stores the note as `pending` and returns a presigned S3 URL.
3. The browser uploads the file directly to S3.
4. On success, the browser calls the confirmation endpoint.
5. On failure, the browser calls the failure endpoint.
6. The API returns a download URL only after confirmation.

### DynamoDB query design

The DynamoDB table keeps `id` as its primary key and has a global secondary index named `userId-createdAt-index`:

- Partition key: `userId`.
- Sort key: `createdAt`.

`api/src/aws.ts` uses `QueryCommand` against this index instead of scanning the entire table. Queries are user-scoped and request newest notes first with `ScanIndexForward: false`.

The LocalStack table is created by `localstack/init.sh`.

### Unique names

The `profiles` table holds two items per user: `user#<user id>` with the name, and `name#<normalized name>` with the user id. A key can exist only once, so two users can never hold the same name. "Frodo", "frodo" and " Frodo " have the same key.

One DynamoDB transaction changes both items, each with a condition. If two requests claim a name at the same moment, one succeeds and the other gets HTTP 409. A registration with a name also creates the user in that transaction, so a taken name leaves no account behind.

An account without a name gets one at login: a random free name from `api/src/name-list.ts`, then a numbered one such as "Frodo 2", and finally one with a random number.

### Thumbnail Lambda

The Lambda lives in `lambda/src/handler.ts`.

When an object is created under `images/`, it:

1. Downloads the object from S3.
2. Resizes it to fit within 320 by 320 pixels.
3. Converts it to a JPEG.
4. Writes the result under `thumbnails/`.

The S3 notification is filtered with the prefix `images/`. Since the Lambda writes to `thumbnails/`, its own output cannot invoke it again.

The local deployment script is `lambda/deploy-local.sh`.

## Running The Project

Requirements:

- Node.js 22.22.3 or newer (or 24.15 or newer).
- Docker.

Start LocalStack in one terminal:

```bash
docker compose up
```

Install and start the API in a second terminal:

```bash
cd api
npm install
npm run dev
```

Install and start Nuxt in a third terminal:

```bash
cd web
npm install
npm run dev
```

Open <http://localhost:3000>.

The API uses `http://localhost:3001` by default. Create an account at `/login`, with a name if you like; passwords are hashed with Argon2 and the API stores a short-lived JWT in an httpOnly cookie. **Log out** in the header clears it. Too many login or registration attempts get HTTP 429 with a waiting time of at most a minute. Override `TABLE_NAME`, `BUCKET_NAME`, `JWT_SECRET`, `USERS_TABLE_NAME`, `PROFILES_TABLE_NAME`, `TRUST_PROXY_HOPS`, or the AWS and CORS environment variables documented in `api/src/config.ts`.

## Deploying The Local Thumbnail Lambda

Start LocalStack first, then run:

```bash
./lambda/deploy-local.sh
```

The script builds the TypeScript handler, packages production dependencies, creates the LocalStack Lambda, and configures the S3 notification with the `images/` prefix filter.

The Lambda needs access to the `notes-images` bucket. In real AWS, its execution role should grant:

- `s3:GetObject` for `arn:aws:s3:::notes-images/images/*`.
- `s3:PutObject` for `arn:aws:s3:::notes-images/thumbnails/*`.
- CloudWatch Logs permissions.

## Testing And Typechecking

Run API tests and checks:

```bash
cd api
npm test
npm run typecheck
npm run build
```

Run web tests and checks:

```bash
cd web
npm test
npm run typecheck
```

Run Lambda checks:

```bash
cd lambda
npm run typecheck
npm run build
bash deploy-local.sh
```

The API tests use in-memory `NoteStore` and `ImageStorage` fakes. This is useful to study: business behavior can be tested without Docker, LocalStack, or AWS credentials.

## How To Learn From The Code

### 1. Follow one note through the system

Start at `web/components/NoteForm.vue`, then follow the emitted payload into `web/pages/index.vue`, the Pinia action in `web/stores/notes.ts`, the Nest controller in `api/src/app.ts`, and finally `api/src/aws.ts`.

Ask yourself:

- Which layer owns validation?
- Which layer owns persistence?
- Which layer creates presigned URLs?
- Why does the browser upload directly to S3?

### 2. Compare interfaces with implementations

Read `api/src/types.ts` first, then compare the interfaces with `DynamoNoteStore` and `S3ImageStorage` in `api/src/aws.ts`. The API depends on the interfaces, not on AWS-specific classes. That is why the tests can use memory fakes.

### 3. Study the DynamoDB index

Compare the table definition in `localstack/init.sh` with the `QueryCommand` in `api/src/aws.ts`. Notice that every key used by a DynamoDB query must be part of the table or index key schema.

Experiment by changing the sort direction or adding a `createdAt` range condition.

### 4. Study upload failure handling

Force the browser upload to fail and observe that the note becomes `failed` and has no `imageUrl`. Then inspect the confirmation endpoint and the `ready` check in the DTO mapping.

### 5. Study the Lambda trigger boundary

Compare the notification prefix in `lambda/deploy-local.sh` with the output prefix in `lambda/src/handler.ts`. Change the output prefix to `images/` temporarily and reason about why that would create a recursive trigger.

### 6. Add tests before changing behavior

The API tests in `api/src/app.test.ts` cover validation, listing, user isolation, image confirmation, failed uploads, and deletion. Add a test first when changing a route, then implement the behavior and rerun the focused test.

## Useful Experiments

- Add pagination to the DynamoDB query.
- Add an image cleanup job for notes stuck in `pending`.
- Store a thumbnail key on the note and expose a separate thumbnail URL.
- Add authentication and derive `userId` from a verified request instead of `USER_ID`.
- Add a Lambda test with a mocked S3 client and a small fixture image.
- Add a DynamoDB integration test against LocalStack.
- Add a `Query` condition that lists only notes newer than a supplied timestamp.
- Add structured logging and request IDs to the NestJS API.
