/**
 * Reading one account's login code — the machinery, in one place.
 *
 * The hand-sale drawer has done this since the manual path existed: ask the server to dial the
 * account through its own exit, poll the task, and take the code from the server's short-lived
 * memory through an audited endpoint that hands it over exactly once. It is never written to
 * the database and never travels in a task result (§86).
 *
 * It lives here because a second screen now needs the same three sentences: the account
 * drawer's **Session** tab, where an operator who is selling in the buyer's bot with the drawer
 * open should not have to close it and open the sale drawer to read a code. Two copies of a
 * state machine that hands over a credential is one copy too many — so this is the reader, and
 * the two screens are two layouts over it.
 *
 * What it deliberately does **not** do: decide when to ask. Telegram sends a code only once the
 * *buyer* starts the sign-in (**D44**, §77), and each screen says whose turn it is in its own
 * words — the sale drawer from the watcher on the buyer's chat, the account drawer as a plain
 * warning.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import { problemOf } from "../../components/ui";
import { readerWords, type ReaderWords } from "./readerWords";

/** Where a read has got to. `none` is a finished read that found nothing — which is a
 *  different thing from `failed`, where the reader itself could not run. */
export type LoginCodePhase = "idle" | "waiting" | "found" | "none" | "failed";

/** Past this many seconds a shown code is called into question rather than trusted.
 *  Telegram does not publish the lifetime and it varies, so this is a prompt to check. */
export const CODE_STALE_AFTER_S = 120;

export type LoginCodeReader = {
  phase: LoginCodePhase;
  /** The digits, once. Cleared when another read starts. */
  code: string | null;
  /** What happened, in the words the operator needs: where the code was found, or what the
   *  account's own service chat actually held when there was none. */
  note: string;
  /** While `phase === "waiting"`, what the read task is doing — waiting for its turn, put back
   *  with a reason, or listening — read from the task (`readerWords.ts`). */
  words: ReaderWords;
  /** Seconds the reader has been listening: counted from when its task was first seen running,
   *  never from the click (it may not have started at all). Zero until then. */
  waitedSeconds: number;
  /** Seconds since the code was revealed — a code has no age until it is on screen. */
  codeAgeSeconds: number;
  codeIsStale: boolean;
  /** Ask for a code now. Safe to call again: it replaces whatever was on screen. */
  request: (options?: LoginCodeOptions) => void;
  /** The same, taking only a code that arrives after the ask — TG Lab's *Open* listens before
   *  the number is typed, so one already in the chat is another sign-in's. The hand sale uses
   *  `request`: there the buyer may have asked first. */
  requestFresh: (timeoutS?: number) => void;
  requesting: boolean;
  /** Forget what is on screen, without asking for anything. */
  reset: () => void;
  /** Say "there is no code in hand, and here is why" without asking for one. What a resumed
   *  sale needs: the buyer asked before the tab was closed, and a code is never persisted, so
   *  the screen opens at *read a fresh one* rather than at step 1. */
  markMissed: (why: string) => void;
};

export type LoginCodeOptions = {
  fresh?: boolean;
  timeoutS?: number;
  /** This read is the hand-sale drawer's own step 2, so the open hand sale advances to
   *  *the buyer asked for the code*. Every other reader leaves the sale where it is. */
  handSale?: boolean;
};

export function useLoginCode(phone: string): LoginCodeReader {
  const [phase, setPhase] = useState<LoginCodePhase>("idle");
  const [taskId, setTaskId] = useState<number | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const [note, setNote] = useState("");
  /** When this browser first saw the read task running. Not when the button was pressed: the
   *  task may wait behind another that holds the account, or be put back by the worker, and a
   *  clock counting through that said *listening* about a reader that was not (the audit's F12). */
  const [listeningSince, setListeningSince] = useState<number | null>(null);
  const [revealedAt, setRevealedAt] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());

  // The clock runs while the reader is listening *and* while a code is on screen. A code used
  // to sit there looking exactly as valid on minute six as on second one — Telegram's own
  // expire in minutes, so a stale code reads as a buyer problem rather than the clock it is.
  useEffect(() => {
    if (phase !== "waiting" && phase !== "found") return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [phase]);

  const reveal = useMutation({
    mutationFn: () => api.revealLoginCode(phone),
    onSuccess: (secret) => {
      setCode(secret.value);
      setRevealedAt(Date.now());
      setPhase("found");
    },
    onError: (error) => {
      setPhase("none");
      setNote(
        problemOf(error)?.detail ??
          "The code could not be read back. Ask the buyer to send another.",
      );
    },
  });
  // `reveal` is used inside an effect below; a ref keeps that effect off its identity, which
  // changes on every render of the mutation's own state.
  const revealRef = useRef(reveal);
  revealRef.current = reveal;

  const fetchCode = useMutation({
    mutationFn: (options?: LoginCodeOptions) =>
      api.loginCode(phone, options?.timeoutS, options?.fresh, options?.handSale),
    onMutate: () => {
      setPhase("waiting");
      setCode(null);
      setNote("");
      setListeningSince(null);
    },
    onSuccess: (task) => setTaskId(task.id),
    onError: (error) => {
      setPhase("failed");
      setNote(problemOf(error)?.detail ?? (error as Error).message);
    },
  });

  const task = useQuery({
    queryKey: ["task", taskId],
    queryFn: () => api.task(taskId as number),
    enabled: taskId !== null && phase === "waiting",
    refetchInterval: (query) =>
      query.state.data && ["done", "failed", "dead"].includes(query.state.data.state)
        ? false
        : 1000,
  });

  /* The listening clock starts when the task is first seen running, and stops if the worker
     puts it back. */
  useEffect(() => {
    if (phase !== "waiting") return;
    const state = task.data?.state;
    if (state === "leased") setListeningSince((since) => since ?? Date.now());
    else if (state === "pending") setListeningSince(null);
  }, [task.data, phase]);

  useEffect(() => {
    const finished = task.data;
    if (!finished || phase !== "waiting") return;
    if (finished.state === "done") {
      const result = finished.result ?? {};
      setTaskId(null);
      if (result.code_available) {
        setNote(
          result.source === "recent"
            ? "It was already waiting in the account's service chat."
            : `It arrived after ${result.waited_s ?? 0}s.`,
        );
        // The code is never in the task result — a task result is written to the database and
        // served by GET, which is no place for a login code. The reader reports that one
        // arrived; this takes it from the server's short-lived memory, once, through an
        // audited endpoint.
        revealRef.current.mutate();
        return;
      }
      setPhase("none");
      // A miss gets a sentence, not a caption: the reader reports what the account's own
      // Telegram actually held — a code it called stale, traffic without codes (which is what
      // SMS delivery looks like from in here), or an empty chat — and those need different
      // things from the operator.
      setNote(
        result.detail
          ? String(result.detail)
          : `Nothing arrived in ${result.waited_s ?? 0}s. Ask the buyer to try again, then click once more.`,
      );
    } else if (finished.state === "dead" || finished.state === "failed") {
      setPhase("failed");
      setNote(finished.last_error ?? "The reader gave up.");
      setTaskId(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [task.data, phase]);

  const reset = useCallback(() => {
    setPhase("idle");
    setCode(null);
    setNote("");
    setTaskId(null);
    setListeningSince(null);
    setRevealedAt(null);
  }, []);

  const markMissed = useCallback((why: string) => {
    setPhase("none");
    setCode(null);
    setNote(why);
  }, []);

  return {
    phase,
    code,
    note,
    // Before the first answer about the task there is nothing to say but that it is starting.
    words: readerWords(taskId !== null ? (task.data ?? null) : null),
    waitedSeconds: listeningSince ? Math.max(0, Math.round((now - listeningSince) / 1000)) : 0,
    codeAgeSeconds: revealedAt ? Math.round((now - revealedAt) / 1000) : 0,
    codeIsStale: !!revealedAt && Math.round((now - revealedAt) / 1000) >= CODE_STALE_AFTER_S,
    request: (options?: LoginCodeOptions) => fetchCode.mutate(options),
    requestFresh: (timeoutS?: number) => fetchCode.mutate({ fresh: true, timeoutS }),
    requesting: fetchCode.isPending,
    reset,
    markMissed,
  };
}
