import { Panel, SkeletonChart } from "tgsell-ui";

export const InAPanel = () => (
  <div className="bg-app p-3">
    <Panel title="Sales per day" hint="last 14 days">
      <SkeletonChart height={140} />
    </Panel>
  </div>
);
