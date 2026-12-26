import type { DefaultOptions } from "@tanstack/react-query";

/**
 * How every read and every write of the page behaves.
 *
 * `networkMode: "always"`: react-query holds a request back while the browser says there is no
 * network, and says nothing about it. The server is on this PC, and answers without one. With the
 * Wi-Fi off, a note typed and saved stood in a grey box, with no request and no message, until
 * the network came back. On the hosted copy the request fails instead, and that is said.
 */
export const queryDefaults: DefaultOptions = {
  queries: { staleTime: 5_000, retry: 1, refetchOnWindowFocus: true, networkMode: "always" },
  mutations: { networkMode: "always" },
};
