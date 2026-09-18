import { Icon, ICON, IconButton } from "tgsell-ui";

const Strip = ({ children }: { children: React.ReactNode }) => (
  <div className="inline-flex items-center gap-1 rounded-[6px] border border-line bg-surface p-1">{children}</div>
);

export const Toolbar = () => (
  <Strip>
    <IconButton label="Refresh">
      <Icon.Refresh size={14} {...ICON} />
    </IconButton>
    <IconButton label="Export">
      <Icon.Export size={14} {...ICON} />
    </IconButton>
    <IconButton label="Columns">
      <Icon.Columns size={14} {...ICON} />
    </IconButton>
    <IconButton label="Pinned to the left" active>
      <Icon.Pin size={14} {...ICON} />
    </IconButton>
    <IconButton label="More">
      <Icon.More size={14} {...ICON} />
    </IconButton>
  </Strip>
);

/** Set the colour with `tone`, never a text-* class. `danger` is muted until hovered. */
export const Tones = () => (
  <Strip>
    <IconButton label="Verified" tone="good">
      <Icon.Ok size={14} {...ICON} />
    </IconButton>
    <IconButton label="Waiting on the buyer" tone="warn">
      <Icon.Clock size={14} {...ICON} />
    </IconButton>
    <IconButton label="Refused" tone="bad">
      <Icon.Fail size={14} {...ICON} />
    </IconButton>
    <IconButton label="Delete the note" tone="danger">
      <Icon.Delete size={14} {...ICON} />
    </IconButton>
  </Strip>
);

export const SmallAndDisabled = () => (
  <Strip>
    <IconButton size="sm" label="Copy">
      <Icon.Copy size={12} {...ICON} />
    </IconButton>
    <IconButton size="sm" label="Open in Telegram">
      <Icon.OpenExternal size={12} {...ICON} />
    </IconButton>
    <IconButton size="sm" label="Previous page" disabled>
      <Icon.ChevronLeft size={13} {...ICON} />
    </IconButton>
    <IconButton size="sm" label="Next page">
      <Icon.ChevronRight size={13} {...ICON} />
    </IconButton>
  </Strip>
);
