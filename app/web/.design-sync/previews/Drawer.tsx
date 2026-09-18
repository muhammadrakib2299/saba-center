import { Button, Callout, CopyButton, CountryCell, Drawer, Icon, ICON, Pill, Row } from "tgsell-ui";

/** Detail opens in a drawer over the list, so the list's filters and scroll survive. */
export const AccountDetail = () => (
  <Drawer
    title="+998 90 ••• •• 02"
    subtitle="Imported 18 Sept, from import #29"
    icon={<Icon.Phone size={16} {...ICON} />}
    header={<CopyButton value="+998905550102" label="Copy the full number" />}
    onClose={() => undefined}
    footer={
      <>
        <Button variant="soft" onClick={() => undefined}>
          <Icon.Verify size={13} {...ICON} />
          Verify now
        </Button>
        <Button variant="primary" onClick={() => undefined}>
          <Icon.SellByHand size={13} {...ICON} />
          Sell by hand
        </Button>
      </>
    }
  >
    <div className="mb-3 flex items-center gap-1.5">
      <Pill value="sellable" />
      <Pill kind="liveness" value="alive" />
    </div>
    <Row label="Country">
      <CountryCell iso="UZ" dial="+998" />
    </Row>
    <Row label="Best buyer">TG GET, $0.55</Row>
    <Row label="Registered">12 Sept, adopted</Row>
    <Row label="Cloud password">none</Row>
    <Row label="Note">rebought from the same batch</Row>
    <Callout tone="good" compact className="mt-3">
      Ready to sell. No one else is signed in.
    </Callout>
  </Drawer>
);
