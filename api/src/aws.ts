import { DynamoDBClient } from "@aws-sdk/client-dynamodb";
import {
  DeleteCommand,
  DynamoDBDocumentClient,
  GetCommand,
  QueryCommand,
  PutCommand,
  ScanCommand,
} from "@aws-sdk/lib-dynamodb";
import {
  DeleteObjectCommand,
  GetObjectCommand,
  HeadObjectCommand,
  ListObjectsV2Command,
  PutObjectCommand,
  S3Client,
} from "@aws-sdk/client-s3";
import { getSignedUrl } from "@aws-sdk/s3-request-presigner";
import type { CleanupStorage, NoteFiles, StoredFile } from "./cleanup.js";
import { config } from "./config.js";
import { newUserCondition, noteCondition } from "./conditions.js";
import { isMissingObject, s3Warning } from "./s3-errors.js";
import { thumbnailKey } from "./thumbnails.js";
import { EmailTakenError, VersionConflictError, type ImageStorage, type ImageType, type Note, type NoteStore, type User, type UserStore, type WriteCondition } from "./types.js";

// LocalStack accepts any credentials; real AWS uses the default provider chain
// (env vars, shared config, or the IAM role of the ECS task / Lambda).
const localOnly = config.awsEndpoint
  ? { endpoint: config.awsEndpoint, credentials: { accessKeyId: "test", secretAccessKey: "test" } }
  : {};

export class DynamoNoteStore implements NoteStore {
  private readonly doc = DynamoDBDocumentClient.from(
    new DynamoDBClient({ region: config.region, ...localOnly }),
    { marshallOptions: { removeUndefinedValues: true } },
  );

  async put(note: Note, condition?: WriteCondition): Promise<void> {
    try {
      await this.doc.send(new PutCommand({ TableName: config.tableName, Item: note, ...(condition ? noteCondition(condition) : {}) }));
    } catch (error) {
      throw asVersionConflict(error);
    }
  }

  // Strongly consistent, so the version read is the latest one written.
  async get(id: string): Promise<Note | undefined> {
    const res = await this.doc.send(new GetCommand({ TableName: config.tableName, Key: { id }, ConsistentRead: true }));
    return res.Item as Note | undefined;
  }

  // Query reads only this user's notes and uses the createdAt index order.
  async list(userId: string): Promise<Note[]> {
    const items: Note[] = [];
    let startKey: Record<string, unknown> | undefined;
    do {
      const res = await this.doc.send(
        new QueryCommand({
          TableName: config.tableName,
          IndexName: config.notesByUserIndexName,
          KeyConditionExpression: "#userId = :userId",
          ExpressionAttributeNames: { "#userId": "userId" },
          ExpressionAttributeValues: { ":userId": userId },
          ScanIndexForward: false,
          ExclusiveStartKey: startKey,
        }),
      );
      items.push(...((res.Items ?? []) as Note[]));
      startKey = res.LastEvaluatedKey;
    } while (startKey);
    return items;
  }

  async remove(id: string, condition?: WriteCondition): Promise<void> {
    try {
      await this.doc.send(new DeleteCommand({ TableName: config.tableName, Key: { id }, ...(condition ? noteCondition(condition) : {}) }));
    } catch (error) {
      throw asVersionConflict(error);
    }
  }
}

function asVersionConflict(error: unknown) {
  return (error as { name?: unknown } | null)?.name === "ConditionalCheckFailedException" ? new VersionConflictError() : error;
}

export class DynamoUserStore implements UserStore {
  private readonly doc = DynamoDBDocumentClient.from(
    new DynamoDBClient({ region: config.region, ...localOnly }),
    { marshallOptions: { removeUndefinedValues: true } },
  );

  async getByEmail(email: string): Promise<User | undefined> {
    const res = await this.doc.send(new GetCommand({ TableName: config.usersTableName, Key: { email } }));
    return res.Item as User | undefined;
  }

  async put(user: User): Promise<void> {
    try {
      await this.doc.send(new PutCommand({ TableName: config.usersTableName, Item: user, ...newUserCondition() }));
    } catch (error) {
      if ((error as { name?: unknown } | null)?.name === "ConditionalCheckFailedException") throw new EmailTakenError();
      throw error;
    }
  }
}

export class S3ImageStorage implements ImageStorage {
  // Used for real S3 calls (server -> S3).
  private readonly s3 = new S3Client({
    region: config.region,
    forcePathStyle: Boolean(config.awsEndpoint),
    requestChecksumCalculation: "WHEN_REQUIRED",
    ...localOnly,
  });
  // Used only to SIGN urls for the browser. Signing is a local computation,
  // so this client only needs the host the browser will call.
  private readonly signer = new S3Client({
    region: config.region,
    forcePathStyle: Boolean(config.awsEndpoint),
    requestChecksumCalculation: "WHEN_REQUIRED",
    ...(config.awsEndpoint
      ? { ...localOnly, endpoint: config.publicS3Endpoint ?? config.awsEndpoint }
      : {}),
  });

  uploadUrl(key: string, contentType: ImageType): Promise<string> {
    // ContentType is part of the signature: the browser MUST send the same header.
    return getSignedUrl(
      this.signer,
      new PutObjectCommand({ Bucket: config.bucketName, Key: key, ContentType: contentType }),
      { 
        expiresIn: 300,
        signableHeaders: new Set(["content-type"]),
      },
    );
  }

  downloadUrl(key: string): Promise<string> {
    return getSignedUrl(
      this.signer,
      new GetObjectCommand({ Bucket: config.bucketName, Key: key }),
      { expiresIn: 3600 },
    );
  }

  async remove(key: string): Promise<void> {
    await this.s3.send(new DeleteObjectCommand({ Bucket: config.bucketName, Key: key }));
  }

  async removeThumbnail(imageKey: string): Promise<void> {
    await this.remove(thumbnailKey(imageKey));
  }

  async exists(key: string): Promise<boolean> {
    try {
      await this.s3.send(new HeadObjectCommand({ Bucket: config.bucketName, Key: key }));
      return true;
    } catch (error) {
      const warning = s3Warning(error);
      if (warning) console.warn(warning);
      if (isMissingObject(error)) return false;
      throw error;
    }
  }
}

// Used only by the cleanup command, never by the API.
export class AwsCleanupStorage implements CleanupStorage {
  private readonly doc = DynamoDBDocumentClient.from(new DynamoDBClient({ region: config.region, ...localOnly }));
  private readonly s3 = new S3Client({ region: config.region, forcePathStyle: Boolean(config.awsEndpoint), ...localOnly });

  async listFiles(): Promise<StoredFile[]> {
    const files: StoredFile[] = [];
    for (const Prefix of ["images/", "thumbnails/"]) {
      let ContinuationToken: string | undefined;
      do {
        const res = await this.s3.send(new ListObjectsV2Command({ Bucket: config.bucketName, Prefix, ContinuationToken }));
        for (const { Key, LastModified } of res.Contents ?? []) if (Key) files.push({ key: Key, lastModified: LastModified });
        ContinuationToken = res.NextContinuationToken;
      } while (ContinuationToken);
    }
    return files;
  }

  // Reads every page, strongly consistent: a note missing here would lose its image.
  async listNotes(): Promise<NoteFiles[]> {
    const notes: NoteFiles[] = [];
    let ExclusiveStartKey: Record<string, unknown> | undefined;
    do {
      const res = await this.doc.send(
        new ScanCommand({
          TableName: config.tableName,
          ProjectionExpression: "imageKey, pendingImageKey",
          ConsistentRead: true,
          ExclusiveStartKey,
        }),
      );
      notes.push(...((res.Items ?? []) as NoteFiles[]));
      ExclusiveStartKey = res.LastEvaluatedKey;
    } while (ExclusiveStartKey);
    return notes;
  }

  async removeFile(key: string): Promise<void> {
    await this.s3.send(new DeleteObjectCommand({ Bucket: config.bucketName, Key: key }));
  }
}
