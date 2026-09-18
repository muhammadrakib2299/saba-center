import { Count, Icon, ICON } from "tgsell-ui";

/** A count beside the thing it counts. Above 99 it reads 99+. */
export const InANavList = () => (
  <ul className="flex max-w-xs flex-col gap-0.5 rounded-[10px] border border-line bg-surface p-1.5 text-base text-ink">
    <li className="flex items-center gap-2 rounded-[6px] px-2 py-1.5">
      <Icon.Inventory size={14} {...ICON} className="text-faint" />
      <span className="flex-1">Inventory</span>
      <Count value={14} />
    </li>
    <li className="flex items-center gap-2 rounded-[6px] px-2 py-1.5">
      <Icon.Imports size={14} {...ICON} className="text-faint" />
      <span className="flex-1">Imports</span>
      <Count value={2} tone="bad" />
    </li>
    <li className="flex items-center gap-2 rounded-[6px] px-2 py-1.5">
      <Icon.Bell size={14} {...ICON} className="text-faint" />
      <span className="flex-1">News</span>
      <Count value={128} tone="accent" />
    </li>
  </ul>
);

export const Tones = () => (
  <div className="flex items-center gap-2">
    <Count value={3} />
    <Count value={14} tone="good" />
    <Count value={24} tone="warn" />
    <Count value={2} tone="bad" />
    <Count value={7} tone="info" />
    <Count value={1} tone="accent" />
  </div>
);
