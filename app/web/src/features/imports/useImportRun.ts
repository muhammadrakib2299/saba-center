/**
 * One import, from a folder path to a verdict.
 *
 * The stage an operator is standing in is **derived**, never stored twice: a preview exists
 * or it does not, a task is live or it is terminal, the scan says `done` or it does not.
 * Storing a `stage` beside those facts is how a screen ends up showing "Importing" over a
 * finished run — two sources of truth for one thing, which is the bug this whole codebase
 * keeps writing comments about.
 *
 * What is real, and where it comes from:
 *
 * | stage       | the fact underneath it                                            |
 * |-------------|-------------------------------------------------------------------|
 * | `source`    | no preview, no run                                                |
 * | `prescan`   | `POST /imports/preview` in flight                                 |
 * | `review`    | a preview for the path currently in the box                       |
 * | `importing` | an `import_path` task that is not `done`/`failed`/`dead`          |
 * | `health`    | the task finished; `GET /imports/{id}/scan` says `done: false`    |
 * | `done`      | the scan says `done: true`                                        |
 *
 * Nothing here polls for the sake of movement: every interval stops the moment the fact it
 * is watching settles.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ImportPreview, type ImportReport } from "../../api/client";
import { useToast } from "../../components/toast";
import { useOnAServer } from "../account/session";
import { classifyUploadEntries, entriesFromFileList, type UploadEntry } from "./dropFiles";
import { runToFollow, scanSettles } from "./runFollow";
import { uploadImportDeliveryInPieces } from "./uploadPieces";
import { stopSaid, stopTitle } from "./scanWords";
import { problemDetail } from "./vocabulary";

export type Stage = "source" | "prescan" | "review" | "importing" | "health" | "done";

/** One pair the worker reported finishing, as this browser observed it.
 *
 *  The worker publishes only the *last* pair it handled, at most once every 0.8 s
 *  (`PROGRESS_WRITE_INTERVAL_S`), and this polls a little faster than that. On a big folder
 *  some pairs are therefore never observed — so this is a trail of what was seen, and the
 *  panel that renders it says so rather than calling itself a log. */
export type Seen = { seq: number; phone: string; outcome: string };

/** Queries every screen showing accounts or counts must be told about after an import. */
const TOUCHED = [
  "imports",
  "import-folders",
  "quarantine",
  "active-imports",
  "accounts",
  "account-stats",
  "notifications",
  "onboarding",
  "health",
] as const;

export function useImportRun() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const onAServer = useOnAServer();

  const [path, setPath] = useState("");
  const [note, setNote] = useState("");
  const [uploadProgress, setUploadProgress] = useState<{
    sentBytes: number;
    totalBytes: number;
    doneFiles: number;
    totalFiles: number;
  } | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  /** The exact text in the folder box when the preview was taken.
   *
   *  Compared against *this*, not against the server's resolved path: resolving turns
   *  `D:\x\\` into `D:\x`, which is not a change the operator made, and flipping the preview
   *  to "stale" over a trailing slash reads as a glitch. */
  const [previewedInput, setPreviewedInput] = useState("");
  const [taskId, setTaskId] = useState<number | null>(null);
  const [importId, setImportId] = useState<number | null>(null);
  /** What the report modal is showing. Not the same thing as the run on the wizard: the
   *  history opens reports for old imports through the same dialog. */
  const [modalReport, setModalReport] = useState<ImportReport | null>(null);
  const [problem, setProblem] = useState<unknown>(null);
  /** Whether the run on screen was pre-scanned. The step rail must not claim a step the
   *  operator skipped: importing straight from the folder box is allowed, and the same
   *  checks run either way, but Pre-scan and Review did not happen. */
  const [prescanned, setPrescanned] = useState(false);
  const [seen, setSeen] = useState<Seen[]>([]);
  const seenAt = useRef(-1);
  /** The run that settled on this page most recently, once the wizard has handed the panel
   *  back (§237). Its verdict is drawn as a strip over the folder box until the next pre-scan
   *  or import, or until it is dismissed; the History row it names stays highlighted. */
  const [finished, setFinished] = useState<number | null>(null);

  const reset = useCallback(() => {
    setPreview(null);
    setPreviewedInput("");
    setProblem(null);
    setTaskId(null);
    setImportId(null);
    setModalReport(null);
    setPrescanned(false);
    setSeen([]);
    seenAt.current = -1;
  }, []);

  /** The end of a run: the panel goes back to the folder step with the box emptied, and the
   *  answer moves to the strip and the History row. Asked for 2026-09-15 — *after complete
   *  any import workflow, reload the page and clear the fields* — because the finished run
   *  used to occupy the panel, with the old path still in a box that was no longer even on
   *  screen, until *Import another folder* was clicked. */
  const finish = useCallback(
    (id: number) => {
      reset();
      setPath("");
      setFinished(id);
    },
    [reset],
  );

  /* ------------------------------------------------------------- the queries */

  /** Refresh-recovery: unfinished runs and their live tasks — and queued tasks with no run
   *  row yet — so a page loaded while the worker was mid-import, or while the import was
   *  still waiting its turn, reconnects on its own.
   *
   *  Three seconds only while there is something to follow: a run on this panel, or an entry
   *  the effect below has not attached to yet. Otherwise a quarter of a minute — this polled
   *  every 3 s for ever, on an idle page, for a list that is empty almost all of the time. */
  const activeImports = useQuery({
    queryKey: ["active-imports"],
    queryFn: api.activeImports,
    refetchInterval: (query) =>
      taskId !== null || importId !== null || (query.state.data?.length ?? 0) > 0 ? 3000 : 15_000,
  });

  /** Polled a little faster while there is background work, because it is what tells the rest
   *  of the page that the counts are still moving. */
  const health = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: (query) => ((query.state.data?.pending_tasks ?? 0) > 0 ? 3000 : 15_000),
  });

  const task = useQuery({
    queryKey: ["task", taskId],
    queryFn: () => api.task(taskId as number),
    enabled: taskId !== null,
    refetchInterval: (query) =>
      query.state.data && ["done", "failed", "dead"].includes(query.state.data.state) ? false : 700,
  });

  /** Not while the copy's task is followed: the dials are queued when the copy ends, so until
   *  then there is no scan to read, and the answer walks every account the run has taken. A
   *  page opened during a copy has both the task and the run (`runFollow.ts`). */
  const scan = useQuery({
    queryKey: ["import-scan", importId],
    queryFn: () => api.importScan(importId as number),
    enabled: importId !== null && taskId === null,
    refetchInterval: (query) => (query.state.data?.done ? false : 1500),
  });

  /**
   * Something in the background is still deciding what this stock is.
   *
   * The copy finishes in seconds; the scan that follows it takes minutes, and every account it
   * refuses is an inventory row deleted and a pair moved into quarantine (**D41**). The history
   * row, the page's tiles and the quarantine badge are all counted server-side from those
   * tables, so a page that polls only while the *task* is live shows a settled "48 admitted ·
   * 0 dead" directly above a live panel saying "39 admitted · 9 dead" — the same contradiction
   * the Admitted column was rewritten to end.
   *
   * Read from `health.pending_tasks` rather than from this browser's own run, so it survives a
   * reload: an operator who refreshes mid-scan has no `import_id` any more (`/imports/active`
   * lists unfinished *runs*, and the run finished) but the numbers are still moving. It costs
   * no extra request — `/health` is polled either way — and it self-terminates.
   */
  const working = (health.data?.pending_tasks ?? 0) > 0;

  const imports = useQuery({
    queryKey: ["imports"],
    queryFn: api.imports,
    // While any row is still running, or anything is still re-counting one, keep the history
    // fresh so a run that moved behind the operator's back appears without a manual refresh.
    refetchInterval: (query) =>
      working || query.state.data?.some((row) => row.status === "running") ? 3000 : false,
  });

  const quarantine = useQuery({
    queryKey: ["quarantine"],
    queryFn: () => api.quarantine(false),
    refetchInterval: working ? 3000 : false,
  });

  /* ----------------------------------------------------------- the mutations */

  const prescan = useMutation({
    mutationFn: (input: string) => api.importPreview(input),
    onSuccess: (result, input) => {
      setProblem(null);
      setFinished(null);
      setPreview(result);
      setPreviewedInput(input.trim());
    },
    onError: (error) => {
      setPreview(null);
      setProblem(error);
    },
  });

  const start = useMutation({
    // No operator note: the folder path is what identifies a delivery in the history, and a
    // free-text box beside it was one more thing to fill in for a line nobody wrote. The
    // endpoint still accepts `note`, and a row that carries one still renders it.
    mutationFn: () => api.startImport(path, note),
    // Frozen at the moment of the click. Reading `preview !== null` later would let an edit
    // to the folder box halfway through a run rewrite what the rail says already happened.
    onMutate: () => setPrescanned(preview !== null && path.trim() === previewedInput),
    onSuccess: (started) => {
      setProblem(null);
      setFinished(null);
      setModalReport(null);
      setImportId(null);
      setSeen([]);
      seenAt.current = -1;
      setTaskId(started.id);
      queryClient.invalidateQueries({ queryKey: ["active-imports"] });
    },
    onError: (error) => setProblem(error),
  });
  /** Follow an import queued somewhere else — an accepted delivery — as if *Import* had been
   *  clicked here. Accepting already queued it; filling the folder box instead left the wizard
   *  at its first step inviting a second click, which imported the same folder twice. */
  const track = useCallback(
    (id: number, sourcePath: string) => {
      reset();
      setFinished(null);
      setPath(sourcePath);
      setTaskId(id);
      queryClient.invalidateQueries({ queryKey: ["active-imports"] });
    },
    [reset, queryClient],
  );

  // The preview is deliberately *not* cleared when the run starts. It is the evidence that a
  // pre-scan happened, and the step rail says so: a run started straight from the folder box
  // shows Pre-scan and Review as skipped rather than as completed, which they were not.

  const cancel = useMutation({
    mutationFn: () => api.cancelTask(taskId as number),
    onSuccess: () => {
      // A queued task is simply never started. A running one cannot be interrupted inside a
      // pair: the importer reads its task row between pairs and stops at the next boundary,
      // and every pair before that stays in the vault. The old text — "the worker will not
      // start this task" — was only ever true of the first case.
      const started = task.data?.state === "leased";
      toast.success(
        started ? "Stopping" : "Cancelled",
        started
          ? "The worker stops after the pair it is on. What was copied stays, unverified; the folder is untouched."
          : "The worker will not start this task. Nothing was copied.",
      );
      const touched = ["imports", "active-imports", "task"];
      touched.forEach((key) => queryClient.invalidateQueries({ queryKey: [key] }));
      // The history row carries `cancel_task`'s sentence until the importer closes the run
      // with the count; that lands one pair later, after the queries above have settled.
      if (started) {
        window.setTimeout(() => {
          touched.forEach((key) => queryClient.invalidateQueries({ queryKey: [key] }));
        }, 3000);
      }
      setTaskId(null);
    },
    onError: (error) => toast.error("Could not cancel that", problemDetail(error)),
  });

  const retry = useMutation({
    mutationFn: () => api.retryTask(taskId as number),
    onSuccess: () => {
      toast.success("Queued again", "The worker will pick this task up.");
      ["imports", "active-imports", "task"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
    },
    onError: (error) => toast.error("Could not retry that", problemDetail(error)),
  });

  const rescan = useMutation({
    mutationFn: (id: number) => api.importRescan(id),
    onSuccess: (result, id) => {
      queryClient.invalidateQueries({ queryKey: ["import-scan", id] });
      toast.success("Scan queued", `${result.verify_queued} account(s) will be dialled again.`);
    },
    onError: (error) => toast.error("Could not queue that scan", problemDetail(error)),
  });

  /** *Stop importing* on the health step: every dial not yet started is withdrawn, one in
   *  flight finishes and records its verdict, and nothing copied is undone. The same button
   *  on the import step is `cancel` — the copy stops at the next pair, and since 2026-11-09
   *  the worker schedules no scan behind a stop. */
  const stop = useMutation({
    mutationFn: () => api.stopImport(importId as number),
    onSuccess: (result) => {
      toast.success(stopTitle(result), stopSaid(result));
      ["import-scan", "imports", "active-imports", "health", "task"].forEach((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      );
    },
    onError: (error) => toast.error("Could not stop that", problemDetail(error)),
  });

  /** After a stopped copy: dial what was taken in, when the operator is ready. The wizard then
   *  stands on the health step for that run, exactly as if the copy had finished. */
  const scanCopied = useCallback(
    (id: number) => {
      rescan.mutate(id, {
        onSuccess: () => {
          setTaskId(null);
          setImportId(id);
        },
      });
    },
    [rescan],
  );

  const uploadDelivery = useMutation({
    mutationFn: async (input: File[] | UploadEntry[]) => {
      const entries: UploadEntry[] =
        input.length > 0 && "file" in input[0]
          ? (input as UploadEntry[])
          : entriesFromFileList(input as File[]);
      const classified = classifyUploadEntries(entries);
      if (classified.kind === "empty") {
        throw new Error(
          classified.ignored > 0
            ? `No .zip, .session, or .json account files were found (${classified.ignored} other file(s) ignored).`
            : "Choose a ZIP archive or a folder containing .session and .json account files.",
        );
      }
      setProblem(null);
      setUploadProgress({
        sentBytes: 0,
        totalBytes: classified.totalBytes,
        doneFiles: 0,
        totalFiles:
          classified.kind === "files"
            ? classified.entries.length
            : classified.kind === "bundle"
              ? classified.files.length
              : 1,
      });
      if (classified.kind === "zip") {
        return uploadImportDeliveryInPieces(
          { kind: "zip", zip: classified.zip, note },
          setUploadProgress,
        );
      }
      if (classified.kind === "files") {
        return uploadImportDeliveryInPieces(
          { kind: "files", entries: classified.entries, note },
          setUploadProgress,
        );
      }
      return api.uploadImportDelivery(classified.files, note);
    },
    onSuccess: (result) => {
      setUploadProgress(null);
      queryClient.invalidateQueries({ queryKey: ["incoming-deliveries"] });
      setNote("");
      toast.success(
        "Upload staged for review",
        `${result.pairs_count} account pair(s) are waiting in Incoming deliveries.`,
      );
    },
    onError: (error) => {
      setUploadProgress(null);
      setProblem(error);
    },
  });

  /* ------------------------------------------------------------- the effects */

  /** Reconnect to a run this browser did not start (or started before a refresh). Never to
   *  the run this panel has just handed back: the list is a poll old when a run ends, and
   *  following it again was half of a loop that ended the page (`runFollow.ts`). */
  useEffect(() => {
    const live = runToFollow(activeImports.data, { taskId, importId, finished });
    if (live) {
      setTaskId(live.task_id);
      setImportId(live.import_id);
    }
  }, [activeImports.data, taskId, importId, finished]);

  /** Remember each pair the worker reported finishing, in the order it reported them. */
  useEffect(() => {
    const progress = task.data?.result?.progress;
    if (!progress?.current) return;
    if (progress.processed <= seenAt.current) return;
    seenAt.current = progress.processed;
    setSeen((rows) =>
      [{ seq: progress.processed, phone: progress.current, outcome: progress.current_outcome }, ...rows].slice(0, 80),
    );
  }, [task.data]);

  /**
   * The task finished: hand the page over to the health scan.
   *
   * It does **not** open the report. The wizard's own step already carries the verdict, the
   * counts, the health scan and the actions, so throwing a dialog with the same content over
   * the top of it made the operator dismiss a modal to reach the page that was already saying
   * it. `docs/UI-UX.md` §1.6 allows this one dialog *because the operator asked for it* —
   * opening it unasked is the one case the exception does not cover. It is a click away on the
   * step, and on any row of the history.
   */
  useEffect(() => {
    const finished = task.data;
    if (!finished || finished.state !== "done" || !finished.result?.import_id) return;
    setImportId(Number(finished.result.import_id));
    setTaskId(null);
    TOUCHED.forEach((key) => queryClient.invalidateQueries({ queryKey: [key] }));
  }, [task.data, queryClient]);

  /** The report for the run the wizard is standing on.
   *
   *  A query rather than the completion effect's copy, because there are two ways to arrive
   *  here: the run this browser watched finish, and a page loaded while the worker was
   *  already past the copy — which has an `import_id` from `/imports/active` and no task
   *  completion this browser ever saw. */
  const runReport = useQuery({
    queryKey: ["import-report", importId],
    queryFn: () => api.importReport(importId as number),
    enabled: importId !== null,
  });

  /** A scan that has just settled changes the inventory counts every other screen shows —
   *  and ends the run on this panel: the wizard hands the folder step back, emptied. Only once
   *  the copy's task is no longer followed: until then the run is not over, whatever the scan
   *  says, which is what the stage below has always read (`runFollow.ts`). */
  const scanDone = scan.data?.done ?? false;
  useEffect(() => {
    if (importId === null || !scanSettles({ importId, taskId, scanDone })) return;
    TOUCHED.forEach((key) => queryClient.invalidateQueries({ queryKey: [key] }));
    finish(importId);
  }, [importId, taskId, scanDone, queryClient, finish]);

  /** The settled run's own report and scan, for the strip. Cached by key, so the strip reads
   *  what the panel had just fetched rather than asking again. */
  const finishedReport = useQuery({
    queryKey: ["import-report", finished],
    queryFn: () => api.importReport(finished as number),
    enabled: finished !== null,
  });
  const finishedScan = useQuery({
    queryKey: ["import-scan", finished],
    queryFn: () => api.importScan(finished as number),
    enabled: finished !== null,
  });

  /** The deliveries beside the ones already imported — a list to pick from, not a path to
   *  type (§237). Thirty seconds fresh; invalidated with the rest when a run finishes.
   *  Disabled on the hosted server copy, where local server folders are not operator-browsable. */
  const folders = useQuery({
    queryKey: ["import-folders"],
    queryFn: api.importFolders,
    staleTime: 30_000,
    enabled: !onAServer,
  });

  /* --------------------------------------------------------------- the stage */

  const taskState = task.data?.state ?? null;
  const taskLive = taskId !== null && !["done", "failed", "dead"].includes(taskState ?? "");
  const taskBroken = taskId !== null && ["failed", "dead"].includes(taskState ?? "");
  const pathChanged = preview !== null && path.trim() !== previewedInput;

  const stage: Stage = useMemo(() => {
    if (taskLive || taskBroken) return "importing";
    if (importId !== null) return scanDone ? "done" : "health";
    if (prescan.isPending) return "prescan";
    if (preview !== null) return "review";
    return "source";
  }, [taskLive, taskBroken, importId, scanDone, prescan.isPending, preview]);

  /** A queued import with the worker down would otherwise spin "Importing" forever with no
   *  explanation. The worker is normally on; when it is not, say so instead of lying. */
  const stalledNoWorker =
    taskLive && health.data?.worker_running === false && taskState === "pending";

  /** Queued behind other work, and not started.
   *
   *  `run_once` claims exactly one task, so an import asked for while forty verifications are
   *  outstanding waits its turn — no run row, no progress, nothing being read. The panel used
   *  to say "Reading the folder" through all of it, which is a sentence about work that has
   *  not begun. A task is only `pending` until the worker leases it. */
  const queuedBehindWork =
    taskLive && taskState === "pending" && health.data?.worker_running !== false;

  /** Queued, and the worker has already looked at it and put it back: the vault is locked.
   *
   *  The worker defers any task that meets a locked vault and writes exactly this sentence on
   *  the row, then looks again a minute later. It used to be the *importer* that met the lock,
   *  per pair, inside its own catch-all — so the run "completed" with every pair filed broken
   *  (import #28, 2026-09-15: 15 of 15). Now the task waits, and this is what the wait says. */
  const waitingForVault =
    taskLive &&
    taskState === "pending" &&
    task.data?.last_error === "waiting for the vault to be unlocked";

  /** Fetch one import's report and show it, saying so when it cannot be read. */
  const showReport = useCallback(
    (id: number) =>
      void api
        .importReport(id)
        .then(setModalReport)
        .catch((error: unknown) => toast.error("Could not open that report", problemDetail(error))),
    [toast],
  );

  return {
    // form
    path,
    setPath,
    note,
    setNote,
    uploadDelivery,
    uploadProgress,
    pathChanged,
    // stage
    stage,
    reset,
    // pre-scan / review
    preview,
    prescan,
    prescanned,
    // the run
    start,
    track,
    cancel,
    stop,
    scanCopied,
    retry,
    rescan,
    task,
    taskState,
    taskLive,
    taskBroken,
    stalledNoWorker,
    queuedBehindWork,
    waitingForVault,
    aheadInQueue: Math.max(0, (health.data?.pending_tasks ?? 1) - 1),
    seen,
    progress: task.data?.result?.progress,
    // after
    importId,
    scan,
    /** The finished run the wizard is standing on. */
    runReport: runReport.data ?? null,
    /** Set when the report could not be read. The step still works — the health scan is a
     *  separate query and carries the numbers that matter — but a page that quietly drops a
     *  failure is a page that lies by omission. */
    runReportError: runReport.error,
    /** Open any import's report — the run that just finished, or a row in the history. */
    showReport,
    modalReport,
    closeReport: () => setModalReport(null),
    // the run that settled last, for the strip over the folder box
    finished,
    finishedReport,
    finishedScan,
    dismissFinished: () => setFinished(null),
    // the deliveries to pick from
    folders,
    // page data
    imports,
    quarantine,
    health,
    problem,
    setProblem,
  };
}
