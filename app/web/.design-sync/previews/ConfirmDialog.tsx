import { ConfirmDialog } from "tgsell-ui";

/** For an irreversible act, `phrase` must be typed before the button enables. */
export const TypeToConfirm = () => (
  <ConfirmDialog
    tone="danger"
    title="Sell 12 accounts to TG GET?"
    body={
      <>
        Each account is offered, handed over, and then signed out of this app. A signed-out
        account cannot be taken back.
      </>
    }
    phrase="TG GET"
    confirmLabel="Sell and sign out"
    onConfirm={() => undefined}
    onCancel={() => undefined}
  />
);

export const Plain = () => (
  <ConfirmDialog
    title="Reopen Germany for TG-LioN?"
    body="The next price sync may offer German numbers to this buyer again."
    confirmLabel="Reopen"
    onConfirm={() => undefined}
    onCancel={() => undefined}
  />
);
