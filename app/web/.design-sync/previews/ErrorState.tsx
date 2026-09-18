import { ErrorState } from "tgsell-ui";

/** Reads the API's problem document when there is one: the sentence, then the code and the
 *  correlation id in mono, so a report can be traced. */
export const ProblemWithRetry = () => (
  <div className="max-w-lg rounded-[10px] border border-line bg-surface">
    <ErrorState
      error={{
        problem: {
          code: "vault_locked",
          detail: "The vault is locked, so the session files cannot be read.",
          correlation_id: "c-8f41d2",
        },
      }}
      onRetry={() => undefined}
    />
  </div>
);

/** A plain Error shows its message. */
export const PlainError = () => (
  <div className="max-w-lg rounded-[10px] border border-line bg-surface">
    <ErrorState error={new Error("Failed to fetch /api/prices: the server did not answer.")} />
  </div>
);
