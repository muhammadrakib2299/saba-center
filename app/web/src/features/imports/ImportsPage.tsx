/**
 * Imports — take delivery, and know exactly what arrived.
 *
 * Three moments, in order, and the page is laid out as those three:
 *
 * 1. **Pre-scan.** The folder is read before anything is copied: numbers already held, half
 *    pairs, sidecars too thin to dial, and every distinct exit dialled with a real SOCKS5
 *    handshake. The answer to "what will this do?" costs a second and no disk (**B1**, **B20**).
 * 2. **Import.** One pair at a time, each on its own transaction; duplicates are a normal
 *    outcome, never an error. Nothing in the source folder is modified.
 * 3. **Health scan.** Every new account is dialled to prove it still signs in, and its exit is
 *    checked. This is the half that decides what can actually be sold — copying files is not
 *    taking delivery, and custody is not admission (**D41**).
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
import { Page, PageFill, PageHeader, Panel, Tabs, plural } from "../../components/ui";
import { ImportHistory, historyTotals } from "./ImportHistory";
import { ImportReportModal } from "./ImportReportModal";
import { ImportWizard } from "./ImportWizard";
import { QuarantinePanel, quarantineCount } from "./QuarantinePanel";
import { useImportRun } from "./useImportRun";
import { problemDetail } from "./vocabulary";

export function ImportsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const run = useImportRun();
  const [tab, setTab] = useState<"history" | "quarantine">("history");
  /** Where the active table draws its view menu. Both tables share one tab bar, so the button
   *  belongs up there beside the tab names rather than in a 44px strip of its own underneath —
   *  which on History, with nothing else left in it, was a whole row for one control. */
  const [tabBarControls, setTabBarControls] = useState<HTMLElement | null>(null);

  const rows = useMemo(() => run.imports.data ?? [], [run.imports.data]);
  const totals = useMemo(() => historyTotals(rows), [rows]);
  /** One grouping, one number: the tab badge, the tile and the table all count the same
   *  **numbers**, never the files — and it agrees with the rail, which asks `/health`.
   *
   *  Memoised because the page re-renders on every poll tick while a run is live, and this
   *  walks every quarantined file each time. */
  const setAside = useMemo(() => quarantineCount(run.quarantine.data), [run.quarantine.data]);

  /* The report dialog can be showing any import, not only the run on the wizard — a history
     row opens the same dialog — so its health scan is a query of its own. */
  const modalId = run.modalReport?.import_id ?? null;
  const modalScan = useQuery({
    queryKey: ["import-scan", modalId],
    queryFn: () => api.importScan(modalId as number),
    enabled: modalId !== null,
    refetchInterval: (query) => (query.state.data?.done ? false : 1500),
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
  const openQuarantine = () => setTab("quarantine");

  return (
    <Page>
      <PageHeader
        title="Imports"
        icon={<Icon.Imports size={17} {...ICON} />}
        subtitle={
          run.imports.isLoading ? (
            "Reading the history"
          ) : rows.length === 0 ? (
            "Take a folder of .session and .json pairs into stock. Your files are copied, never moved."
          ) : (
            <>
              <strong className="font-semibold text-ink">{plural(rows.length, "delivery", "deliveries")}</strong>
              {" · "}
              {totals.taken} taken in · {totals.admitted} admitted
              {setAside > 0 && <> · {setAside} set aside</>}
              {(run.health.data?.sellable ?? 0) > 0 && (
                <> · {run.health.data?.sellable} sellable now</>
              )}
              {totals.running > 0 && <> · {totals.running} running now</>}
            </>
          )
        }
      />

      <PageFill>
        <div className="flex h-full min-h-0 flex-col gap-3">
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
            rise={1}
            tourId="import-form"
            bodyClassName="p-0"
            className="shrink-0"
            actions={
              run.stage !== "source" && (
                <button
                  type="button"
                  onClick={run.reset}
                  className="press inline-flex h-[26px] items-center gap-1 rounded-[6px] px-2 text-[11.5px] text-muted hover:bg-sunken hover:text-ink"
                >
                  <Icon.Reset size={11} {...ICON} />
                  Start over
                </button>
              )
            }
          >
            <div className="scroll-area max-h-[min(56vh,620px)]">
              <ImportWizard
                run={run}
                onOpenAccounts={openAccounts}
                onOpenQuarantine={openQuarantine}
              />
            </div>
          </Panel>

          {/* ----------------------------------------------------------- the lists */}
          {/* A floor of eight rows, and the table actually fills it.
              `fill` puts `scroll-area` on the panel body, and a `flex-1` child of a body that
              is not itself a flex column sizes to its *content* — so the table was as tall as
              its rows (three of them), the panel's spare height sat empty beneath it, and a
              long list scrolled on the panel body rather than inside the table. The body is a
              flex column now: the tab bar takes its 37px, the table takes the rest, and the
              scrollbar belongs to the table.
              8 rows × 42px + a 38px header + a 31px totals row + a 44px bar + the 37px tabs. */}
          <Panel bodyClassName="flex min-h-0 flex-col p-0" rise={2} className="min-h-[490px] flex-1">
            <Tabs
              value={tab}
              onChange={setTab}
              tabs={[
                {
                  value: "history",
                  label: "History",
                  icon: <Icon.History size={13} {...ICON} />,
                  count: rows.length,
                },
                {
                  value: "quarantine",
                  // "Quarantine" is the word the database uses. What sits here is mostly
                  // accounts Telegram refused, beside a few broken or half-delivered files,
                  // so it is named for the common case.
                  label: "Dead & broken",
                  icon: <Icon.Alert size={13} {...ICON} />,
                  count: setAside,
                },
              ]}
              right={<span ref={setTabBarControls} className="flex items-center gap-1.5" />}
            />
            <div className="min-h-0 flex-1">
              {tab === "history" ? (
                <ImportHistory
                  query={run.imports}
                  onOpenReport={run.showReport}
                  activeImportId={run.importId}
                  controlsPortal={tabBarControls}
                />
              ) : (
                <QuarantinePanel
                  query={run.quarantine}
                  onOpenReport={run.showReport}
                  controlsPortal={tabBarControls}
                />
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
          onOpenQuarantine={openQuarantine}
        />
      )}
    </Page>
  );
}
