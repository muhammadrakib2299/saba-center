import { Icon, ICON } from "tgsell-ui";

/** Every icon is a Lucide glyph under a *semantic* name; always spread ICON for the app's
 *  stroke. Sizes in use: 12-13 in small buttons and menus, 14 in icon buttons, 16-18 in
 *  dialog heads and empty states. */
const Tile = ({ name, children }: { name: string; children: React.ReactNode }) => (
  <div className="flex flex-col items-center gap-1.5 rounded-[7px] border border-line bg-surface px-2 py-2.5 text-ink">
    {children}
    <span className="font-mono text-2xs text-muted">{name}</span>
  </div>
);

export const Navigation = () => (
  <div className="grid grid-cols-6 gap-2">
    <Tile name="Dashboard"><Icon.Dashboard size={16} {...ICON} /></Tile>
    <Tile name="Inventory"><Icon.Inventory size={16} {...ICON} /></Tile>
    <Tile name="Prices"><Icon.Prices size={16} {...ICON} /></Tile>
    <Tile name="Sales"><Icon.Sales size={16} {...ICON} /></Tile>
    <Tile name="Buyers"><Icon.Buyers size={16} {...ICON} /></Tile>
    <Tile name="Imports"><Icon.Imports size={16} {...ICON} /></Tile>
    <Tile name="Phone"><Icon.Phone size={16} {...ICON} /></Tile>
    <Tile name="People"><Icon.People size={16} {...ICON} /></Tile>
    <Tile name="Settings"><Icon.Settings size={16} {...ICON} /></Tile>
    <Tile name="ActivityLog"><Icon.ActivityLog size={16} {...ICON} /></Tile>
    <Tile name="Vault"><Icon.Vault size={16} {...ICON} /></Tile>
    <Tile name="Help"><Icon.Help size={16} {...ICON} /></Tile>
  </div>
);

export const Actions = () => (
  <div className="grid grid-cols-6 gap-2">
    <Tile name="Refresh"><Icon.Refresh size={16} {...ICON} /></Tile>
    <Tile name="Export"><Icon.Export size={16} {...ICON} /></Tile>
    <Tile name="Download"><Icon.Download size={16} {...ICON} /></Tile>
    <Tile name="Upload"><Icon.Upload size={16} {...ICON} /></Tile>
    <Tile name="Copy"><Icon.Copy size={16} {...ICON} /></Tile>
    <Tile name="Search"><Icon.Search size={16} {...ICON} /></Tile>
    <Tile name="Filter"><Icon.Filter size={16} {...ICON} /></Tile>
    <Tile name="More"><Icon.More size={16} {...ICON} /></Tile>
    <Tile name="Delete"><Icon.Delete size={16} {...ICON} /></Tile>
    <Tile name="Plus"><Icon.Plus size={16} {...ICON} /></Tile>
    <Tile name="SellByHand"><Icon.SellByHand size={16} {...ICON} /></Tile>
    <Tile name="Verify"><Icon.Verify size={16} {...ICON} /></Tile>
  </div>
);

export const Meaning = () => (
  <div className="grid grid-cols-6 gap-2">
    <Tile name="Alert"><Icon.Alert size={16} {...ICON} className="text-warn" /></Tile>
    <Tile name="Critical"><Icon.Critical size={16} {...ICON} className="text-bad" /></Tile>
    <Tile name="Ok"><Icon.Ok size={16} {...ICON} className="text-good" /></Tile>
    <Tile name="Fail"><Icon.Fail size={16} {...ICON} className="text-bad" /></Tile>
    <Tile name="Pending"><Icon.Pending size={16} {...ICON} className="text-muted" /></Tile>
    <Tile name="Info"><Icon.Info size={16} {...ICON} className="text-accent" /></Tile>
    <Tile name="Secure"><Icon.Secure size={16} {...ICON} className="text-good" /></Tile>
    <Tile name="Insecure"><Icon.Insecure size={16} {...ICON} className="text-warn" /></Tile>
    <Tile name="Money"><Icon.Money size={16} {...ICON} /></Tile>
    <Tile name="Up"><Icon.Up size={16} {...ICON} className="text-good" /></Tile>
    <Tile name="Down"><Icon.Down size={16} {...ICON} className="text-bad" /></Tile>
    <Tile name="Clock"><Icon.Clock size={16} {...ICON} /></Tile>
  </div>
);

export const StateAndDirection = () => (
  <div className="grid grid-cols-6 gap-2">
    <Tile name="Spinner"><Icon.Spinner size={16} {...ICON} className="animate-spin" /></Tile>
    <Tile name="Check"><Icon.Check size={16} {...ICON} /></Tile>
    <Tile name="X"><Icon.X size={16} {...ICON} /></Tile>
    <Tile name="ChevronRight"><Icon.ChevronRight size={16} {...ICON} /></Tile>
    <Tile name="ChevronDown"><Icon.ChevronDown size={16} {...ICON} /></Tile>
    <Tile name="ArrowUpDown"><Icon.ArrowUpDown size={16} {...ICON} /></Tile>
    <Tile name="OpenExternal"><Icon.OpenExternal size={16} {...ICON} /></Tile>
    <Tile name="Lock"><Icon.Lock size={16} {...ICON} /></Tile>
    <Tile name="Unlock"><Icon.Unlock size={16} {...ICON} /></Tile>
    <Tile name="Bell"><Icon.Bell size={16} {...ICON} /></Tile>
    <Tile name="Sun"><Icon.Sun size={16} {...ICON} /></Tile>
    <Tile name="Moon"><Icon.Moon size={16} {...ICON} /></Tile>
  </div>
);
