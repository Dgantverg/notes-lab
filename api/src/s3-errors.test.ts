import { describe, expect, it } from "vitest";
import { isMissingObject, s3Warning } from "./s3-errors.js";

const s3Error = (name: string, httpStatusCode?: number) =>
  Object.assign(new Error(`${name}: arn:aws:s3:::internal-bucket`), { name, $metadata: { httpStatusCode } });

describe("isMissingObject", () => {
  it("treats 403 and 404 answers as a missing file", () => {
    expect(isMissingObject(s3Error("NotFound", 404))).toBe(true);
    expect(isMissingObject(s3Error("Forbidden", 403))).toBe(true);
    expect(isMissingObject(s3Error("UnknownError", 404))).toBe(true);
    expect(isMissingObject(s3Error("UnknownError", 403))).toBe(true);
    expect(isMissingObject(s3Error("NoSuchKey"))).toBe(true);
    expect(isMissingObject(s3Error("AccessDenied"))).toBe(true);
  });

  it("does not treat other S3 errors as a missing file", () => {
    expect(isMissingObject(s3Error("InternalError", 500))).toBe(false);
    expect(isMissingObject(s3Error("ServiceUnavailable", 503))).toBe(false);
    expect(isMissingObject(s3Error("SlowDown", 503))).toBe(false);
    expect(isMissingObject(s3Error("BadRequest", 400))).toBe(false);
    expect(isMissingObject(new Error("socket hang up"))).toBe(false);
    expect(isMissingObject(Object.assign(new Error("timeout"), { name: "TimeoutError" }))).toBe(false);
    expect(isMissingObject(undefined)).toBe(false);
    expect(isMissingObject(null)).toBe(false);
    expect(isMissingObject("NotFound")).toBe(false);
  });
});

describe("s3Warning", () => {
  it("names the error and status but never the message", () => {
    expect(s3Warning(s3Error("Forbidden", 403))).toBe("S3 could not check an uploaded image: Forbidden, status 403");
    expect(s3Warning(s3Error("InternalError", 500))).toBe("S3 could not check an uploaded image: InternalError, status 500");
    expect(s3Warning(Object.assign(new Error("connect ECONNREFUSED internal-host"), { name: "TimeoutError" }))).toBe(
      "S3 could not check an uploaded image: TimeoutError, status none",
    );
    expect(s3Warning(undefined)).toBe("S3 could not check an uploaded image: unknown error, status none");
  });

  it("logs nothing for a file that is simply missing", () => {
    expect(s3Warning(s3Error("NotFound", 404))).toBeUndefined();
    expect(s3Warning(s3Error("NoSuchKey"))).toBeUndefined();
  });
});
