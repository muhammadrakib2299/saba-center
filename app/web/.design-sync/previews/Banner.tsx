import { Banner, Button, Icon, ICON } from "tgsell-ui";

/** A strip across the top of the window, for a condition that changes what every other screen
 *  means. A per-screen problem belongs in a Callout instead. */
export const Tones = () => (
  <div className="flex flex-col border border-line">
    <Banner tone="bad" icon={<Icon.Alert size={13} {...ICON} />}>
      The worker stopped at 09:47. Nothing queued will run until it is back.
    </Banner>
    <Banner tone="warn" icon={<Icon.Insecure size={13} {...ICON} />}>
      Safe mode is off. A confirmed sale signs the account out.
    </Banner>
    <Banner tone="info" icon={<Icon.Info size={13} {...ICON} />}>
      A new delivery folder appeared: D:\Deliveries\2026-09-18.
    </Banner>
  </div>
);

export const WithActionAndDismiss = () => (
  <div className="border border-line">
    <Banner
      tone="warn"
      icon={<Icon.Vault size={13} {...ICON} />}
      action={
        <Button size="sm" variant="default">
          Unlock the vault
        </Button>
      }
      onDismiss={() => undefined}
    >
      The vault is locked. Imports wait until it is unlocked.
    </Banner>
  </div>
);
