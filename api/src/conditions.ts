import type { WriteCondition } from "./types.js";

// DynamoDB condition for creating a user: the users table's key is email, so a second
// account with the same email fails, also when two registrations arrive at the same moment.
// No ExpressionAttributeValues: DynamoDB rejects unused values.
export function newUserCondition() {
  return {
    ConditionExpression: "attribute_not_exists(#email)",
    ExpressionAttributeNames: { "#email": "email" },
  };
}

// Profile items (user#<id>, name#<key>) are created only if they do not exist yet.
export function newProfileItemCondition() {
  return {
    ConditionExpression: "attribute_not_exists(#id)",
    ExpressionAttributeNames: { "#id": "id" },
  };
}

// A rename writes user#<id> only if its name key is still the one that was read.
export function currentNameCondition(nameKey: string) {
  return {
    ConditionExpression: "attribute_exists(#id) AND #nameKey = :nameKey",
    ExpressionAttributeNames: { "#id": "id", "#nameKey": "nameKey" },
    ExpressionAttributeValues: { ":nameKey": nameKey },
  };
}

// A rename deletes name#<old key> only if it belongs to the user.
export function nameOwnerCondition(userId: string) {
  return {
    ConditionExpression: "attribute_exists(#id) AND #userId = :userId",
    ExpressionAttributeNames: { "#id": "id", "#userId": "userId" },
    ExpressionAttributeValues: { ":userId": userId },
  };
}

export interface CancellationReasons {
  conditionFailed: number[]; // indexes of the items whose condition failed
  conflict: boolean; // another transaction was changing an item
  other: boolean; // any other reason, such as throttling or a validation error
}

// Reads why DynamoDB cancelled a transaction. undefined for any other error.
export function cancellationReasons(error: unknown): CancellationReasons | undefined {
  const e = error as { name?: unknown; CancellationReasons?: unknown } | null | undefined;
  if (e?.name !== "TransactionCanceledException") return undefined;
  const reasons = Array.isArray(e.CancellationReasons) ? (e.CancellationReasons as ({ Code?: unknown } | null | undefined)[]) : [];
  const result: CancellationReasons = { conditionFailed: [], conflict: false, other: false };
  reasons.forEach((reason, index) => {
    const code = reason?.Code;
    if (code === "ConditionalCheckFailed") result.conditionFailed.push(index);
    else if (code === "TransactionConflict") result.conflict = true;
    else if (code !== "None") result.other = true;
  });
  return result;
}

// DynamoDB condition for a NoteStore write. Pure, so it is unit-tested directly
// and the in-memory fake cannot hide a wrong expression.
export function noteCondition(c: WriteCondition) {
  const ExpressionAttributeNames = { "#id": "id", "#userId": "userId", "#version": "version" };
  if (c.expectedVersion === undefined) {
    // Legacy item: DynamoDB rejects unused expression values, so no :expected here.
    return {
      ConditionExpression: "attribute_exists(#id) AND #userId = :userId AND attribute_not_exists(#version)",
      ExpressionAttributeNames,
      ExpressionAttributeValues: { ":userId": c.userId },
    };
  }
  return {
    ConditionExpression: "attribute_exists(#id) AND #userId = :userId AND #version = :expected",
    ExpressionAttributeNames,
    ExpressionAttributeValues: { ":userId": c.userId, ":expected": c.expectedVersion },
  };
}
