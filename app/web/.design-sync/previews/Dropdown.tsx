import { useEffect, useRef } from "react";
import { Dropdown, Icon, ICON, IconButton, MenuDivider, MenuItem, MenuLabel } from "tgsell-ui";

/** Opens its trigger once on mount, so the preview can show the menu. A screen never needs
 *  this: the trigger's own click opens it. */
function OpenedForThePreview({ children }: { children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.querySelector("button")?.click();
  }, []);
  return <div ref={box}>{children}</div>;
}

const RowMenu = () => (
  <Dropdown
    width={230}
    trigger={({ open, toggle }) => (
      <IconButton size="sm" label="More" active={open} onClick={toggle}>
        <Icon.More size={14} {...ICON} />
      </IconButton>
    )}
  >
    {(close) => (
      <div className="py-1">
        <MenuLabel>Sell it</MenuLabel>
        <MenuItem icon={<Icon.Otp size={13} {...ICON} />} onClick={close}>
          Get the login code
        </MenuItem>
        <MenuDivider />
        <MenuLabel>Check it</MenuLabel>
        <MenuItem icon={<Icon.LogOut size={13} {...ICON} />} onClick={close}>
          Sign other devices out
        </MenuItem>
        <MenuItem icon={<Icon.Link size={13} {...ICON} />} onClick={close}>
          Change proxy…
        </MenuItem>
        <MenuDivider />
        <MenuItem icon={<Icon.Blocked size={13} {...ICON} />} tone="danger" onClick={close}>
          Frozen or banned
        </MenuItem>
      </div>
    )}
  </Dropdown>
);

/** A row's `…` menu, open. It is portalled to <body> and flips or clamps to stay on screen. */
export const Open = () => (
  <div className="flex items-center justify-between rounded-[7px] border border-line bg-surface px-3 py-2">
    <span className="font-mono text-sm text-ink">+998 90 ••• •• 02</span>
    <OpenedForThePreview>
      <RowMenu />
    </OpenedForThePreview>
  </div>
);

export const Closed = () => (
  <div className="flex items-center justify-between rounded-[7px] border border-line bg-surface px-3 py-2">
    <span className="font-mono text-sm text-ink">+998 90 ••• •• 02</span>
    <RowMenu />
  </div>
);
