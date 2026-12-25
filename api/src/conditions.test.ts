import { describe, expect, it } from "vitest";
import { noteCondition } from "./conditions.js";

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
