import { Footer } from "tgsell-ui";

export const StatusStrip = () => (
  <div className="border border-line">
    <Footer
      left={
        <>
          <span className="flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-good" />
            Worker running
          </span>
          <span>5 ready to sell</span>
          <span>4 blocked</span>
        </>
      }
      right={
        <>
          <span>prices 4 min old</span>
          <span className="font-mono">v0.1.0</span>
        </>
      }
    />
  </div>
);

export const Stalled = () => (
  <div className="border border-line">
    <Footer
      left={
        <span className="flex items-center gap-1.5 text-bad">
          <span className="h-1.5 w-1.5 rounded-full bg-bad" />
          Queued, but nothing is running it
        </span>
      }
      right={<span>last claim 6 min ago</span>}
    />
  </div>
);
