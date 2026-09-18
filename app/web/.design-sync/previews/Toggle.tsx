import { useState } from "react";
import { Toggle } from "tgsell-ui";

/** A setting that saves itself the moment it is thrown. */
export const SettingsList = () => {
  const [safe, setSafe] = useState(true);
  const [live, setLive] = useState(false);
  return (
    <div className="max-w-md rounded-[10px] border border-line bg-surface px-3">
      <div className="flex items-center justify-between gap-4 border-b border-line py-2.5">
        <div>
          <p className="text-base font-medium text-ink">Safe mode</p>
          <p className="text-sm text-muted">While it is on, no account can be signed out.</p>
        </div>
        <Toggle label="Safe mode" checked={safe} onChange={setSafe} />
      </div>
      <div className="flex items-center justify-between gap-4 py-2.5">
        <div>
          <p className="text-base font-medium text-ink">Live runs for TG GET</p>
          <p className="text-sm text-muted">Off: runs to this buyer stop before the hand-over.</p>
        </div>
        <Toggle label="Live runs for TG GET" checked={live} onChange={setLive} />
      </div>
    </div>
  );
};

/** On, off, saving (shows the value it is moving to), locked, and the small size. */
export const States = () => (
  <div className="flex items-center gap-4">
    <Toggle label="On" checked onChange={() => undefined} />
    <Toggle label="Off" checked={false} onChange={() => undefined} />
    <Toggle label="Saving" checked pending onChange={() => undefined} />
    <Toggle label="Locked" checked={false} disabled onChange={() => undefined} />
    <Toggle label="Small" size="sm" checked onChange={() => undefined} />
    <Toggle label="Small, off" size="sm" checked={false} onChange={() => undefined} />
  </div>
);
