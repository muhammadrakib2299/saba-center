import { Button, Callout } from "tgsell-ui";

export const Tones = () => (
  <div className="flex flex-col gap-2">
    <Callout tone="info">
      Prices are read from each buyer's channel every minute and from their bots every hour.
    </Callout>
    <Callout tone="good">All 14 accounts from import #29 signed in and are ready to sell.</Callout>
    <Callout tone="warn">
      3 accounts are waiting on a 2FA reset. Telegram lets the reset finish on 21 Sept.
    </Callout>
    <Callout tone="bad">Safe mode is off. A confirmed sale will sign the account out.</Callout>
    <Callout tone="neutral">Nothing has been imported from this folder yet.</Callout>
  </div>
);

export const WithTitleAndAction = () => (
  <Callout
    tone="warn"
    title="Germany is closed for TG-LioN"
    action={
      <Button size="sm" variant="default">
        Reopen
      </Button>
    }
  >
    You shut it on 15 Sept. The price sync keeps reading it but will not offer numbers there
    until you reopen it.
  </Callout>
);

export const Compact = () => (
  <div className="flex flex-col gap-2">
    <Callout tone="info" compact>
      The login code never appears on screen.
    </Callout>
    <Callout tone="bad" compact>
      Someone else is still signed in to this number.
    </Callout>
  </div>
);
