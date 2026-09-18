import { Icon, ICON, MenuDivider, MenuItem, MenuLabel } from "tgsell-ui";

/** A heading over a group of menu items: small capitals in the faint ink. */
export const Groups = () => (
  <div className="pop overflow-hidden" style={{ width: 240 }}>
    <div className="py-1">
      <MenuLabel>Theme</MenuLabel>
      <MenuItem icon={<Icon.Sun size={13} {...ICON} />}>Light</MenuItem>
      <MenuItem icon={<Icon.Moon size={13} {...ICON} />}>Dark</MenuItem>
      <MenuItem icon={<Icon.Monitor size={13} {...ICON} />} active>
        Follow Windows
      </MenuItem>
      <MenuDivider />
      <MenuLabel>Help</MenuLabel>
      <MenuItem icon={<Icon.Tour size={13} {...ICON} />}>Take the tour</MenuItem>
      <MenuItem icon={<Icon.Keyboard size={13} {...ICON} />}>Keyboard shortcuts</MenuItem>
    </div>
  </div>
);
