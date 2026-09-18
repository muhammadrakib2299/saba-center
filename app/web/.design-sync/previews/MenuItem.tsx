import { Icon, ICON, Kbd, MenuDivider, MenuItem, MenuLabel } from "tgsell-ui";

/** Menu contents are drawn inside a Dropdown or Popover; here they sit in the same `pop`
 *  surface the Dropdown draws, so the items can be read on their own. */
const Surface = ({ children }: { children: React.ReactNode }) => (
  <div className="pop overflow-hidden" style={{ width: 240 }}>
    <div className="py-1">{children}</div>
  </div>
);

export const States = () => (
  <Surface>
    <MenuItem icon={<Icon.Otp size={13} {...ICON} />}>Get the login code</MenuItem>
    <MenuItem icon={<Icon.Copy size={13} {...ICON} />} right={<Kbd>C</Kbd>}>
      Copy the number
    </MenuItem>
    <MenuItem icon={<Icon.Pin size={13} {...ICON} />} active>
      Pinned to the top
    </MenuItem>
    <MenuItem
      icon={<Icon.LogOut size={13} {...ICON} />}
      disabled
      title="Telegram lets this session sign the others out after 24 hours"
    >
      Sign other devices out
    </MenuItem>
    <MenuDivider />
    <MenuItem icon={<Icon.Delete size={13} {...ICON} />} tone="danger">
      Move to Dead
    </MenuItem>
  </Surface>
);

/** The Inventory row menu: grouped by the question each item answers. */
export const RowMenu = () => (
  <Surface>
    <MenuLabel>Sell it</MenuLabel>
    <MenuItem icon={<Icon.Otp size={13} {...ICON} />}>Get the login code</MenuItem>
    <MenuDivider />
    <MenuLabel>Check it</MenuLabel>
    <MenuItem icon={<Icon.LogOut size={13} {...ICON} />}>Sign other devices out</MenuItem>
    <MenuItem icon={<Icon.Link size={13} {...ICON} />}>Change proxy…</MenuItem>
    <MenuDivider />
    <MenuLabel>Set it aside</MenuLabel>
    <MenuItem icon={<Icon.Pending size={13} {...ICON} />}>Waiting</MenuItem>
    <MenuItem icon={<Icon.Blocked size={13} {...ICON} />} tone="danger">
      Frozen or banned
    </MenuItem>
  </Surface>
);
