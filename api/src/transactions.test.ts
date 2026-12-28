import { describe, expect, it, vi } from "vitest";
import { sendWithConflictRetry } from "./transactions.js";
import { ProfileBusyError } from "./types.js";

const canceled = (...codes: string[]) =>
  Object.assign(new Error("cancelled"), { name: "TransactionCanceledException", CancellationReasons: codes.map((Code) => ({ Code })) });
const singleConflict = () => Object.assign(new Error("conflict"), { name: "TransactionConflictException" });

describe("sendWithConflictRetry", () => {
  it("retries a transaction conflict up to 3 times and then reports the profile as busy", async () => {
    for (const error of [canceled("None", "TransactionConflict"), singleConflict()]) {
      const send = vi.fn().mockRejectedValue(error);
      const wait = vi.fn().mockResolvedValue(undefined);
      await expect(sendWithConflictRetry(send, "input", { wait })).rejects.toBeInstanceOf(ProfileBusyError);
      expect(send).toHaveBeenCalledTimes(4);
      expect(send).toHaveBeenCalledWith("input");
      expect(wait.mock.calls).toEqual([[25], [50], [75]]);
    }
  });

  it("succeeds when a retry after a transaction conflict goes through", async () => {
    const send = vi.fn().mockRejectedValueOnce(canceled("TransactionConflict")).mockRejectedValueOnce(singleConflict()).mockResolvedValue("ok");
    const wait = vi.fn().mockResolvedValue(undefined);
    await expect(sendWithConflictRetry(send, "input", { wait })).resolves.toBe("ok");
    expect(send).toHaveBeenCalledTimes(3);
  });

  it("does not retry a failed condition and rethrows other errors unchanged", async () => {
    const errors = [
      canceled("TransactionConflict", "ConditionalCheckFailed"),
      canceled("TransactionConflict", "ThrottlingError"),
      Object.assign(new Error("condition"), { name: "ConditionalCheckFailedException" }),
      new Error("network down"),
    ];
    for (const error of errors) {
      const send = vi.fn().mockRejectedValue(error);
      const wait = vi.fn().mockResolvedValue(undefined);
      await expect(sendWithConflictRetry(send, "input", { wait })).rejects.toBe(error);
      expect(send).toHaveBeenCalledTimes(1);
      expect(wait).not.toHaveBeenCalled();
    }
  });
});
