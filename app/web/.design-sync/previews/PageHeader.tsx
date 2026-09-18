import { useState } from "react";
import { Button, FilterChips, Icon, ICON, IconButton, PageHeader, Segmented } from "tgsell-ui";

export const TitleAndActions = () => {
  const [range, setRange] = useState("7d");
  return (
    <div className="border border-line">
      <PageHeader
        title="Prices"
        actions={
          <>
            <Segmented
              size="sm"
              ariaLabel="Date range"
              value={range}
              onChange={setRange}
              options={[
                { value: "24h", label: "24h" },
                { value: "7d", label: "7d" },
                { value: "30d", label: "30d" },
              ]}
            />
            <Button size="sm">
              <Icon.Refresh size={12} {...ICON} />
              Sync now
            </Button>
          </>
        }
      />
    </div>
  );
};

/** The one place a subtitle is used: a breadcrumb back to the list. */
export const WithBreadcrumb = () => (
  <div className="border border-line">
    <PageHeader
      title="Telegram accounts"
      subtitle="All accounts / +998 90 ••• •• 02"
      actions={
        <IconButton label="Refresh">
          <Icon.Refresh size={14} {...ICON} />
        </IconButton>
      }
    />
  </div>
);

/** `lead` holds state reachable from anywhere on the page; `tools` is a second row. */
export const WithLeadAndTools = () => (
  <div className="border border-line">
    <PageHeader
      title="Inventory"
      lead={
        <Button size="sm" variant="soft">
          <span className="live-dot h-1.5 w-1.5 rounded-full bg-accent" />
          Live runs 2
        </Button>
      }
      actions={
        <Button size="sm" variant="primary">
          Sell selected
        </Button>
      }
      tools={
        <FilterChips
          chips={[
            { key: "country", label: "Country", value: "Germany", onRemove: () => undefined },
            { key: "buyer", label: "Best buyer", value: "TG GET", onRemove: () => undefined },
          ]}
          onClear={() => undefined}
        />
      }
    />
  </div>
);
