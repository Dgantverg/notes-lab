// Anyone who knows this secret can log in as any user, and this repository is
// public. So there is no default, and example values are rejected.
export function requireJwtSecret(value: string | undefined): string {
  if (!value || value.length < 32 || value.includes("change-me")) {
    throw new Error("Set JWT_SECRET to a random value of at least 32 characters, e.g.: openssl rand -base64 32");
  }
  return value;
}

// The number of proxies in front of the API whose X-Forwarded-For is trusted.
// With 0 the header is ignored, so a client cannot fake its address. Only an unset variable means 0.
export function parseTrustProxyHops(value: string | undefined): number {
  if (value === undefined) return 0;
  if (!/^[0-5]$/.test(value)) {
    throw new Error("Set TRUST_PROXY_HOPS to a whole number from 0 to 5 (default 0): the number of proxies in front of the API whose X-Forwarded-For is trusted.");
  }
  return Number(value);
}

// All configuration comes from environment variables (12-factor style),
// so the same build runs locally, in Docker and on AWS.
export const config = {
  port: Number(process.env.PORT ?? 3001),
  region: process.env.AWS_REGION ?? "us-east-1",
  // Set only for LocalStack. When undefined, the AWS SDK talks to real AWS.
  awsEndpoint: process.env.AWS_ENDPOINT_URL,
  // Host the *browser* can reach. Presigned URLs embed this host. Inside Docker
  // the API reaches LocalStack as "localstack:4566", but the browser needs "localhost:4566".
  publicS3Endpoint: process.env.PUBLIC_S3_ENDPOINT ?? process.env.AWS_ENDPOINT_URL,
  tableName: process.env.TABLE_NAME ?? "notes",
  notesByUserIndexName: process.env.NOTES_BY_USER_INDEX_NAME ?? "userId-createdAt-index",
  jwtSecret: requireJwtSecret(process.env.JWT_SECRET),
  usersTableName: process.env.USERS_TABLE_NAME ?? "users",
  profilesTableName: process.env.PROFILES_TABLE_NAME ?? "profiles",
  bucketName: process.env.BUCKET_NAME ?? "notes-images",
  corsOrigin: process.env.CORS_ORIGIN ?? "http://localhost:3000",
  trustProxyHops: parseTrustProxyHops(process.env.TRUST_PROXY_HOPS),
};
