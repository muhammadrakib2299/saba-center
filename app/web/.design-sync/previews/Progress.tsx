import { Progress } from "tgsell-ui";

/** A flat bar. The number beside it is the fact; the bar is the proportion. */
export const WithLabels = () => (
  <div className="flex max-w-md flex-col gap-3 rounded-[10px] border border-line bg-surface p-3 text-sm text-muted">
    <div>
      <div className="mb-1 flex justify-between">
        <span>Run to TG GET</span>
        <span className="font-mono tabular-nums text-ink">12 / 20</span>
      </div>
      <Progress value={12} max={20} />
    </div>
    <div>
      <div className="mb-1 flex justify-between">
        <span>Verified by the buyer</span>
        <span className="font-mono tabular-nums text-ink">983 / 991</span>
      </div>
      <Progress value={983} max={991} tone="good" />
    </div>
    <div>
      <div className="mb-1 flex justify-between">
        <span>TG GET balance limit</span>
        <span className="font-mono tabular-nums text-ink">$18.60 / $20.00</span>
      </div>
      <Progress value={1860} max={2000} tone="warn" />
    </div>
    <div>
      <div className="mb-1 flex justify-between">
        <span>Import #28, refused by Telegram</span>
        <span className="font-mono tabular-nums text-ink">36 / 43</span>
      </div>
      <Progress value={36} max={43} tone="bad" />
    </div>
  </div>
);
