import { ErrorBoundary } from "tgsell-ui";

/** Throws during render, so the boundary has something to catch. */
function BrokenChart(): React.ReactNode {
  throw new Error("Cannot read properties of undefined (reading 'points')");
}

/** The last line before a white screen: the message, the component stack and a copy button,
 *  scoped to the region that failed. */
export const CaughtRenderError = () => (
  <div style={{ height: 420 }}>
    <ErrorBoundary where="The price chart">
      <BrokenChart />
    </ErrorBoundary>
  </div>
);
