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
