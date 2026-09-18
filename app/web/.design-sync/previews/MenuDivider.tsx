import { Icon, ICON, MenuDivider, MenuItem } from "tgsell-ui";

/** A hairline between groups, with 4px of air either side. The destructive item goes last,
 *  after its own divider. */
export const BetweenGroups = () => (
  <div className="pop overflow-hidden" style={{ width: 240 }}>
    <div className="py-1">
      <MenuItem icon={<Icon.Verify size={13} {...ICON} />}>Verify now</MenuItem>
      <MenuItem icon={<Icon.Scan size={13} {...ICON} />}>Scan the chats again</MenuItem>
      <MenuDivider />
      <MenuItem icon={<Icon.Export size={13} {...ICON} />}>Export the files</MenuItem>
      <MenuDivider />
      <MenuItem icon={<Icon.Delete size={13} {...ICON} />} tone="danger">
        Delete the session
      </MenuItem>
    </div>
  </div>
);
