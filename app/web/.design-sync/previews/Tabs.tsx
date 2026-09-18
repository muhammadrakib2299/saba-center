import { useState } from "react";
import { Button, Icon, ICON, Tabs } from "tgsell-ui";

/** Counts are drawn only above zero; the active tab's count takes the accent. */
export const WithCounts = () => {
  const [tab, setTab] = useState("sellable");
  return (
    <div className="bg-surface">
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "all", label: "All", count: 2292 },
          { value: "ready", label: "Ready", count: 5 },
          { value: "sellable", label: "Active Stock", count: 14 },
          { value: "waiting", label: "2FA Waiting", count: 24 },
          { value: "sold", label: "Sold", count: 61 },
          { value: "dead", label: "Dead", count: 0 },
        ]}
      />
    </div>
  );
};

export const WithIconsAndRight = () => {
  const [tab, setTab] = useState("overview");
  return (
    <div className="bg-surface">
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "overview", label: "Overview", icon: <Icon.Info size={13} {...ICON} /> },
          { value: "files", label: "Files", icon: <Icon.Document size={13} {...ICON} /> },
          { value: "chats", label: "Chats", icon: <Icon.MessageSquare size={13} {...ICON} />, count: 3 },
          { value: "history", label: "History", icon: <Icon.History size={13} {...ICON} /> },
        ]}
        right={
          <Button size="sm" variant="soft">
            <Icon.Verify size={12} {...ICON} />
            Verify now
          </Button>
        }
      />
    </div>
  );
};
