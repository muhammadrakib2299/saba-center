import { Button, Callout, Icon, ICON, Modal, Progress, Row } from "tgsell-ui";

export const ImportReport = () => (
  <Modal
    title="Import #29"
    subtitle="D:\Deliveries\2026-09-18, 15 pairs found"
    icon={<Icon.Imports size={16} {...ICON} />}
    onClose={() => undefined}
    footer={
      <>
        <Button onClick={() => undefined}>Close</Button>
        <Button variant="primary" onClick={() => undefined}>
          Open Inventory
        </Button>
      </>
    }
  >
    <Row label="Imported">14</Row>
    <Row label="Held back">1, the session file was unreadable</Row>
    <Row label="Ready to sell">12</Row>
    <Row label="Waiting on 2FA">2</Row>
    <Callout tone="info" compact className="mt-3">
      Every imported account was dialled once to prove it still signs in.
    </Callout>
  </Modal>
);

/** `head` stays put while the body scrolls; `onMinimize` says a watching dialog can be put away. */
export const RunConsole = () => (
  <Modal
    width="lg"
    title="Run to TG GET"
    subtitle="Germany, 20 accounts, through +998 90 ••• •• 02"
    icon={<Icon.Sell size={16} {...ICON} />}
    onClose={() => undefined}
    onMinimize={() => undefined}
    head={
      <div className="flex items-center gap-3 text-sm text-muted">
        <Progress value={12} max={20} className="flex-1" />
        <span className="font-mono tabular-nums">12 / 20 back</span>
      </div>
    }
    footer={
      <Button variant="default" onClick={() => undefined}>
        Stop after this account
      </Button>
    }
  >
    <Row label="Now">+49 151 •••• 1234, the buyer asks for the code, 0:42</Row>
    <Row label="Booked">11 accounts, $15.40 quoted</Row>
    <Row label="Failed">1, the number is already registered with this buyer</Row>
  </Modal>
);

export const Destructive = () => (
  <Modal
    width="sm"
    tone="danger"
    title="Delete this session?"
    icon={<Icon.Alert size={16} {...ICON} />}
    onClose={() => undefined}
    footer={
      <>
        <Button onClick={() => undefined}>Keep it</Button>
        <Button variant="danger" onClick={() => undefined}>
          Delete the session
        </Button>
      </>
    }
  >
    <p className="text-base leading-relaxed text-ink">
      The .session file and its sidecar are removed from the vault. The account cannot be sold
      afterwards.
    </p>
  </Modal>
);
