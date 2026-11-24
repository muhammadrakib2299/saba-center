/**
 * The assistant, on center.sabamobela.com (D221): ask in your own words; it answers by looking
 * things up with this site's own reads, with your permissions, and says which it used.
 *
 * Read-only: it starts, sells or changes nothing, and names the button when an action would
 * help. A conversation is yours alone, kept 30 days, and gone when you delete it. The site's
 * only (`onAServer.ts`); `ai.use`.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { api } from "../../api/client";
import type { AiAnswer, AiProviderName, AiTurn } from "../../api/client";
import { cx } from "../../components/cx";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  EmptyState,
  ErrorState,
  IconButton,
  Page,
  PageFill,
  PageHeader,
  RelativeTime,
  Segmented,
  SkeletonText,
  problemOf,
  textareaClass,
} from "../../components/ui";
import { Tooltip } from "../../components/tooltip";
import { STARTERS, type Block, blocks, boldRuns, stoppedWords, toolChips, tokens } from "./aiView";

export function AssistantPage() {
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["ai", "status"], queryFn: api.aiStatus, staleTime: 60_000 });
  const threads = useQuery({ queryKey: ["ai", "threads"], queryFn: api.aiThreads });
  const [thread, setThread] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [provider, setProvider] = useState<AiProviderName | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const turns = useQuery({
    queryKey: ["ai", "thread", thread],
    queryFn: () => api.aiThread(thread as string),
    enabled: thread !== null,
  });
  const ask = useMutation({
    mutationFn: (question: string) =>
      api.aiAsk({ question, thread: thread ?? undefined, provider: provider ?? undefined }),
    onMutate: (question) => setPending(question),
    onSuccess: (asked) => {
      setThread(asked.thread);
      setDraft("");
      queryClient.invalidateQueries({ queryKey: ["ai", "thread", asked.thread] });
      queryClient.invalidateQueries({ queryKey: ["ai", "threads"] });
    },
    onSettled: () => setPending(null),
  });
  const forget = useMutation({
    mutationFn: (id: string) => api.aiForgetThread(id),
    onSuccess: (_, id) => {
      if (id === thread) setThread(null);
      queryClient.invalidateQueries({ queryKey: ["ai", "threads"] });
    },
  });

  const ready = status.data?.ready ?? false;
  const choices = (status.data?.providers ?? []).filter((row) => row.set);
  const chosen = provider ?? status.data?.default ?? "claude";
  const send = (question: string) => {
    const clean = question.trim();
    if (clean && !ask.isPending) ask.mutate(clean);
  };

  return (
    <Page>
      <PageHeader
        title="Assistant"
        actions={
          <>
            {choices.length > 1 && (
              <Segmented
                size="sm"
                ariaLabel="Which AI answers"
                value={chosen}
                onChange={(next) => setProvider(next)}
                options={choices.map((row) => ({ value: row.name, label: row.label, title: row.model }))}
              />
            )}
            <Button size="sm" onClick={() => setThread(null)} title="Start a new conversation">
              <Icon.Plus {...ICON} />
              New
            </Button>
          </>
        }
      />
      <PageFill flush className="flex min-h-0 flex-1">
        <aside className="hidden w-60 shrink-0 flex-col border-r border-line bg-surface md:flex">
          <div className="scroll-area min-h-0 flex-1 overflow-y-auto p-2">
            {(threads.data?.threads ?? []).map((row) => (
              <div
                key={row.thread}
                className={cx(
                  "group flex items-center gap-1 rounded-control px-2 py-1.5 text-sm",
                  row.thread === thread ? "bg-accent-soft text-ink" : "text-muted hover:bg-sunken hover:text-ink",
                )}
              >
                <button type="button" className="press min-w-0 flex-1 text-left" onClick={() => setThread(row.thread)}>
                  <span className="block truncate">{row.title || "A conversation"}</span>
                  <span className="block text-xs text-faint">
                    <RelativeTime value={row.updated_at} />
                  </span>
                </button>
                <IconButton
                  label="Delete this conversation"
                  className="opacity-0 group-hover:opacity-100"
                  onClick={() => forget.mutate(row.thread)}
                >
                  <Icon.Delete size={13} {...ICON} />
                </IconButton>
              </div>
            ))}
            {threads.data && threads.data.threads.length === 0 && (
              <p className="px-2 py-3 text-sm text-faint">Your conversations appear here for 30 days.</p>
            )}
          </div>
        </aside>
        <section className="flex min-w-0 flex-1 flex-col">
          <div className="scroll-area min-h-0 flex-1 overflow-y-auto px-4 py-4">
            <div className="mx-auto flex max-w-3xl flex-col gap-3">
              {status.isError ? (
                <ErrorState error={status.error} onRetry={() => status.refetch()} />
              ) : status.data && !ready ? (
                <EmptyState
                  icon={<Icon.Assistant size={22} {...ICON} />}
                  title="AI is not set up on this site yet"
                  hint="The owner adds a Claude or Gemini key in App settings → AI."
                />
              ) : thread === null && !pending ? (
                <Starters onPick={send} />
              ) : turns.isLoading ? (
                <SkeletonText lines={6} />
              ) : (
                (turns.data?.turns ?? []).map((turn) => <TurnView key={turn.id} turn={turn} />)
              )}
              {pending && (
                <>
                  <Bubble mine text={pending} />
                  <div role="status" className="flex items-center gap-2 text-sm text-muted">
                    <Icon.Assistant size={14} {...ICON} className="text-accent" />
                    Looking things up…
                  </div>
                </>
              )}
              {ask.isError && (
                <ErrorState error={ask.error} onRetry={() => draft && send(draft)} />
              )}
            </div>
          </div>
          <Composer
            value={draft}
            onChange={setDraft}
            onSend={() => send(draft)}
            busy={ask.isPending}
            disabled={!ready}
          />
        </section>
      </PageFill>
    </Page>
  );
}

function Starters({ onPick }: { onPick: (question: string) => void }) {
  return (
    <div className="flex flex-col items-center gap-4 py-10 text-center">
      <span className="flex size-11 items-center justify-center rounded-full bg-accent-soft text-accent">
        <Icon.Assistant size={20} {...ICON} />
      </span>
      <div>
        <p className="font-display text-md font-extrabold text-ink">Ask about the business</p>
        <p className="text-sm text-muted">It looks things up here, with your permissions, and changes nothing.</p>
      </div>
      <div className="grid w-full max-w-xl gap-2 sm:grid-cols-2">
        {STARTERS.map((question) => (
          <button
            key={question}
            type="button"
            onClick={() => onPick(question)}
            className="press rounded-control border border-line bg-surface px-3 py-2 text-left text-sm text-ink hover:border-accent"
          >
            {question}
          </button>
        ))}
      </div>
    </div>
  );
}

function TurnView({ turn }: { turn: AiTurn }) {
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
      }}
    />
  );
}

function Bubble({ text, mine }: { text: string; mine?: boolean }) {
  return (
    <div className={cx("flex", mine ? "justify-end" : "justify-start")}>
      <p
        className={cx(
          "max-w-[85%] whitespace-pre-wrap rounded-panel px-3 py-2 text-base",
          mine ? "bg-accent text-accent-ink" : "bg-sunken text-ink",
        )}
      >
        {text}
      </p>
    </div>
  );
}

/** An answer: its text drawn as paragraphs and lists, the lookups it made, who wrote it. */
export function AnswerView({ answer, compact }: { answer: AiAnswer; compact?: boolean }) {
  const stopped = stoppedWords(answer.stopped);
  return (
    <div className={cx("flex flex-col gap-2", !compact && "rounded-panel border border-line bg-surface p-3")}>
      <div className="space-y-2 text-base leading-relaxed text-ink">
        {blocks(answer.text).map((block, index) => (
          <BlockView key={index} block={block} />
        ))}
      </div>
      {stopped && <p className="text-sm text-warn">{stopped}</p>}
      <div className="flex flex-wrap items-center gap-1.5 text-xs text-faint">
        {toolChips(answer.tools).map((chip) => (
          <Tooltip key={chip.name} tip={chip.ok ? `Looked up: ${chip.label}` : `${chip.label}: that lookup failed`}>
            <span
              className={cx(
                "inline-flex items-center gap-1 rounded-control px-1.5 py-0.5",
                chip.ok ? "bg-neutral-soft text-neutral" : "bg-bad-soft text-bad",
              )}
            >
              <Icon.Search size={11} {...ICON} />
              {chip.label}
            </span>
          </Tooltip>
        ))}
        {answer.model && (
          <Tooltip tip={answer.model}>
            <span className="ml-auto">
              {answer.provider_label}
              {answer.input_tokens + answer.output_tokens > 0 && ` · ${tokens(answer.input_tokens + answer.output_tokens)} tokens`}
            </span>
          </Tooltip>
        )}
      </div>
    </div>
  );
}

function BlockView({ block }: { block: Block }) {
  if (block.kind === "p") return <p><Runs text={block.text} /></p>;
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
      {boldRuns(text).map((run, index) => (run.bold ? <strong key={index}>{run.text}</strong> : <span key={index}>{run.text}</span>))}
    </>
  );
}

function Composer({
  value,
  onChange,
  onSend,
  busy,
  disabled,
}: {
  value: string;
  onChange: (next: string) => void;
  onSend: () => void;
  busy: boolean;
  disabled: boolean;
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!busy) box.current?.focus();
  }, [busy]);
  return (
    <div className="shrink-0 border-t border-line bg-surface px-4 py-3">
      <div className="mx-auto flex max-w-3xl items-end gap-2">
        <textarea
          ref={box}
          rows={1}
          value={value}
          disabled={disabled}
          maxLength={2000}
          placeholder={disabled ? "AI is not set up yet" : "Ask about sales, stock, prices, runs…"}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              onSend();
            }
          }}
          className={cx(textareaClass, "min-h-[40px] flex-1 resize-none")}
        />
        <Button
          variant="primary"
          onClick={onSend}
          loading={busy}
          disabled={disabled || !value.trim()}
          title="Ask (Enter)"
          aria-label="Ask"
        >
          <Icon.Sell {...ICON} />
        </Button>
      </div>
    </div>
  );
}

export function problemText(error: unknown): string {
  return problemOf(error)?.detail ?? (error as Error)?.message ?? "Something went wrong.";
}
