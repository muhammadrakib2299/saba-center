import { useState } from "react";
import { Button, Checkbox, Field, Icon, ICON, Popover, selectClass } from "tgsell-ui";

/** Controlled: the caller owns `open`. Closes on an outside click or Escape. */
export const FilterPanel = () => {
  const [open, setOpen] = useState(true);
  const [ready, setReady] = useState(true);
  return (
    <div style={{ minHeight: 300 }}>
      <Popover
        open={open}
        onClose={() => setOpen(false)}
        width={300}
        anchor={
          <Button size="sm" variant="soft" onClick={() => setOpen((value) => !value)}>
            <Icon.SlidersHorizontal size={12} {...ICON} />
            Filters
          </Button>
        }
      >
        <div className="flex flex-col gap-3 p-3">
          <Field label="Country">
            <select className={selectClass} defaultValue="DE">
              <option value="DE">Germany</option>
              <option value="VE">Venezuela</option>
              <option value="UZ">Uzbekistan</option>
            </select>
          </Field>
          <Field label="Health">
            <select className={selectClass} defaultValue="alive">
              <option value="alive">Alive</option>
              <option value="unknown">Unknown</option>
            </select>
          </Field>
          <Checkbox checked={ready} onChange={setReady} label="Only ready" />
          <div className="flex justify-end gap-2 border-t border-line pt-3">
            <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
              Clear
            </Button>
            <Button size="sm" variant="primary" onClick={() => setOpen(false)}>
              Apply
            </Button>
          </div>
        </div>
      </Popover>
    </div>
  );
};
