// Where the thumbnail Lambda stores its result. Must stay the same as in lambda/src/handler.ts.
// The Lambda's THUMBNAIL_PREFIX setting must keep its default, or thumbnails are never deleted.
export function thumbnailKey(imageKey: string): string {
  return `thumbnails/${imageKey.slice("images/".length).replace(/\.[^.]+$/, ".jpg")}`;
}
