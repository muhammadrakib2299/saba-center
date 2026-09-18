import { useState } from "react";
import { Checkbox } from "tgsell-ui";

/** With a short label it draws as a chip, for toolbar toggles. */
export const Chips = () => {
  const [ready, setReady] = useState(true);
  const [setAside, setSetAside] = useState(false);
  return (
    <div className="flex items-center gap-1.5">
      <Checkbox checked={ready} onChange={setReady} label="Only ready" />
      <Checkbox checked={setAside} onChange={setSetAside} label="Include set aside" />
    </div>
  );
};

/** With a description it becomes a settings line. */
export const WithDescription = () => {
  const [shared, setShared] = useState(false);
  return (
    <div className="max-w-md">
      <Checkbox
        checked={shared}
        onChange={setShared}
        label="Offer shared accounts"
        description="Numbers another operator also holds. Off by default: a buyer that sees two sellers refuses both."
      />
    </div>
  );
};

/** Bare, as the table's select column draws it: unticked, ticked, and some-of-the-page. */
export const Bare = () => (
  <div className="flex items-center gap-4 rounded-[6px] border border-line bg-surface px-3 py-2 text-sm text-muted">
    <span className="flex items-center gap-2">
      <Checkbox checked={false} onChange={() => undefined} />
      none
    </span>
    <span className="flex items-center gap-2">
      <Checkbox checked onChange={() => undefined} />
      all
    </span>
    <span className="flex items-center gap-2">
      <Checkbox checked={false} indeterminate onChange={() => undefined} />
      some
    </span>
  </div>
);
