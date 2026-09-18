import { Button, EmptyState, Icon, ICON } from "tgsell-ui";

/** An empty screen is an invitation to act: say what is missing and offer the next step. */
export const WithAction = () => (
  <div className="rounded-[10px] border border-line bg-surface">
    <EmptyState
      icon={<Icon.Imports size={18} {...ICON} />}
      title="No accounts yet"
      hint="Import a delivery folder of .session and .json pairs. Each one is dialled to prove it signs in before it can be sold."
      action={
        <Button variant="primary">
          <Icon.Imports size={13} {...ICON} />
          Import a delivery
        </Button>
      }
    />
  </div>
);

export const CompactFiltered = () => (
  <div className="rounded-[10px] border border-line bg-surface">
    <EmptyState
      compact
      icon={<Icon.Filter size={18} {...ICON} />}
      title="No accounts match these filters"
      hint="Germany, alive, best buyer TG GET."
      action={
        <Button size="sm" variant="ghost">
          Clear filters
        </Button>
      }
    />
  </div>
);
