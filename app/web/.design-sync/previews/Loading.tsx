import { Loading } from "tgsell-ui";

export const InAPanel = () => (
  <div className="max-w-md rounded-[10px] border border-line bg-surface">
    <Loading label="Reading buyer prices" />
  </div>
);

/** `pad` is in 4px steps above and below. */
export const Tight = () => (
  <div className="max-w-md rounded-[10px] border border-line bg-surface">
    <Loading label="Loading" pad={3} />
  </div>
);
