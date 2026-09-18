import { Icon, ICON, IdentityCell } from "tgsell-ui";

/** What the row is on top, what identifies it underneath, and a tone-tinted mark. */
export const Buyers = () => (
  <div className="flex max-w-sm flex-col gap-3 rounded-[10px] border border-line bg-surface p-3">
    <IdentityCell mark="TG" tone="accent" primary="TG GET" secondary="bot, prices hourly" />
    <IdentityCell mark="LN" tone="good" primary="TG-LioN" secondary="channel, prices every minute" />
    <IdentityCell mark="N1" tone="neutral" primary="NewOne" secondary="mini app, not connected" />
  </div>
);

export const WithIconMarks = () => (
  <div className="flex max-w-sm flex-col gap-3 rounded-[10px] border border-line bg-surface p-3">
    <IdentityCell
      mark={<Icon.Phone size={13} {...ICON} />}
      tone="info"
      primary="+998 90 ••• •• 02"
      secondary="speaks for 2 runs"
    />
    <IdentityCell
      mark={<Icon.Alert size={13} {...ICON} />}
      tone="warn"
      primary="+49 151 •••• 1234"
      secondary="signed out by Telegram at 09:47"
    />
  </div>
);
