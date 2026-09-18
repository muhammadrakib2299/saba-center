import { Button, Icon, ICON } from "tgsell-ui";

export const Variants = () => (
  <div className="flex flex-wrap items-center gap-2">
    <Button variant="primary">Sell selected</Button>
    <Button>Export CSV</Button>
    <Button variant="soft">Verify now</Button>
    <Button variant="subtle">Set aside</Button>
    <Button variant="ghost">Cancel</Button>
    <Button variant="danger">Sign out of Telegram</Button>
    <Button variant="link">Open the run</Button>
  </div>
);

export const Sizes = () => (
  <div className="flex flex-wrap items-center gap-2">
    <Button size="sm">
      <Icon.Refresh size={12} {...ICON} />
      Refresh
    </Button>
    <Button size="md">
      <Icon.Refresh size={13} {...ICON} />
      Refresh
    </Button>
    <Button size="lg" variant="primary">
      <Icon.Sell size={14} {...ICON} />
      Start the run
    </Button>
  </div>
);

export const WithIcons = () => (
  <div className="flex flex-wrap items-center gap-2">
    <Button variant="primary">
      <Icon.Imports size={13} {...ICON} />
      Import a delivery
    </Button>
    <Button>
      <Icon.Export size={13} {...ICON} />
      Export
    </Button>
    <Button variant="soft">
      <Icon.SellByHand size={13} {...ICON} />
      Sell by hand
    </Button>
    <Button variant="ghost">
      <Icon.Filter size={13} {...ICON} />
      Filters
    </Button>
  </div>
);

export const States = () => (
  <div className="flex flex-wrap items-center gap-2">
    <Button variant="primary" loading>
      Selling 12 accounts
    </Button>
    <Button loading>Checking exits</Button>
    <Button variant="primary" disabled>
      Sell selected
    </Button>
    <Button variant="danger" disabled>
      Delete the session
    </Button>
  </div>
);
