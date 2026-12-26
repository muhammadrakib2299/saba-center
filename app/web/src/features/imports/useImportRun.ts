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
 * | `source`    | no pre-scan asked for, no run                                     |
 * | `prescan`   | a pre-scan asked for (`POST /imports/prescans`) is still reading  |
 * | `review`    | every pre-scan asked for has its answer                           |
 * | `importing` | an `import_path` task that is not `done`/`failed`/`dead`          |
 * | `health`    | the task finished; `GET /imports/{id}/scan` says `done: false`    |
 * | `done`      | the scan says `done: true`                                        |
 *
 * **Several folders at once** (D264). The folder box takes one path a line. One folder is the
 * wizard as it always was; several are pre-scanned one after another into a table, and
 * imported as a queue: one import each, in the order typed, drawn from `/imports/active`
 * (`manyFolders.ts`). The panel follows one run at a time and can be taken back while others
 * are still in flight, which is how more folders are added to a queue that is running.
 *
 * Nothing here polls for the sake of movement: every interval stops the moment the fact it
 * is watching settles.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, api, type ImportReport, type Prescan } from "../../api/client";
import { useToast } from "../../components/toast";
import { useOnAServer } from "../account/session";
import { classifyUploadEntries, entriesFromFileList, type UploadEntry } from "./dropFiles";
import {
  askPrescanAgain,
  batchSaid,
  foldersTyped,
  prescansKept,
  prescansLost,
  prescansToGiveUp,
  queueRows,
  startEach,
  tooManyFoldersSaid,
  type BatchRow,
  type QueueRow,
} from "./manyFolders";
import { runToFollow, scanPollMs, scanSettles, workPollMs } from "./runFollow";
import { uploadImportDeliveryInPieces } from "./uploadPieces";
import { rescanSaid, stopSaid, stopTitle } from "./scanWords";
import { problemDetail } from "./vocabulary";

export type Stage = "source" | "prescan" | "review" | "importing" | "health" | "done";

/** One pair the worker reported finishing, as this browser observed it.
 *
 *  The worker publishes only the *last* pair it handled, at most once every 0.8 s
 *  (`PROGRESS_WRITE_INTERVAL_S`), and this polls a little faster than that. On a big folder
 *  some pairs are therefore never observed — so this is a trail of what was seen, and the
 *  panel that renders it says so rather than calling itself a log. */
export type Seen = { seq: number; phone: string; outcome: string };

/** One pre-scan the page asked for: the folder as typed, and the id the server answered with.
 *  `id` is null for a folder the server refused outright (a path that cannot be opened), with
 *  its reason in words. */
type Asked = { input: string; id: string | null; error: string | null };

/** One folder's pre-scan as the page draws it: what was asked, and how far the reading is. */
export type ScanRow = BatchRow & { id: string | null; preview: Prescan["preview"] };

/** How often a pre-scan still reading is asked about. */
const PRESCAN_POLL_MS = 800;

/**
 * The pre-scans on screen, kept for this tab (D264).
 *
 * A pre-scan of 40,000 pairs takes minutes, and its answer lived in this hook's state: a look
 * at Inventory while it read, or a reload, threw it away and the folder was read again. The
 * server keeps the reading and its answer for half an hour; what is kept here is only how to
 * ask for them again — the folders as typed and the ids, nothing they hold.
 */
const KEPT = "tgsell.prescans";
type Kept = { text: string; asked: Asked[] };

function kept(): Kept | null {
  try {
    const found = JSON.parse(sessionStorage.getItem(KEPT) ?? "null") as Kept | null;
    return found && typeof found.text === "string" && Array.isArray(found.asked) && found.asked.length > 0
      ? found
      : null;
  } catch {
    return null;
  }
}

function keep(found: Kept | null): void {
  try {
    if (found) sessionStorage.setItem(KEPT, JSON.stringify(found));
    else sessionStorage.removeItem(KEPT);
  } catch {
    // A browser that keeps nothing still pre-scans; it only cannot find the answer again.
  }
}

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

  /** What this tab was last showing of a pre-scan, read once. */
  const [resumed] = useState(kept);
  /** The folder box: one path, or several, one a line. */
  const [path, setPath] = useState(resumed?.text ?? "");
  const [note, setNote] = useState("");
  const [uploadProgress, setUploadProgress] = useState<{
    sentBytes: number;
    totalBytes: number;
    doneFiles: number;
    totalFiles: number;
  } | null>(null);
  /** The pre-scans asked for: one a folder that was in the box when *Pre-scan* was pressed. */
  const [asked, setAsked] = useState<Asked[]>(resumed?.asked ?? []);
  /** The exact text in the folder box when the pre-scan was asked for.
   *
   *  Compared against *this*, not against the server's resolved path: resolving turns
   *  `D:\x\\` into `D:\x`, which is not a change the operator made, and flipping the preview
   *  to "stale" over a trailing slash reads as a glitch. */
  const [previewedInput, setPreviewedInput] = useState(resumed?.text.trim() ?? "");
  /** Whether the pre-scans on screen were found again rather than asked for on this page. One
   *  the server no longer knows (it restarted) is then dropped without a word: nobody asked. */
  const found = useRef(resumed !== null);
  /** Which *Pre-scan* press is still wanted: *Stop* moves it on (`startEach`). */
  const asking = useRef(0);
  /** What was in the folder box when *Watch* took the panel, to be put back after. */
  const typedBefore = useRef<string | null>(null);
  /** The operator has taken the panel back while imports are in flight (`runFollow.ts`). A
   *  tab that comes back to a pre-scan stays on it, for the same reason. */
  const [letGo, setLetGo] = useState(resumed !== null);
  /** Folders of the last batch that could not be queued, with the reason, until dismissed. */
  const [refused, setRefused] = useState<{ path: string; error: string }[]>([]);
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

  /** Back to the folder step, with nothing on the panel. */
  const clear = useCallback(() => {
    setAsked([]);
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
      clear();
      setPath(typedBefore.current ?? "");
      typedBefore.current = null;
      setFinished(id);
    },
    [clear],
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
    refetchInterval: (query) => {
      const pending = query.state.data?.pending_tasks ?? 0;
      return pending > 0 ? workPollMs(pending) : 15_000;
    },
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
    refetchInterval: (query) => (query.state.data?.done ? false : scanPollMs(query.state.data?.total ?? 0)),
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
  const pendingTasks = health.data?.pending_tasks ?? 0;
  const working = pendingTasks > 0;

  const imports = useQuery({
    queryKey: ["imports"],
    queryFn: api.imports,
    // While any row is still running, or anything is still re-counting one, keep the history
    // fresh so a run that moved behind the operator's back appears without a manual refresh.
    refetchInterval: (query) =>
      working || query.state.data?.some((row) => row.status === "running") ? workPollMs(pendingTasks) : false,
  });

  const quarantine = useQuery({
    queryKey: ["quarantine"],
    queryFn: () => api.quarantine(false),
    refetchInterval: working ? workPollMs(pendingTasks) : false,
  });

  /* ----------------------------------------------------------- the mutations */

  /**
   * Ask for a pre-scan of every folder in the box (D264).
   *
   * Each is started and answered at once; the reading goes on in the server, one folder at a
   * time, and the queries below say how far each is. It was one request that answered when
   * the whole folder had been read: twenty minutes of a spinner for 40,000 pairs, with nothing
   * to say how far it was and nothing to do but wait. Asked one after another, so the server
   * reads them in the order typed. A folder that cannot be opened is refused at once, in its
   * place, and does not stop the others.
   */
  const prescan = useMutation({
    mutationFn: async (text: string) => {
      const mine = ++asking.current;
      return startEach(foldersTyped(text), {
        start: async (input) => {
          const now = await api.startPrescan(input);
          queryClient.setQueryData(["prescan", now.id], now);
          return now;
        },
        giveUp: api.giveUpPrescan,
        wanted: () => asking.current === mine,
        onError: problemDetail,
      });
    },
    onMutate: () => {
      setProblem(null);
      setFinished(null);
      setRefused([]);
    },
    onSuccess: (started, text) => {
      if (started === null) return; // *Stop* was pressed before the last folder was asked about
      found.current = false;
      // One folder that could not be opened is the folder step's own error, as it was.
      if (started.length === 1 && started[0].id === null) {
        setAsked([]);
        setProblem(started[0].raw);
        return;
      }
      setAsked(started.map(({ input, id, error }) => ({ input, id, error })));
      setPreviewedInput(text.trim());
      // The answer is what the operator asked to see: an import running elsewhere does not
      // take the panel from it.
      setLetGo(true);
    },
    onError: (error) => setProblem(error),
  });

  /** How far each pre-scan asked for is. A finished one is not asked about again: its answer
   *  does not change, and it is the whole of the folder's rows. */
  const scans = useQueries({
    queries: asked
      .filter((one) => one.id !== null)
      .map((one) => ({
        queryKey: ["prescan", one.id],
        queryFn: () => api.prescan(one.id as string),
        refetchInterval: (query: { state: { data?: Prescan; error: unknown } }) =>
          query.state.error || query.state.data?.stage === "done" || query.state.data?.stage === "failed"
            ? false
            : PRESCAN_POLL_MS,
        staleTime: Infinity,
        gcTime: 30 * 60_000,
        // Asked again a few times before the row gives up (`askPrescanAgain`): the server is
        // still reading the folder whether or not one request about it got through.
        retry: (failures: number, error: unknown) =>
          askPrescanAgain(failures, error instanceof ApiError ? error.problem.status : undefined),
        retryDelay: (attempt: number) => Math.min(8000, 1000 * 2 ** attempt),
      })),
  });

  const scanRows: ScanRow[] = (() => {
    let at = 0;
    return asked.map((one): ScanRow => {
      if (one.id === null) {
        return { input: one.input, id: null, stage: "failed", preview: null, error: one.error };
      }
      const query = scans[at++];
      if (query?.error) {
        return { input: one.input, id: one.id, stage: "failed", preview: null, error: problemDetail(query.error) };
      }
      const now = query?.data;
      return {
        input: one.input,
        id: one.id,
        stage: now?.stage ?? "waiting",
        done: now?.done ?? 0,
        total: now?.total ?? 0,
        preview: now?.preview ?? null,
        error: now?.error ?? null,
      };
    });
  })();
  /** Several folders were pre-scanned together: the review is a table of them. */
  const many = asked.length > 1;
  const reading =
    prescan.isPending || scanRows.some((row) => row.stage !== "done" && row.stage !== "failed");
  /** The one folder's answer, where one folder was asked about. */
  const preview = !many && scanRows[0]?.stage === "done" ? scanRows[0].preview : null;

  /** The server is told to read no further: every pre-scan asked for here that has not
   *  finished is given up (`prescansToGiveUp`). Whatever takes the panel from them does this
   *  first, or the server reads their folders to the end for nobody. */
  const giveUpReading = useCallback(() => {
    const stageOf = (id: string) => queryClient.getQueryData<Prescan>(["prescan", id])?.stage;
    for (const id of prescansToGiveUp(asked, stageOf)) {
      void api.giveUpPrescan(id).catch(() => undefined);
    }
  }, [asked, queryClient]);

  /** Stop reading: every pre-scan on screen that has not finished is given up, and the panel
   *  goes back to the folder step. Nothing was written, so there is nothing to undo. */
  const stopPrescan = useCallback(() => {
    asking.current += 1;
    giveUpReading();
    setAsked([]);
    setPreviewedInput("");
  }, [giveUpReading]);

  /** *Start over*, *Back*, *Import another folder*: the operator takes the panel back. Imports
   *  still in flight go on, in the queue; the panel follows none of them until asked to. */
  const reset = useCallback(() => {
    stopPrescan();
    clear();
    if (typedBefore.current !== null) setPath(typedBefore.current);
    typedBefore.current = null;
    setLetGo(true);
  }, [stopPrescan, clear]);

  const start = useMutation({
    // No operator note: the folder path is what identifies a delivery in the history, and a
    // free-text box beside it was one more thing to fill in for a line nobody wrote. The
    // endpoint still accepts `note`, and a row that carries one still renders it.
    mutationFn: () => api.startImport(foldersTyped(path)[0] ?? path, note),
    // Frozen at the moment of the click. Reading `preview !== null` later would let an edit
    // to the folder box halfway through a run rewrite what the rail says already happened.
    onMutate: () => setPrescanned(preview !== null && path.trim() === previewedInput),
    onSuccess: (started) => {
      setProblem(null);
      setFinished(null);
      setRefused([]);
      setModalReport(null);
      setImportId(null);
      setSeen([]);
      seenAt.current = -1;
      setLetGo(false);
      setTaskId(started.id);
      queryClient.invalidateQueries({ queryKey: ["active-imports"] });
    },
    onError: (error) => setProblem(error),
  });

  /**
   * Queue an import of each of several folders (D264): one request, one import each, taken by
   * the import lane in the order given. The panel goes back to the folder step — the queue
   * under it is where they are watched, and more can be added while it runs. A folder that
   * could not be queued comes back into the box with its reason over it, to be put right.
   */
  const startMany = useMutation({
    mutationFn: (folders: string[]) => api.startImports(folders, note.trim() || undefined),
    onSuccess: (result) => {
      const notQueued = result.items.filter((item) => item.error !== null);
      clear();
      setLetGo(true);
      setFinished(null);
      setRefused(notQueued.map((item) => ({ path: item.source_path, error: item.error ?? "" })));
      setPath(notQueued.map((item) => item.source_path).join("\n"));
      const said = batchSaid(result);
      if (result.queued > 0 || notQueued.length === 0) toast.success(said.title, said.body);
      else toast.error(said.title, said.body);
      ["active-imports", "imports"].forEach((key) => queryClient.invalidateQueries({ queryKey: [key] }));
    },
    onError: (error) => setProblem(error),
  });

  /** *Cancel* on a queue row: a folder still waiting is never started; the one being copied
   *  stops at the next pair and what it copied stays, as *Stop importing* does. */
  const cancelQueued = useMutation({
    mutationFn: async (ids: number[]) => {
      for (const id of ids) await api.cancelTask(id);
      return ids.length;
    },
    onSuccess: (count) => {
      toast.success(
        count === 1 ? "Cancelled" : `${count} folders cancelled`,
        "A folder still waiting is not started. One being copied stops after the pair it is on; what was copied stays.",
      );
      ["imports", "active-imports", "task"].forEach((key) => queryClient.invalidateQueries({ queryKey: [key] }));
    },
    onError: (error) => {
      toast.error("Could not cancel that", problemDetail(error));
      queryClient.invalidateQueries({ queryKey: ["active-imports"] });
    },
  });
  /** Follow an import queued somewhere else — an accepted delivery — as if *Import* had been
   *  clicked here. Accepting already queued it; filling the folder box instead left the wizard
   *  at its first step inviting a second click, which imported the same folder twice. */
  const track = useCallback(
    (id: number, sourcePath: string) => {
      // *Watch* takes the panel from any pre-scan on it, and those still being read are given
      // up with it, as *Start over* gives them up.
      giveUpReading();
      clear();
      setFinished(null);
      setLetGo(false);
      typedBefore.current ??= path;
      setPath(sourcePath);
      setTaskId(id);
      queryClient.invalidateQueries({ queryKey: ["active-imports"] });
    },
    [giveUpReading, clear, path, queryClient],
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
      const said = rescanSaid(result);
      toast.success(said.title, said.body);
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
    const live = runToFollow(activeImports.data, { taskId, importId, finished, letGo });
    if (live) {
      setTaskId(live.task_id);
      setImportId(live.import_id);
    }
  }, [activeImports.data, taskId, importId, finished, letGo]);

  /** What this tab would find again: the folders as typed and the ids, while a pre-scan is on
   *  the panel and no import was started from it (`prescansKept`). */
  useEffect(() => {
    keep(prescansKept({ asked, text: previewedInput, taskId, importId }));
  }, [asked, previewedInput, taskId, importId]);

  /** One folder whose pre-scan failed is the folder step's own error, as it always was: the
   *  panel goes back to the box with the reason under it. (Of several, the one that failed
   *  says so in its row.) Those found again that the server no longer knows, every one of
   *  them, are just dropped (`prescansLost`). */
  const lost = prescansLost(
    found.current,
    scans.map((query) => Boolean(query.error)),
  );
  const onlyFailed =
    !many && scanRows[0]?.stage === "failed" ? (scanRows[0].error ?? "The pre-scan failed.") : null;
  useEffect(() => {
    if (lost) {
      setAsked([]);
      setPreviewedInput("");
      return;
    }
    if (onlyFailed === null) return;
    setAsked([]);
    setPreviewedInput("");
    setProblem(new Error(onlyFailed));
  }, [lost, onlyFailed]);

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
  const pathChanged = asked.length > 0 && path.trim() !== previewedInput;
  const answered = asked.length > 0 && !reading;

  const stage: Stage = useMemo(() => {
    if (taskLive || taskBroken) return "importing";
    if (importId !== null) return scanDone ? "done" : "health";
    if (reading) return "prescan";
    if (answered) return "review";
    return "source";
  }, [taskLive, taskBroken, importId, scanDone, reading, answered]);

  /** Every import in flight, in the order it will be taken (`manyFolders.ts`). */
  const queue: QueueRow[] = useMemo(() => queueRows(activeImports.data), [activeImports.data]);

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
  /** How many folders are taken before the one on the panel. An import waits for imports and
   *  for nothing else: it said *behind N other jobs* from every task that was pending, and
   *  with a health scan running that was forty thousand dials it was not behind at all. */
  const at = queue.findIndex((row) => row.taskId === taskId);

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
    /** The folders in the box, one a line. */
    folders: foldersTyped(path),
    /** Why they cannot be asked about, when there are more than one request takes. */
    tooMany: tooManyFoldersSaid(foldersTyped(path).length),
    preview,
    prescan,
    /** A pre-scan asked for is still being read (or is being asked for). */
    reading,
    /** Each folder's pre-scan: one row for one folder, a table's worth for several. */
    scanRows,
    many,
    stopPrescan,
    prescanned,
    // several folders
    startMany,
    refused,
    dismissRefused: () => setRefused([]),
    queue,
    cancelQueued,
    /** The task the panel is following, for the queue to mark. */
    taskId,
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
    aheadInQueue: Math.max(0, at),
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
    recent: folders,
    // page data
    imports,
    quarantine,
    health,
    problem,
    setProblem,
  };
}
