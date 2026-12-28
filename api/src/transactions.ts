import { cancellationReasons } from "./conditions.js";
import { ProfileBusyError } from "./types.js";

// A conflict means another transaction on the same item is running right now and usually ends within milliseconds.
export const MAX_TX_TRIES = 3;
const WAIT_MS = 25;

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

// Only a conflict and nothing else is retried. A transaction lists it as TransactionConflict in its
// cancellation reasons; a single conditional write throws TransactionConflictException instead.
function isConflictOnly(error: unknown) {
  const reasons = cancellationReasons(error);
  if (reasons) return reasons.conflict && reasons.conditionFailed.length === 0 && !reasons.other;
  return (error as { name?: unknown } | null | undefined)?.name === "TransactionConflictException";
}

// Sends again after a conflict, waiting 25 ms × try, at most MAX_TX_TRIES times; then ProfileBusyError.
// A failed condition and every other error are rethrown unchanged at once.
export async function sendWithConflictRetry<I, T>(
  send: (input: I) => Promise<T>,
  input: I,
  { tries = MAX_TX_TRIES, wait = sleep }: { tries?: number; wait?: (ms: number) => Promise<void> } = {},
): Promise<T> {
  for (let retry = 0; ; retry++) {
    try {
      return await send(input);
    } catch (error) {
      if (!isConflictOnly(error)) throw error;
      if (retry >= tries) throw new ProfileBusyError();
      await wait(WAIT_MS * (retry + 1));
    }
  }
}
