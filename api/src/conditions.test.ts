import { describe, expect, it } from "vitest";
import { cancellationReasons, currentNameCondition, nameOwnerCondition, newProfileItemCondition, newUserCondition, noteCondition } from "./conditions.js";

describe("newUserCondition", () => {
  it("creates a user only if the email does not exist, without expression values", () => {
    const condition = newUserCondition();
    expect(condition).toEqual({
      ConditionExpression: "attribute_not_exists(#email)",
      ExpressionAttributeNames: { "#email": "email" },
    });
    expect(condition).not.toHaveProperty("ExpressionAttributeValues");
  });
});

describe("profile conditions", () => {
  it("claims a profile item only if it does not exist, without expression values", () => {
    const condition = newProfileItemCondition();
    expect(condition).toEqual({ ConditionExpression: "attribute_not_exists(#id)", ExpressionAttributeNames: { "#id": "id" } });
    expect(condition).not.toHaveProperty("ExpressionAttributeValues");
  });

  it("changes a name only if the stored name key is still the read one", () => {
    expect(currentNameCondition("frodo")).toEqual({
      ConditionExpression: "attribute_exists(#id) AND #nameKey = :nameKey",
      ExpressionAttributeNames: { "#id": "id", "#nameKey": "nameKey" },
      ExpressionAttributeValues: { ":nameKey": "frodo" },
    });
  });

  it("frees a name only if it belongs to the user", () => {
    expect(nameOwnerCondition("user-1")).toEqual({
      ConditionExpression: "attribute_exists(#id) AND #userId = :userId",
      ExpressionAttributeNames: { "#id": "id", "#userId": "userId" },
      ExpressionAttributeValues: { ":userId": "user-1" },
    });
  });

  it("tells failed conditions, transaction conflicts and other reasons apart and returns nothing for other errors", () => {
    const canceled = (...codes: string[]) =>
      Object.assign(new Error("x"), { name: "TransactionCanceledException", CancellationReasons: codes.map((Code) => ({ Code })) });
    expect(cancellationReasons(canceled("None", "ConditionalCheckFailed", "ConditionalCheckFailed"))).toEqual({ conditionFailed: [1, 2], conflict: false, other: false });
    expect(cancellationReasons(canceled("TransactionConflict", "None"))).toEqual({ conditionFailed: [], conflict: true, other: false });
    expect(cancellationReasons(canceled("ThrottlingError"))).toEqual({ conditionFailed: [], conflict: false, other: true });
    expect(cancellationReasons(Object.assign(new Error("x"), { name: "ConditionalCheckFailedException" }))).toBeUndefined();
    expect(cancellationReasons(Object.assign(new Error("x"), { name: "TransactionConflictException" }))).toBeUndefined();
    expect(cancellationReasons(new Error("network"))).toBeUndefined();
    expect(cancellationReasons(undefined)).toBeUndefined();
  });
});

describe("noteCondition", () => {
  it("requires the read version, the owner and an existing item", () => {
    expect(noteCondition({ userId: "user-1", expectedVersion: 3 })).toEqual({
      ConditionExpression: "attribute_exists(#id) AND #userId = :userId AND #version = :expected",
      ExpressionAttributeNames: { "#id": "id", "#userId": "userId", "#version": "version" },
      ExpressionAttributeValues: { ":userId": "user-1", ":expected": 3 },
    });
  });

  it("requires a missing version for a note saved before versions, without unused values", () => {
    const condition = noteCondition({ userId: "user-1", expectedVersion: undefined });
    expect(condition).toEqual({
      ConditionExpression: "attribute_exists(#id) AND #userId = :userId AND attribute_not_exists(#version)",
      ExpressionAttributeNames: { "#id": "id", "#userId": "userId", "#version": "version" },
      ExpressionAttributeValues: { ":userId": "user-1" },
    });
    expect(Object.keys(condition.ExpressionAttributeValues)).toEqual([":userId"]);
    expect(condition.ExpressionAttributeValues).not.toHaveProperty(":expected");
  });
});
