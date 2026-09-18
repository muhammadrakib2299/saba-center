import { useState } from "react";
import { Segmented } from "tgsell-ui";

export const DateRange = () => {
  const [range, setRange] = useState("7d");
  return (
    <Segmented
      ariaLabel="Date range"
      value={range}
      onChange={setRange}
      options={[
        { value: "24h", label: "24h" },
        { value: "3d", label: "3d" },
        { value: "7d", label: "7d" },
        { value: "30d", label: "30d" },
        { value: "all", label: "All" },
      ]}
    />
  );
};

export const WithCounts = () => {
  const [state, setState] = useState("waiting");
  return (
    <Segmented
      ariaLabel="Sale state"
      value={state}
      onChange={setState}
      options={[
        { value: "verified", label: "Verified", count: 983 },
        { value: "waiting", label: "Waiting", count: 6 },
        { value: "blocked", label: "Blocked", count: 2 },
        { value: "refused", label: "Refused", count: 0 },
      ]}
    />
  );
};

export const Small = () => {
  const [view, setView] = useState("table");
  return (
    <Segmented
      size="sm"
      ariaLabel="View"
      value={view}
      onChange={setView}
      options={[
        { value: "table", label: "Table", title: "Every account, one row each" },
        { value: "matrix", label: "Matrix", title: "Buyer by country" },
      ]}
    />
  );
};
