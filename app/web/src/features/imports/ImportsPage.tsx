/**
 * Imports — take delivery, and know exactly what arrived.
 *
 * Three moments, in order, and the page is laid out as those three:
 *
 * 1. **Pre-scan.** The folder is read before anything is copied: numbers already held, half
 *    pairs, sidecars too thin to dial, and the exits dialled with a real SOCKS5 handshake
 *    (a sample of them past forty-eight). The answer to "what will this do?" costs no disk
 *    (**B1**, **B20**), and it says how far it is while a large folder is read (**D264**).
 * 2. **Import.** Each pair on its own transaction, several in hand at once; duplicates are a
 *    normal outcome, never an error. Nothing in the source folder is modified.
 * 3. **Health scan.** Every new account is dialled to prove it still signs in, and its exit is
 *    checked. This is the half that decides what can actually be sold — copying files is not
 *    taking delivery, and custody is not admission (**D41**).
 *
 * Several folders are taken as a queue (**D264**): the folder box takes one path a line, each
 * folder is its own import, and `ImportQueue` under the wizard draws them in the order they
 * will be taken.
 *
 * This file composes. The stage machine lives in `useImportRun`, the words in `vocabulary`,
 * and each moment in its own component — the previous single file had grown to four screens
 * of unrelated concerns sharing one `useState` block.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Segmented,
} from "../../components/ui";
import { DeliveriesHistory } from "./DeliveriesHistory";
import { waitingCount } from "./deliveryWords";
import { HeldAsidePanel } from "./HeldAside";
import { ImportHistory } from "./ImportHistory";
import { ImportQueue } from "./ImportQueue";
import { ImportReportModal } from "./ImportReportModal";
import { ImportWizard } from "./ImportWizard";
import { IncomingDeliveriesCard } from "./IncomingDeliveriesCard";
import { scanPollMs } from "./runFollow";
import { useImportRun } from "./useImportRun";
import { problemDetail } from "./vocabulary";

export function ImportsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const run = useImportRun();
  /** Where the active table draws its view menu. Both tables share one tab bar, so the button
   *  belongs up there beside the tab names rather than in a 44px strip of its own underneath —
   *  which on History, with nothing else left in it, was a whole row for one control. */
  const [tabBarControls, setTabBarControls] = useState<HTMLElement | null>(null);
  /** The lists panel shows the imports or every delivery that came in (D215). */
  const [list, setList] = useState<"imports" | "deliveries">("imports");
  // The card's own list, read for the tab's badge: what is still waiting for somebody.
  const waiting = useQuery({
    queryKey: ["incoming-deliveries"],
    queryFn: () => api.incomingDeliveries("pending"),
    refetchInterval: 15_000,
  });

  const rows = useMemo(() => run.imports.data ?? [], [run.imports.data]);
  /* The report dialog can be showing any import, not only the run on the wizard — a history
     row opens the same dialog — so its health scan is a query of its own. */
  const modalId = run.modalReport?.import_id ?? null;
  const modalScan = useQuery({
    queryKey: ["import-scan", modalId],
    queryFn: () => api.importScan(modalId as number),
    enabled: modalId !== null,
    refetchInterval: (query) => (query.state.data?.done ? false : scanPollMs(query.state.data?.total ?? 0)),
  });
  const modalRescan = useMutation({
    mutationFn: () => api.importRescan(modalId as number),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["import-scan", modalId] });
      toast.success("Scan queued", `${result.verify_queued} account(s) will be dialled again.`);
    },
    onError: (error) => toast.error("Could not queue that scan", problemDetail(error)),
  });

  const openAccounts = (importId: number) => navigate(`/inventory?import=${importId}`);
  /** Where a refused number lives: Inventory's **Dead** tab, as a row, with its country and
   *  Telegram's own verdict in the note. It used to be a tab on *this* page listing the two
   *  files each rejection left behind, then a *Refused* tab of its own on Inventory — and since
   *  **D69** it is simply an account that has been set aside, in the same bucket as the ones the
   *  operator sets aside by hand, because "Telegram holds no authorisation" and "dead" are one
   *  fact and were two screens. */
  const openRefused = () => navigate("/inventory?disposition=dead");
  /** Where a number the scan found a cloud password on now is (D84): parked, reset queued. */
  const openTwofaWaiting = () => navigate("/inventory?twofa_waiting=true");
  /** The cloud-password-wall sessions (§240): in 2FA Waiting (todo.md §3), marked *never signed
   *  in* — no reset is possible from inside the app, so unrecoverable here. */
  const openWall = () => navigate("/inventory?twofa_wall=true");

  return (
    <Page>
      <PageHeader
        title="Imports"
      />

      <PageFill flush className="scroll-area flex flex-1 flex-col gap-3 p-3 sm:gap-4 sm:p-4">
        <div className="flex min-h-0 flex-1 flex-col gap-3 sm:gap-4">
          {/* Incoming WiFi/API Deliveries waiting for acceptance */}
          <IncomingDeliveriesCard
            onAccepted={(taskId, sourcePath) => {
              // A run already on screen keeps the wizard; this one queues behind it and shows
              // in the history like any other.
              if (!run.taskLive) run.track(taskId, sourcePath);
            }}
          />

          {/* ------------------------------------------------------------ wizard
              Bounded and scrolling inside itself: the review table and the health scan can
              both grow past a laptop screen, and the history below must not be pushed off
              the bottom to make room for them. */}
          <Panel
            title="Take delivery"
            icon={<Icon.Imports size={13} {...ICON} />}
            hint={
              run.stage === "source" ? "see what a folder holds before you take it" : undefined
            }
            tourId="import-form"
            bodyClassName="p-0"
            className="shrink-0"
            actions={
              run.stage !== "source" && (
                <Button size="sm" variant="ghost" onClick={run.reset}>
                  <Icon.Reset {...ICON} />
                  Start over
                </Button>
              )
            }
          >
            <div className="scroll-area max-h-[min(56vh,620px)]">
              <ImportWizard
                run={run}
                onOpenAccounts={openAccounts}
                onOpenRefused={openRefused}
                onOpenTwofaWaiting={openTwofaWaiting}
                onOpenWall={openWall}
              />
            </div>
          </Panel>

          {/* Every import in flight, in the order it will be taken (D264). */}
          <ImportQueue run={run} />

          {/* Where the bell's "files that could not become accounts" sends you. */}
          <HeldAsidePanel query={run.quarantine} />

          {/* ----------------------------------------------------------- the lists */}
          {/* A floor of eight rows, and the table actually fills it.
              `fill` puts `scroll-area` on the panel body, and a `flex-1` child of a body that
              is not itself a flex column sizes to its *content* — so the table was as tall as
              its rows (three of them), the panel's spare height sat empty beneath it, and a
              long list scrolled on the panel body rather than inside the table. The body is a
              flex column now: the tab bar takes its 37px, the table takes the rest, and the
              scrollbar belongs to the table.
              8 rows × 42px + a 38px header + a 31px totals row + a 44px bar + the 37px tabs. */}
          <Panel
            title={list === "imports" ? "History" : "Deliveries"}
            icon={list === "imports" ? <Icon.History size={13} {...ICON} /> : <Icon.Upload size={13} {...ICON} />}
            meta={list === "imports" && rows.length ? String(rows.length) : undefined}
            actions={
              <span className="flex items-center gap-1.5">
                <Segmented
                  size="sm"
                  ariaLabel="Which list"
                  value={list}
                  onChange={setList}
                  options={[
                    { value: "imports", label: "Imports", title: "Every import run, newest first" },
                    {
                      value: "deliveries",
                      label: "Deliveries",
                      title: "Every delivery sent in, who sent it and what became of it",
                      count: waiting.data ? waitingCount(waiting.data) || undefined : undefined,
                    },
                  ]}
                />
                {list === "imports" && <span ref={setTabBarControls} className="flex items-center gap-1.5" />}
              </span>
            }
            bodyClassName="flex min-h-0 flex-col p-0"
            className="min-h-[490px] flex-1"
          >
            <div className="min-h-0 flex-1">
              {list === "imports" ? (
                <ImportHistory
                  query={run.imports}
                  onOpenReport={run.showReport}
                  activeImportId={run.importId ?? run.finished}
                  controlsPortal={tabBarControls}
                />
              ) : (
                <DeliveriesHistory />
              )}
            </div>
          </Panel>
        </div>
      </PageFill>

      {run.modalReport && (
        <ImportReportModal
          report={run.modalReport}
          scan={modalScan}
          onClose={run.closeReport}
          onRescan={() => modalRescan.mutate()}
          rescanPending={modalRescan.isPending}
          onOpenAccounts={() => openAccounts(run.modalReport!.import_id)}
          onOpenRefused={openRefused}
          onOpenTwofaWaiting={openTwofaWaiting}
          onOpenWall={openWall}
        />
      )}
    </Page>
  );
}
