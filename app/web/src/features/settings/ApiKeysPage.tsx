/**
 * API keys — a page of its own since 2026-11-19 (it was a tab of App settings).
 *
 * The owner: "separate this page, because of maximum times we need to use API's to real time
 * connect the desktop app". A key is how another program comes in: a partner's importer, a
 * price feed, and the desktop app that keeps in step with `center.sabamobela.com`. That is
 * reached for every day, and a tab three clicks into the settings is where a thing goes that is
 * set once and left.
 *
 * The page is the tab's own content (`ApiKeys.tsx`) under a page header. What is asked of a
 * program and waits for a person (approvals) comes first, then the keys, then -- on a PC only --
 * the tunnel that gives the PC an address outside its WiFi. The copy on a server has its own
 * public address and no tunnel (`onAServer.ts`).
 */

import { Page, PageFill, PageHeader } from "../../components/ui";
import { ApiKeysTab } from "./ApiKeys";

export function ApiKeysPage() {
  return (
    <Page>
      <PageHeader title="API keys" />
      <PageFill flush className="scroll-area flex min-h-0 flex-1 flex-col p-3 sm:p-4">
        <ApiKeysTab />
      </PageFill>
    </Page>
  );
}
