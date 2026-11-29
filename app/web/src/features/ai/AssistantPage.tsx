/**
 * The assistant, on center.sabamobela.com (D221): ask in your own words; answers stream in
 * real time, show every live lookup with timings, and answer with your permissions.
 *
 * Read-only: it starts, sells or changes nothing, and names the button when an action would
 * help. A conversation is yours alone, kept 30 days, and gone when you delete it (`ai.use`).
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api } from "../../api/client";
import type { AiAnswer, AiMode, AiProviderName, AiToolRun, AiTurn } from "../../api/client";
import { writeClipboard } from "../../components/clipboard";
import { cx } from "../../components/cx";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Tooltip } from "../../components/tooltip";
import {
  Button,
  EmptyState,
  ErrorState,
  IconButton,
  Page,
  PageFill,
  PageHeader,
  Pill,
  RelativeTime,
  SearchInput,
  Segmented,
  SkeletonText,
  problemOf,
  textareaClass,
} from "../../components/ui";
import {
  FOLLOW_UPS,
  STARTER_GROUPS,
  type Block,
  blocks,
  formatDurationMs,
  groupThreadsByDate,
  inlineRuns,
  stoppedWords,
  tokens,
  toolChips,
  toolLabel,
} from "./aiView";

const MODE_STORAGE_KEY = "saba.ai.mode";
const RAIL_STORAGE_KEY = "saba.ai.railOpen";

function readStoredMode(): AiMode {
  try {
    return localStorage.getItem(MODE_STORAGE_KEY) === "deep" ? "deep" : "fast";
  } catch {
    return "fast";
  }
}

function readStoredRail(): boolean {
  try {
    return localStorage.getItem(RAIL_STORAGE_KEY) !== "0";
  } catch {
    return true;
  }
}

type StreamState = {
  question: string;
  targetThread: string | null;
  text: string;
  tools: { name: string; status: "running" | "done" | "error"; ms?: number }[];
  startedAt: number;
};

export function AssistantPage() {
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["ai", "status"], queryFn: api.aiStatus, staleTime: 60_000 });
  const threads = useQuery({ queryKey: ["ai", "threads"], queryFn: api.aiThreads });

  const [thread, setThread] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [threadSearch, setThreadSearch] = useState("");
  const [provider, setProvider] = useState<AiProviderName | null>(null);
  const [mode, setMode] = useState<AiMode>(readStoredMode);
  const [railOpen, setRailOpen] = useState<boolean>(readStoredRail);
  const [mobileRailOpen, setMobileRailOpen] = useState(false);

  const [stream, setStream] = useState<StreamState | null>(null);
  const [streamError, setStreamError] = useState<{ error: unknown; question: string } | null>(null);
  const [lastElapsedMs, setLastElapsedMs] = useState<number | null>(null);
  const [streamClockMs, setStreamClockMs] = useState(0);

  const abortRef = useRef<AbortController | null>(null);
  const scrollEndRef = useRef<HTMLDivElement>(null);

  const turns = useQuery({
    queryKey: ["ai", "thread", thread],
    queryFn: () => api.aiThread(thread as string),
    enabled: thread !== null,
  });

  const forget = useMutation({
    mutationFn: (id: string) => api.aiForgetThread(id),
    onSuccess: (_, id) => {
      if (id === thread) setThread(null);
      queryClient.invalidateQueries({ queryKey: ["ai", "threads"] });
    },
  });

  const changeMode = (next: AiMode) => {
    setMode(next);
    try {
      localStorage.setItem(MODE_STORAGE_KEY, next);
    } catch {
      // Ignore storage errors.
    }
  };

  const toggleRail = () => {
    setRailOpen((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(RAIL_STORAGE_KEY, next ? "1" : "0");
      } catch {
        // Ignore storage errors.
      }
      return next;
    });
  };

  useEffect(() => {
    if (!stream) {
      setStreamClockMs(0);
      return;
    }
    setStreamClockMs(Date.now() - stream.startedAt);
    const id = window.setInterval(() => {
      setStreamClockMs(Date.now() - stream.startedAt);
    }, 200);
    return () => window.clearInterval(id);
  }, [stream]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: stream ? "auto" : "smooth", block: "end" });
  }, [turns.data?.turns.length, stream?.text, stream?.tools.length]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const ready = status.data?.ready ?? false;
  const choices = useMemo(
    () => (status.data?.providers ?? []).filter((row) => row.set),
    [status.data?.providers],
  );
  const chosenProvider = (provider ?? status.data?.default ?? "claude") as AiProviderName;
  const activeModel = choices.find((row) => row.name === chosenProvider)?.model ?? "";

  const stopStreaming = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);

  const send = useCallback(
    async (question: string) => {
      const clean = question.trim();
      if (!clean || stream || !ready) return;

      const controller = new AbortController();
      abortRef.current = controller;
      const startedAt = Date.now();
      const originThread = thread;
      setStreamError(null);
      setLastElapsedMs(null);
      setDraft("");
      setStream({
        question: clean,
        targetThread: originThread,
        text: "",
        tools: [],
        startedAt,
      });

      let resolvedThread = originThread;
      let accumulatedText = "";
      const finishedTools: AiToolRun[] = [];
      let completed = false;

      try {
        await api.aiAskStream(
          {
            question: clean,
            thread: originThread ?? undefined,
            provider: chosenProvider,
            mode,
          },
          {
            signal: controller.signal,
            onEvent: (ev) => {
              if (ev.event === "meta") {
                resolvedThread = ev.data.thread;
                setStream((cur) => (cur ? { ...cur, targetThread: ev.data.thread } : cur));
              } else if (ev.event === "tool_start") {
                setStream((cur) =>
                  cur
                    ? {
                        ...cur,
                        tools: [...cur.tools, { name: ev.data.name, status: "running" }],
                      }
                    : cur,
                );
              } else if (ev.event === "tool_done") {
                finishedTools.push({ name: ev.data.name, ok: ev.data.ok, ms: ev.data.ms });
                setStream((cur) => {
                  if (!cur) return cur;
                  const nextTools = [...cur.tools];
                  const idx = nextTools.findIndex(
                    (t) => t.name === ev.data.name && t.status === "running",
                  );
                  if (idx !== -1) {
                    nextTools[idx] = {
                      name: ev.data.name,
                      status: ev.data.ok ? "done" : "error",
                      ms: ev.data.ms,
                    };
                  } else {
                    nextTools.push({
                      name: ev.data.name,
                      status: ev.data.ok ? "done" : "error",
                      ms: ev.data.ms,
                    });
                  }
                  return { ...cur, tools: nextTools };
                });
              } else if (ev.event === "delta") {
                accumulatedText += ev.data.text;
                setStream((cur) => (cur ? { ...cur, text: cur.text + ev.data.text } : cur));
              } else if (ev.event === "done") {
                completed = true;
                const finalThread = ev.data.thread;
                const ans = ev.data.answer;
                const elapsed = ev.data.elapsed_ms ?? ans.elapsed_ms ?? Date.now() - startedAt;
                resolvedThread = finalThread;
                setLastElapsedMs(elapsed);

                const nowIso = new Date().toISOString();
                const userTurn: AiTurn = {
                  id: startedAt,
                  role: "user",
                  text: clean,
                  tools: [],
                  provider: null,
                  model: null,
                  created_at: nowIso,
                };
                const assistantTurn: AiTurn = {
                  id: startedAt + 1,
                  role: "assistant",
                  text: ans.text || accumulatedText,
                  tools: ans.tools.length ? ans.tools : finishedTools,
                  provider: ans.provider,
                  model: ans.model,
                  created_at: nowIso,
                };

                queryClient.setQueryData<{ turns: AiTurn[] }>(
                  ["ai", "thread", finalThread],
                  (prev) => ({
                    turns: [...(prev?.turns ?? []), userTurn, assistantTurn],
                  }),
                );
                setThread(finalThread);
                setStream(null);
                void queryClient.invalidateQueries({ queryKey: ["ai", "threads"] });
              } else if (ev.event === "error") {
                throw new Error(ev.data.message || "The AI could not answer.");
              }
            },
          },
        );
        if (!completed && !controller.signal.aborted) {
          if (resolvedThread) setThread(resolvedThread);
          setStream(null);
          void queryClient.invalidateQueries({ queryKey: ["ai", "threads"] });
        }
      } catch (err) {
        if ((err as Error)?.name === "AbortError") {
          setStream(null);
          setDraft(clean);
          return;
        }
        setStream(null);
        setDraft(clean);
        setStreamError({ error: err, question: clean });
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }
    },
    [stream, ready, thread, chosenProvider, mode, queryClient],
  );

  const threadList = threads.data?.threads ?? [];
  const filteredThreads = useMemo(() => {
    const q = threadSearch.trim().toLowerCase();
    if (!q) return threadList;
    return threadList.filter((t) => (t.title || "conversation").toLowerCase().includes(q));
  }, [threadList, threadSearch]);

  const groupedThreads = useMemo(() => groupThreadsByDate(filteredThreads), [filteredThreads]);

  const shownTurns = turns.data?.turns ?? [];
  const lastUserTurn = useMemo(
    () => [...shownTurns].reverse().find((t) => t.role === "user"),
    [shownTurns],
  );
  const lastAssistantIndex = useMemo(() => {
    for (let i = shownTurns.length - 1; i >= 0; i -= 1) {
      if (shownTurns[i].role === "assistant") return i;
    }
    return -1;
  }, [shownTurns]);

  const startNewChat = () => {
    if (stream) stopStreaming();
    setStreamError(null);
    setThread(null);
    setMobileRailOpen(false);
  };

  const selectThread = (id: string) => {
    if (stream) stopStreaming();
    setStreamError(null);
    setThread(id);
    setMobileRailOpen(false);
  };

  const railContent = (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 space-y-2 border-b border-line p-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-semibold text-muted">History (30d)</span>
          <Button size="sm" variant="primary" onClick={startNewChat} title="Start a fresh chat">
            <Icon.Plus size={12} {...ICON} />
            New chat
          </Button>
        </div>
        <SearchInput
          value={threadSearch}
          onChange={setThreadSearch}
          placeholder="Search conversations…"
          className="w-full"
        />
      </div>

      <div className="scroll-area min-h-0 flex-1 p-2">
        {groupedThreads.length === 0 ? (
          <p className="px-2 py-4 text-center text-xs text-faint">
            {threadList.length === 0
              ? "Your past questions and answers stay here for 30 days."
              : "No conversations match that search."}
          </p>
        ) : (
          <div className="space-y-3">
            {groupedThreads.map((group) => (
              <div key={group.label}>
                <p className="px-2 pb-1 text-2xs font-semibold text-faint">{group.label}</p>
                <div className="space-y-0.5">
                  {group.items.map((row) => {
                    const active = row.thread === thread;
                    return (
                      <div
                        key={row.thread}
                        className={cx(
                          "group relative flex items-center gap-1 rounded-control px-2 py-1.5 text-sm",
                          active
                            ? "nav-active bg-accent-soft text-ink font-medium"
                            : "text-muted hover:bg-sunken hover:text-ink",
                        )}
                      >
                        <button
                          type="button"
                          className="press min-w-0 flex-1 text-left"
                          onClick={() => selectThread(row.thread)}
                        >
                          <span className="block truncate text-sm">
                            {row.title || "Untitled conversation"}
                          </span>
                          <span className="mt-0.5 flex items-center gap-1.5 text-2xs text-faint">
                            <RelativeTime value={row.updated_at} />
                            <span>·</span>
                            <span className="font-mono tabular-nums">
                              {Math.max(1, Math.ceil(row.turns / 2))}q
                            </span>
                          </span>
                        </button>
                        <IconButton
                          size="sm"
                          label="Delete this conversation"
                          className="opacity-0 group-hover:opacity-100 focus:opacity-100"
                          onClick={() => forget.mutate(row.thread)}
                        >
                          <Icon.Delete size={12} {...ICON} />
                        </IconButton>
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );

  return (
    <Page>
      <PageHeader
        title="Assistant"
        lead={
          <div className="flex min-w-0 items-center gap-2">
            <IconButton
              size="sm"
              label="Toggle conversation history"
              onClick={() => setMobileRailOpen((v) => !v)}
              className="md:hidden"
            >
              <Icon.History size={14} {...ICON} />
            </IconButton>
            <IconButton
              size="sm"
              label={railOpen ? "Hide conversation history" : "Show conversation history"}
              onClick={toggleRail}
              className="hidden md:inline-flex"
            >
              {railOpen ? (
                <Icon.CollapseSidebar size={14} {...ICON} />
              ) : (
                <Icon.ExpandSidebar size={14} {...ICON} />
              )}
            </IconButton>
            {activeModel && (
              <span className="hidden truncate rounded-control border border-line bg-sunken px-2 py-0.5 font-mono text-2xs text-muted lg:inline-block">
                {activeModel}
              </span>
            )}
          </div>
        }
        actions={
          <div className="flex flex-wrap items-center gap-1.5">
            <Segmented
              size="sm"
              ariaLabel="Response speed mode"
              value={mode}
              onChange={(next) => changeMode(next as AiMode)}
              options={[
                {
                  value: "fast",
                  label: "Fast",
                  title: "Low latency with streaming & light reasoning (~1–4s)",
                },
                {
                  value: "deep",
                  label: "Deep",
                  title: "Extended multi-step analysis with fuller output",
                },
              ]}
            />
            {choices.length > 1 && (
              <Segmented
                size="sm"
                ariaLabel="Which AI answers"
                value={chosenProvider}
                onChange={(next) => setProvider(next as AiProviderName)}
                options={choices.map((row) => ({
                  value: row.name,
                  label: row.label,
                  title: row.model,
                }))}
              />
            )}
            <Button size="sm" onClick={startNewChat} title="Start a new conversation">
              <Icon.Plus size={12} {...ICON} />
              <span className="hidden sm:inline">New</span>
            </Button>
          </div>
        }
      />

      <PageFill flush className="relative flex min-h-0 flex-1">
        {/* Desktop collapsible history sidebar */}
        {railOpen && (
          <aside className="hidden w-64 shrink-0 border-r border-line bg-surface md:block lg:w-72">
            {railContent}
          </aside>
        )}

        {/* Mobile slide-over history drawer */}
        {mobileRailOpen && (
          <>
            <div
              className="fixed inset-0 z-40 bg-scrim md:hidden"
              onClick={() => setMobileRailOpen(false)}
              aria-hidden="true"
            />
            <aside className="float fixed inset-y-0 left-0 z-50 w-72 border-r border-line bg-surface md:hidden">
              {railContent}
            </aside>
          </>
        )}

        {/* Main chat column */}
        <section className="flex min-w-0 flex-1 flex-col bg-app">
          <div className="scroll-area min-h-0 flex-1 px-3 py-4 sm:px-6">
            <div className="mx-auto flex max-w-3xl flex-col gap-3.5">
              {status.isError ? (
                <ErrorState error={status.error} onRetry={() => status.refetch()} />
              ) : status.data && !ready ? (
                <EmptyState
                  icon={<Icon.Assistant size={22} {...ICON} />}
                  title="AI is not set up on this site yet"
                  hint="The owner adds a Claude or Gemini key in App settings → AI."
                />
              ) : thread === null && !stream ? (
                <Starters onPick={(q) => void send(q)} />
              ) : turns.isLoading && shownTurns.length === 0 ? (
                <div className="panel p-4">
                  <SkeletonText lines={6} />
                </div>
              ) : (
                shownTurns.map((turn, idx) => (
                  <TurnView
                    key={turn.id}
                    turn={turn}
                    elapsedMs={idx === lastAssistantIndex ? lastElapsedMs : null}
                    onRetry={
                      idx === lastAssistantIndex && lastUserTurn && !stream
                        ? () => void send(lastUserTurn.text)
                        : undefined
                    }
                  />
                ))
              )}

              {stream && (
                <>
                  <Bubble mine text={stream.question} />
                  <StreamingAnswerCard stream={stream} elapsedMs={streamClockMs} />
                </>
              )}

              {streamError && !stream && (
                <ErrorState
                  error={streamError.error}
                  onRetry={() => void send(streamError.question)}
                />
              )}

              {!stream && ready && lastAssistantIndex !== -1 && (
                <div className="flex flex-wrap items-center gap-1.5 pt-1">
                  <span className="mr-1 text-2xs text-faint">Follow up:</span>
                  {FOLLOW_UPS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => void send(prompt)}
                      className="press rounded-control border border-line bg-surface px-2.5 py-1 text-xs text-muted hover:border-accent-line hover:text-ink"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              )}

              <div ref={scrollEndRef} />
            </div>
          </div>

          <Composer
            value={draft}
            onChange={setDraft}
            onSend={() => void send(draft)}
            onStop={stopStreaming}
            busy={Boolean(stream)}
            disabled={!ready}
            mode={mode}
            providerLabel={choices.find((row) => row.name === chosenProvider)?.label}
            modelName={activeModel}
          />
        </section>
      </PageFill>
    </Page>
  );
}

function Starters({ onPick }: { onPick: (question: string) => void }) {
  return (
    <div className="flex flex-col items-center gap-5 py-6 sm:py-8">
      <div className="flex flex-col items-center gap-2.5 text-center">
        <span className="flex size-11 items-center justify-center rounded-panel border border-accent-line bg-accent-soft text-accent">
          <Icon.Assistant size={20} {...ICON} />
        </span>
        <div>
          <h2 className="font-display text-lg font-extrabold text-ink">
            Ask anything about Saba Center
          </h2>
          <p className="mt-1 max-w-lg text-sm text-muted">
            Answers stream live from your database, sales ledger, buyer quotes, runs, and seller fleet — scoped to your permissions.
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-center gap-1.5 pt-0.5">
          <Pill value="Read-only" kind="plain" size="sm" tone="neutral" />
          <Pill value="Live snapshot" kind="plain" size="sm" tone="good" />
          <Pill value="Streaming" kind="plain" size="sm" tone="accent" />
          <Pill value="Masked phones" kind="plain" size="sm" tone="info" />
        </div>
      </div>

      <div className="grid w-full grid-cols-1 gap-3 sm:grid-cols-2">
        {STARTER_GROUPS.map((group) => (
          <div key={group.title} className="panel flex flex-col gap-1.5 p-3">
            <p className="text-xs font-semibold text-muted">{group.title}</p>
            <div className="flex flex-col gap-1.5">
              {group.items.map((item) => (
                <button
                  key={item.question}
                  type="button"
                  onClick={() => onPick(item.question)}
                  className="press flex items-start justify-between gap-2 rounded-control border border-line bg-sunken px-2.5 py-2 text-left hover:border-accent-line hover:bg-surface"
                >
                  <span className="min-w-0">
                    <span className="block text-sm font-medium text-ink">{item.label}</span>
                    <span className="mt-0.5 block truncate text-xs text-faint">
                      {item.question}
                    </span>
                  </span>
                  <Icon.ArrowRight size={13} {...ICON} className="mt-0.5 shrink-0 text-faint" />
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function StreamingAnswerCard({
  stream,
  elapsedMs,
}: {
  stream: StreamState;
  elapsedMs: number;
}) {
  const durationText = formatDurationMs(elapsedMs);
  return (
    <div
      role="status"
      className="panel flex flex-col gap-2.5 border-accent-line bg-surface p-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2 text-xs">
        <span className="flex items-center gap-2 font-medium text-ink">
          <Icon.Spinner size={13} {...ICON} className="animate-spin text-accent" />
          {stream.tools.some((t) => t.status === "running")
            ? "Checking live records…"
            : stream.text
              ? "Writing answer…"
              : "Thinking…"}
        </span>
        {durationText && (
          <span className="font-mono text-2xs tabular-nums text-faint">{durationText}</span>
        )}
      </div>

      {stream.tools.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          {stream.tools.map((t, index) => (
            <span
              key={`${t.name}-${index}`}
              className={cx(
                "inline-flex items-center gap-1.5 rounded-control border px-2 py-0.5 text-xs",
                t.status === "running"
                  ? "border-accent-line bg-accent-soft text-accent"
                  : t.status === "error"
                    ? "border-bad-line bg-bad-soft text-bad"
                    : "border-line bg-sunken text-muted",
              )}
            >
              {t.status === "running" ? (
                <Icon.Spinner size={11} {...ICON} className="animate-spin" />
              ) : t.status === "error" ? (
                <Icon.Fail size={11} {...ICON} />
              ) : (
                <Icon.Ok size={11} {...ICON} className="text-good" />
              )}
              <span>{toolLabel(t.name)}</span>
              {t.ms !== undefined && (
                <span className="font-mono text-2xs text-faint">{t.ms}ms</span>
              )}
            </span>
          ))}
        </div>
      )}

      {stream.text ? (
        <div className="space-y-2.5 text-base leading-relaxed text-ink">
          {blocks(stream.text).map((block, index) => (
            <BlockView key={index} block={block} />
          ))}
        </div>
      ) : (
        <SkeletonText lines={3} />
      )}
    </div>
  );
}

function TurnView({
  turn,
  elapsedMs,
  onRetry,
}: {
  turn: AiTurn;
  elapsedMs?: number | null;
  onRetry?: () => void;
}) {
  if (turn.role === "user") return <Bubble mine text={turn.text} />;
  return (
    <AnswerView
      answer={{
        text: turn.text,
        provider: (turn.provider ?? "claude") as AiProviderName,
        provider_label: turn.provider === "gemini" ? "Gemini" : "Claude",
        model: turn.model ?? "",
        tools: turn.tools,
        input_tokens: 0,
        output_tokens: 0,
        stopped: null,
        elapsed_ms: elapsedMs ?? null,
      }}
      onRetry={onRetry}
    />
  );
}

function Bubble({ text, mine }: { text: string; mine?: boolean }) {
  return (
    <div className={cx("flex", mine ? "justify-end" : "justify-start")}>
      <p
        className={cx(
          "max-w-[88%] whitespace-pre-wrap rounded-panel px-3.5 py-2.5 text-base leading-relaxed sm:max-w-[78%]",
          mine
            ? "bg-accent text-accent-ink"
            : "border border-line bg-sunken text-ink",
        )}
      >
        {text}
      </p>
    </div>
  );
}

/** An answer: rendered markdown blocks, tool provenance pills, copy/retry actions, and model metadata. */
export function AnswerView({
  answer,
  compact,
  onRetry,
}: {
  answer: AiAnswer;
  compact?: boolean;
  onRetry?: () => void;
}) {
  const stopped = stoppedWords(answer.stopped);
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timerRef.current), []);

  const copyAnswer = async () => {
    const ok = await writeClipboard(answer.text);
    if (!ok) return;
    setCopied(true);
    window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setCopied(false), 1800);
  };

  const durationLabel = formatDurationMs(answer.elapsed_ms);
  const chips = toolChips(answer.tools);

  return (
    <div
      className={cx(
        "flex flex-col gap-2.5",
        !compact && "panel bg-surface p-3.5",
      )}
    >
      <div className="space-y-2.5 text-base leading-relaxed text-ink">
        {blocks(answer.text).map((block, index) => (
          <BlockView key={index} block={block} />
        ))}
      </div>

      {stopped && <p className="text-sm text-warn">{stopped}</p>}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2 text-xs text-faint">
        <div className="flex flex-wrap items-center gap-1.5">
          {chips.map((chip) => (
            <Tooltip
              key={chip.name}
              tip={
                chip.ok
                  ? `Looked up ${chip.label}${chip.ms !== undefined ? ` in ${chip.ms}ms` : ""}`
                  : `${chip.label}: that lookup failed`
              }
            >
              <span
                className={cx(
                  "inline-flex items-center gap-1 rounded-control px-1.5 py-0.5",
                  chip.ok ? "bg-neutral-soft text-neutral" : "bg-bad-soft text-bad",
                )}
              >
                <Icon.Search size={10} {...ICON} />
                <span>{chip.label}</span>
                {chip.ms !== undefined && (
                  <span className="font-mono text-2xs">{chip.ms}ms</span>
                )}
              </span>
            </Tooltip>
          ))}
          {answer.model && (
            <Tooltip tip={answer.model}>
              <span className="inline-flex items-center gap-1.5 text-xs text-faint">
                <span>{answer.provider_label}</span>
                {durationLabel && (
                  <span className="font-mono tabular-nums">· {durationLabel}</span>
                )}
                {answer.input_tokens + answer.output_tokens > 0 && (
                  <span className="font-mono tabular-nums">
                    · {tokens(answer.input_tokens + answer.output_tokens)} tok
                  </span>
                )}
              </span>
            </Tooltip>
          )}
        </div>

        {!compact && (
          <div className="flex shrink-0 items-center gap-1">
            {onRetry && (
              <IconButton size="sm" label="Regenerate answer" onClick={onRetry}>
                <Icon.Reset size={12} {...ICON} />
              </IconButton>
            )}
            <IconButton
              size="sm"
              label={copied ? "Copied" : "Copy answer"}
              onClick={() => void copyAnswer()}
            >
              {copied ? (
                <Icon.CopyCheck size={12} {...ICON} className="text-good" />
              ) : (
                <Icon.Copy size={12} {...ICON} />
              )}
            </IconButton>
          </div>
        )}
      </div>
    </div>
  );
}

function BlockView({ block }: { block: Block }) {
  if (block.kind === "h") {
    return (
      <h3
        className={cx(
          "font-display font-bold text-ink",
          block.level === 2 ? "pt-1 text-md" : "text-base",
        )}
      >
        <Runs text={block.text} />
      </h3>
    );
  }
  if (block.kind === "p") {
    return (
      <p>
        <Runs text={block.text} />
      </p>
    );
  }
  if (block.kind === "code") {
    return (
      <div className="overflow-hidden rounded-control border border-line bg-sunken">
        {block.lang && (
          <div className="border-b border-line px-2.5 py-1 font-mono text-2xs text-faint">
            {block.lang}
          </div>
        )}
        <pre className="scroll-area overflow-x-auto p-2.5 font-mono text-xs leading-relaxed text-ink">
          <code>{block.text}</code>
        </pre>
      </div>
    );
  }
  if (block.kind === "table") {
    return (
      <div className="table-scroll overflow-x-auto rounded-control border border-line">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="border-b border-line bg-sunken font-semibold text-muted">
            <tr>
              {block.headers.map((h, i) => (
                <th key={i} className="whitespace-nowrap px-2.5 py-1.5">
                  <Runs text={h} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line bg-surface">
            {block.rows.map((row, ri) => (
              <tr key={ri}>
                {block.headers.map((_, ci) => (
                  <td key={ci} className="px-2.5 py-1.5 tabular-nums text-ink">
                    <Runs text={row[ci] ?? ""} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  const List = block.kind === "ul" ? "ul" : "ol";
  return (
    <List className={cx("space-y-1 pl-5", block.kind === "ul" ? "list-disc" : "list-decimal")}>
      {block.items.map((item, index) => (
        <li key={index}>
          <Runs text={item} />
        </li>
      ))}
    </List>
  );
}

function Runs({ text }: { text: string }) {
  return (
    <>
      {inlineRuns(text).map((run, index) =>
        run.kind === "bold" ? (
          <strong key={index} className="font-semibold text-ink">
            {run.text}
          </strong>
        ) : run.kind === "code" ? (
          <code
            key={index}
            className="rounded-control border border-line bg-sunken px-1 py-px font-mono text-xs text-ink"
          >
            {run.text}
          </code>
        ) : (
          <span key={index}>{run.text}</span>
        ),
      )}
    </>
  );
}

function Composer({
  value,
  onChange,
  onSend,
  onStop,
  busy,
  disabled,
  mode,
  providerLabel,
  modelName,
}: {
  value: string;
  onChange: (next: string) => void;
  onSend: () => void;
  onStop: () => void;
  busy: boolean;
  disabled: boolean;
  mode: AiMode;
  providerLabel?: string;
  modelName?: string;
}) {
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(160, Math.max(40, el.scrollHeight))}px`;
  }, [value]);

  useEffect(() => {
    if (!busy) box.current?.focus();
  }, [busy]);

  return (
    <div className="shrink-0 border-t border-line bg-surface px-3 py-2.5 sm:px-6 sm:py-3">
      <div className="mx-auto max-w-3xl space-y-1.5">
        <div className="flex items-end gap-2">
          <textarea
            ref={box}
            rows={1}
            value={value}
            disabled={disabled}
            maxLength={2000}
            placeholder={
              disabled
                ? "AI is not set up yet"
                : "Ask about sales, stock, prices, runs, or accounts…"
            }
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                if (!busy) onSend();
              } else if (event.key === "Escape" && busy) {
                event.preventDefault();
                onStop();
              }
            }}
            className={cx(textareaClass, "min-h-[40px] max-h-40 flex-1 resize-none py-2")}
          />
          {busy ? (
            <Button
              variant="danger"
              onClick={onStop}
              title="Stop generating (Esc)"
              aria-label="Stop"
            >
              <Icon.Stop size={14} {...ICON} />
              Stop
            </Button>
          ) : (
            <Button
              variant="primary"
              onClick={onSend}
              disabled={disabled || !value.trim()}
              title="Send message (Enter)"
              aria-label="Ask"
            >
              <Icon.Sell size={14} {...ICON} />
              <span className="hidden sm:inline">Send</span>
            </Button>
          )}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 text-2xs text-faint">
          <span>
            {mode === "fast" ? "Fast mode (low latency)" : "Deep mode (full reasoning)"}
            {providerLabel && modelName ? ` · ${providerLabel} (${modelName})` : ""}
            {" · Enter sends, Shift+Enter for newline"}
          </span>
          {value.length >= 1400 && (
            <span className={cx("font-mono tabular-nums", value.length >= 1900 && "text-warn")}>
              {value.length}/2000
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

export function problemText(error: unknown): string {
  return problemOf(error)?.detail ?? (error as Error)?.message ?? "Something went wrong.";
}
