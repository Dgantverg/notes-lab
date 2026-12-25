import { describe, expect, it } from "vitest";
import { thumbnailKey } from "./thumbnails.js";

describe("thumbnailKey", () => {
  it("names the thumbnail like the Lambda does", () => {
    expect(thumbnailKey("images/1.png")).toBe("thumbnails/1.jpg");
    expect(thumbnailKey("images/1-abc.jpg")).toBe("thumbnails/1-abc.jpg");
  });
});
