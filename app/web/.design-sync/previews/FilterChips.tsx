import { useState } from "react";
import { Button, FilterChips, Icon, ICON } from "tgsell-ui";

const APPLIED = [
  { key: "country", label: "Country", value: "Germany" },
  { key: "health", label: "Health", value: "alive" },
  { key: "buyer", label: "Best buyer", value: "TG GET, TG-LioN" },
];

/** What the table is filtered by right now; "Clear all" appears from two chips on. */
export const Applied = () => {
  const [applied, setApplied] = useState(APPLIED);
  return (
    <FilterChips
      chips={applied.map((chip) => ({
        ...chip,
        onRemove: () => setApplied((current) => current.filter((entry) => entry.key !== chip.key)),
      }))}
      onClear={() => setApplied([])}
    >
      <Button size="sm" variant="ghost">
        <Icon.Plus size={12} {...ICON} />
        Add filter
      </Button>
    </FilterChips>
  );
};

export const OneChip = () => (
  <FilterChips
    chips={[{ key: "state", label: "", value: "2FA Waiting", onRemove: () => undefined }]}
    onClear={() => undefined}
  />
);
