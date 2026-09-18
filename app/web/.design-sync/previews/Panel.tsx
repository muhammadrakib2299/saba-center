import { Button, CountryCell, Icon, ICON, IconButton, Panel, Row } from "tgsell-ui";

/** Panels sit on the app's ground colour; the frame here is the page behind them. */
const Ground = ({ children }: { children: React.ReactNode }) => (
  <div className="bg-app p-3">{children}</div>
);

export const WithHeaderAndActions = () => (
  <Ground>
    <Panel
      title="Best buyer by country"
      hint="prices 4 min old"
      icon={<Icon.Prices size={14} {...ICON} />}
      actions={
        <IconButton label="Refresh prices" size="sm">
          <Icon.Refresh size={13} {...ICON} />
        </IconButton>
      }
    >
      <Row label="Germany">TG GET, $1.40</Row>
      <Row label="Venezuela">TG-LioN, $0.62</Row>
      <Row label="Uzbekistan">TG GET, $0.55</Row>
      <Row label="Fiji">no buyer</Row>
    </Panel>
  </Ground>
);

export const WithFooter = () => (
  <Ground>
    <Panel
      title="Import #29"
      hint="15 pairs found"
      footer="14 imported, 1 held back: the session file was unreadable."
    >
      <div className="flex flex-col gap-2">
        <CountryCell iso="DE" dial="+49" />
        <CountryCell iso="VE" dial="+58" />
        <CountryCell iso="UZ" dial="+998" />
      </div>
    </Panel>
  </Ground>
);

export const Loading = () => (
  <Ground>
    <Panel title="Sales this week" loading>
      <span />
    </Panel>
  </Ground>
);

export const Failed = () => (
  <Ground>
    <Panel
      title="Buyer balances"
      error={{ problem: { code: "buyer_unreachable", detail: "TG GET did not answer /balance within 20 seconds." } }}
      onRetry={() => undefined}
      actions={<Button size="sm" variant="ghost">History</Button>}
    >
      <span />
    </Panel>
  </Ground>
);
