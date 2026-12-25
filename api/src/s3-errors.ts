const MISSING_STATUSES = new Set([403, 404]);
const MISSING_NAMES = new Set(["NotFound", "NoSuchKey", "Forbidden", "AccessDenied"]);

// 403 counts as missing: without s3:ListBucket, S3 answers 403 for a key that does not exist.
export function isMissingObject(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const { name, $metadata } = error as { name?: unknown; $metadata?: { httpStatusCode?: unknown } };
  const status = $metadata?.httpStatusCode;
  if (typeof status === "number" && MISSING_STATUSES.has(status)) return true;
  return typeof name === "string" && MISSING_NAMES.has(name);
}

// What to log when S3 cannot say whether a file exists. A plain 404 is normal and gives undefined.
// Only the name and status: the message can contain the bucket, the key or an ARN.
export function s3Warning(error: unknown): string | undefined {
  const { name, $metadata } = (error ?? {}) as { name?: unknown; $metadata?: { httpStatusCode?: unknown } };
  const status = $metadata?.httpStatusCode;
  if (status === 404 || name === "NotFound" || name === "NoSuchKey") return undefined;
  return `S3 could not check an uploaded image: ${describeError(error)}`;
}

// Never the message: it can contain the bucket, an ARN or a link.
export function describeError(error: unknown): string {
  const { name, $metadata } = (error ?? {}) as { name?: unknown; $metadata?: { httpStatusCode?: unknown } };
  const status = $metadata?.httpStatusCode;
  return `${typeof name === "string" ? name : "unknown error"}, status ${typeof status === "number" ? status : "none"}`;
}
