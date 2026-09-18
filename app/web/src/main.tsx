import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { MutationCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { App } from "./App";
import { reportMutationError } from "./components/mutationErrors";
import "./styles.css";

// Server state is cached and refetched; the UI never treats it as truth it owns.
//
// **No write fails silently.** `defaultOptions.queries` was the whole of this, so a mutation
// that declared only `onSuccess` — and several do — swallowed its rejection: the button
// re-enabled, nothing was invalidated, and the operator had every reason to think it had
// worked. On the Prices page that meant believing a country was shut for a buyer while the
// next run sent numbers to it. The cache-level handler is the floor under all of them; a
// mutation that wants its own words still says them in place.
const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 5_000, retry: 1, refetchOnWindowFocus: true },
  },
  mutationCache: new MutationCache({
    onError: (error, _variables, _context, mutation) => {
      // A mutation that handles its own failure is left to it: two messages about one
      // click is its own kind of noise.
      if (mutation.options.onError) return;
      reportMutationError(error);
    },
  }),
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
