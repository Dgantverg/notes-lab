import { GetObjectCommand, PutObjectCommand, S3Client } from "@aws-sdk/client-s3";
import type { S3Event } from "aws-lambda";
import sharp from "sharp";

const s3 = new S3Client({
  region: process.env.AWS_REGION ?? "us-east-1",
  endpoint: process.env.AWS_ENDPOINT_URL,
  forcePathStyle: Boolean(process.env.AWS_ENDPOINT_URL),
  ...(process.env.AWS_ENDPOINT_URL
    ? { credentials: { accessKeyId: "test", secretAccessKey: "test" } }
    : {}),
});

const thumbnailPrefix = process.env.THUMBNAIL_PREFIX ?? "thumbnails/";

export async function handler(event: S3Event) {
  await Promise.all(event.Records.map(async (record) => {
    const bucket = record.s3.bucket.name;
    const sourceKey = decodeURIComponent(record.s3.object.key.replace(/\+/g, " "));
    if (!sourceKey.startsWith("images/")) return;

    const source = await s3.send(new GetObjectCommand({ Bucket: bucket, Key: sourceKey }));
    if (!source.Body) throw new Error(`S3 object has no body: ${sourceKey}`);
    const bytes = await source.Body.transformToByteArray();
    const thumbnail = await sharp(bytes).resize({ width: 320, height: 320, fit: "inside", withoutEnlargement: true }).jpeg({ quality: 82 }).toBuffer();
    const fileName = sourceKey.slice("images/".length).replace(/\.[^.]+$/, ".jpg");
    const thumbnailKey = `${thumbnailPrefix}${fileName}`;

    await s3.send(new PutObjectCommand({
      Bucket: bucket,
      Key: thumbnailKey,
      Body: thumbnail,
      ContentType: "image/jpeg",
      Metadata: { sourceKey },
    }));
  }));

  return { processed: event.Records.length };
}
