// Where the thumbnail Lambda stores its result. Must stay the same as in lambda/src/handler.ts.
export function thumbnailKey(imageKey: string): string {
  return `thumbnails/${imageKey.slice("images/".length).replace(/\.[^.]+$/, ".jpg")}`;
}
