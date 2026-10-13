/**
 * The pre-scan, and the review it produces.
 *
 * The whole point of this step is that it costs a second and no disk: the folder is read,
 * every pair is classified against inventory and open quarantine, and every distinct exit is
 * dialled with a real SOCKS5 handshake — and **nothing is copied**. The answer to "what will
 * this do?" arrives before anything is done.
 *
 * There is deliberately no separate *Confirm* screen after this. An import is not
 * destructive — files are copied and never moved (**B20**), duplicates are a normal outcome
 * (**B1**) — so a second page saying the same numbers back would be a click that buys
 * nothing. What a confirm step is *for* lives here instead: the counts, what will be skipped
 * and why, and a plain statement of what happens after the button.
 */

import { useState } from "react";

import type { ImportPreview, ImportPreviewItem } from "../../api/client";
import { countryName } from "../../components/countries";
import { Flag } from "../../components/flag";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Callout, Pill, cx } from "../../components/ui";
import {
  EXIT_LABEL,
  PREVIEW_GROUPS,
  PREVIEW_LABEL,
  PREVIEW_TONE,
  Tile,
} from "./vocabulary";
import { Tooltip } from "../../components/tooltip";

/** One pair's exit: `host:port` and what it answered when we dialled Telegram through it. */
function ExitCell({ item }: { item: ImportPreviewItem }) {
  if (!item.proxy_code) return <span className="text-xs text-faint">—</span>;
  const ok = item.proxy_code === "reachable";
  const provider =
    item.proxy_provider ||
    (item.proxy_label?.includes("nodemaven")
      ? "nodemaven"
      : item.proxy_label?.includes("kookeey")
        ? "kookeey"
        : item.proxy_label?.includes("oxylabs")
          ? "oxylabs"
          : undefined);
  return (
    <Tooltip tip={item.proxy_detail ?? undefined}>
      <span className="flex flex-col gap-0.5">
        <span className="inline-flex items-center gap-1.5">
          <Pill
            size="sm"
            kind="plain"
            tone={ok ? "good" : "bad"}
            value={EXIT_LABEL[item.proxy_code] ?? item.proxy_code}
          />
          {provider && provider !== "none" && (
            <span
              className={cx(
                "rounded px-1 text-[9px] font-semibold uppercase tracking-wider",
                provider === "nodemaven"
                  ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20"
                  : provider === "kookeey"
                    ? "bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20"
                    : "bg-sunken text-muted border border-line",
              )}
            >
              {provider}
            </span>
          )}
        </span>
        {item.proxy_label && (
          <span className="font-mono text-xs text-faint">{item.proxy_label}</span>
        )}
      </span>
    </Tooltip>
  );
}

export function PreviewReview({
  preview,
  stale,
  busy,
  onImport,
  onBack,
}: {
  preview: ImportPreview;
  /** The folder box has been edited since this scan. The numbers are about a different path. */
  stale: boolean;
  busy: boolean;
  onImport: () => void;
  onBack: () => void;
}) {
  const [group, setGroup] = useState<string>("all");

  const counts: Record<string, number> = {
    new: preview.new,
    duplicate: preview.duplicates,
    orphan: preview.orphans,
    incomplete: preview.incomplete,
    unreadable: preview.unreadable + preview.legacy,
  };
  const attention = preview.orphans + preview.incomplete + preview.unreadable;
  const active = PREVIEW_GROUPS.find((entry) => entry.key === group);
  const shown = active
    ? preview.items.filter((item) => (active.statuses as readonly string[]).includes(item.status))
    : preview.items;

  return (
    <div className={cx("flex flex-col gap-3", stale && "opacity-60")}>
      {/* ------------------------------------------------------------ the counts */}
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        <Tile label="Pairs found" value={preview.found} sub="everything the folder holds" />
        <Tile
          label="New"
          value={preview.new}
          tone={preview.new ? "good" : "faint"}
          sub={
            preview.resolves_orphans > 0
              ? `${preview.resolves_orphans} completes a pair already waiting`
              : "would enter stock"
          }
        />
        <Tile
          label="Already held"
          value={preview.duplicates}
          tone={preview.duplicates ? "neutral" : "faint"}
          sub="skipped, not an error"
        />
        <Tile
          label="Needs attention"
          value={attention}
          tone={attention ? "warn" : "faint"}
          sub="would go to quarantine"
        />
      </div>

      {/* ------------------------------------------------------------ the verdict */}
      {stale ? (
        <Callout tone="warn" compact>
          These numbers are for a different folder — the path has changed since the scan. Pre-scan
          again before importing.
        </Callout>
      ) : preview.new === 0 && preview.found > 0 ? (
        <Callout tone="neutral" compact>
          Nothing new here — every number is already held or cannot be paired. Importing is harmless
          and changes nothing.
        </Callout>
      ) : preview.found === 0 ? (
        <Callout tone="warn" compact>
          No <span className="font-mono">.session</span> / <span className="font-mono">.json</span>{" "}
          pairs in that folder. Check the path, or point at the folder that holds the files rather
          than at its parent.
        </Callout>
      ) : (
        <Callout tone="good" compact>
          Pre-scan complete. <strong>{preview.new}</strong>{" "}
          {preview.new === 1 ? "account is" : "accounts are"} eligible for import. Nothing has been
          copied yet.
        </Callout>
      )}

      {preview.proxy_failing > 0 && (
        <Callout tone="bad" compact>
          <strong>{preview.proxy_failing}</strong> of {preview.found} would dial through an exit that
          is not answering. Importing still works — the files are taken into the vault either way —
          but nothing can be verified or sold until the exit does, and a dead exit spends accounts
          silently.
        </Callout>
      )}
      {/* Said before the import, not read off a tab a week later. A registrator that wrote
          `twofa_protected` knows the number has a cloud password and did not hand it over;
          such a number imports and verifies like the rest, then spends about seven days in
          2FA Waiting while Telegram's reset runs (D84) — with nothing for the operator to do,
          which is the half worth saying. */}
      {preview.twofa_protected > 0 && (
        <Callout tone="info" compact>
          <strong>{preview.twofa_protected}</strong>{" "}
          {preview.twofa_protected === 1 ? "carries" : "carry"} a cloud password the registrator
          did not hand over. {preview.twofa_protected === 1 ? "It goes" : "They go"} straight to
          2FA Waiting, without being dialled, and{" "}
          {preview.twofa_protected === 1 ? "waits" : "wait"} about a week there while Telegram
          removes the password — nothing to click.
        </Callout>
      )}
      {/* The registrator's own word, read before the copy (§240): a session it saved *at* the
          cloud-password wall never signed in. It used to be dialled and filed dead; since
          todo.md §3 it goes straight to 2FA Waiting, undialled, and this says so first. */}
      {preview.twofa_wall > 0 && (
        <Callout tone="warn" compact>
          <strong>{preview.twofa_wall}</strong> {preview.twofa_wall === 1 ? "was" : "were"} saved at
          the cloud-password wall — the registrator never got past it and never signed in.{" "}
          {preview.twofa_wall === 1 ? "It goes" : "They go"} straight to 2FA Waiting, without
          being dialled, and {preview.twofa_wall === 1 ? "stays" : "stay"} there: a password
          reset needs a signed-in session, so only the password itself can open{" "}
          {preview.twofa_wall === 1 ? "it" : "them"}.
        </Callout>
      )}
      {preview.incomplete > 0 && (
        <Callout tone="bad" compact>
          <strong>{preview.incomplete}</strong> sidecar{preview.incomplete === 1 ? " is" : "s are"}{" "}
          missing the API credentials, so no Telegram client could ever be built for{" "}
          {preview.incomplete === 1 ? "it" : "them"}. {preview.incomplete === 1 ? "It goes" : "They go"}{" "}
          to quarantine rather than into inventory, and can be resolved later if a complete sidecar
          arrives.
        </Callout>
      )}
      {preview.warnings.map((warning) => (
        <Callout key={warning} tone="warn" compact>
          {warning}
        </Callout>
      ))}

      {/* ------------------------------------------------------------ the pairs */}
      <div className="flex flex-wrap items-center gap-1.5">
        <GroupChip
          label="All"
          count={preview.items.length}
          active={group === "all"}
          onClick={() => setGroup("all")}
        />
        {PREVIEW_GROUPS.map((entry) => (
          <GroupChip
            key={entry.key}
            label={entry.label}
            count={counts[entry.key] ?? 0}
            tone={entry.tone as ChipTone}
            active={group === entry.key}
            onClick={() => setGroup(group === entry.key ? "all" : entry.key)}
          />
        ))}
        {Object.keys(preview.by_country).length > 0 && (
          <span className="ml-auto flex flex-wrap items-center gap-1.5 text-xs text-muted">
            {Object.entries(preview.by_country)
              .slice(0, 8)
              .map(([iso, count]) => (
                <Tooltip tip={`${countryName(iso)} — ${count} new`} key={iso}>
                  <span
                    className="inline-flex items-center gap-1 rounded bg-surface px-1.5 py-0.5 ring-1 ring-line"
                  >
                    <Flag iso={iso} size={14} />
                    {iso.toUpperCase()} {count}
                  </span>
                </Tooltip>
              ))}
          </span>
        )}
      </div>

      {/* Shrinks before the panel around it does. A fixed 280px on a short laptop screen put a
          scrollbar inside a scrollbar, and nesting two is how a list becomes unusable. */}
      <div className="scroll-area max-h-[min(280px,32vh)] rounded-[7px] border border-line">
        <table className="w-full min-w-[620px] border-collapse">
          <thead className="thead sticky top-0 z-10">
            <tr>
              <th className="border-b border-line px-3 py-1.5 text-left">File</th>
              <th className="w-[120px] border-b border-line px-3 py-1.5 text-left">Number</th>
              <th className="w-[132px] border-b border-line px-3 py-1.5 text-left">Result</th>
              <th className="border-b border-line px-3 py-1.5 text-left">Detail</th>
              <th className="w-[170px] border-b border-line px-3 py-1.5 text-left">Exit</th>
              <th className="w-[150px] border-b border-line px-3 py-1.5 text-left">Country</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((item, index) => (
              <tr
                key={`${item.stem}-${index}`}
                className="row-hover border-b border-line bg-surface last:border-0"
              >
                <td className="px-3 py-1 font-mono text-xs text-ink">{item.stem}</td>
                <td className="px-3 py-1 font-mono text-xs text-muted">{item.phone_masked}</td>
                <td className="px-3 py-1">
                  <span className="flex flex-col items-start gap-0.5">
                    <Pill
                      size="sm"
                      kind="plain"
                      value={PREVIEW_LABEL[item.status] ?? item.status}
                      tone={PREVIEW_TONE[item.status] ?? "neutral"}
                    />
                    {/* The sidecar's word on a cloud password, beside the result rather than in
                        the detail column, because it is a state the eye scans a column for. */}
                    {item.twofa_state === "protected" && (
                      <Pill
                        size="sm"
                        kind="plain"
                        value="cloud password"
                        tone="warn"
                        title="The registrator says a cloud password stands and did not hand it over. After verification this number waits about a week in 2FA Waiting while Telegram removes it — on its own."
                      />
                    )}
                    {item.twofa_state === "held" && (
                      <Pill
                        size="sm"
                        kind="plain"
                        value="password held"
                        tone="neutral"
                        title="The sidecar carries the cloud password. Sellable as it is; the drawer reveals it for a buyer that asks."
                      />
                    )}
                    {item.twofa_state === "wall" && (
                      <Pill
                        size="sm"
                        kind="plain"
                        value="password wall"
                        tone="bad"
                        title="The registrator saved this session at the cloud-password wall and never signed in. It goes straight to 2FA Waiting, without being dialled; only its password can open it."
                      />
                    )}
                  </span>
                </td>
                <td className="px-3 py-1 text-sm text-muted">
                  {item.detail}
                  {item.missing_recommended.length > 0 && (
                    <span className="ml-1.5 text-xs text-warn">
                      no {item.missing_recommended.join(", no ")}
                    </span>
                  )}
                </td>
                <td className="px-3 py-1">
                  <ExitCell item={item} />
                </td>
                <td className="px-3 py-1 text-sm text-muted">
                  {item.country_iso ? (
                    <span className="inline-flex items-center gap-1.5">
                      <Flag iso={item.country_iso} size={14} />
                      {item.country_name ?? countryName(item.country_iso)}
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
              </tr>
            ))}
            {shown.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-center text-sm text-faint">
                  Nothing in this group.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* ------------------------------------------------- what the button does */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
        <WhatHappensNext />
        <div className="flex items-center gap-2">
          <Button variant="ghost" onClick={onBack}>
            <Icon.ChevronLeft size={12} {...ICON} />
            Back
          </Button>
          <Button
            variant="primary"
            loading={busy}
            disabled={stale}
            title={stale ? "Pre-scan the current folder first" : undefined}
            onClick={onImport}
          >
            <Icon.Imports size={12} {...ICON} />
            {preview.new > 0 ? `Import ${preview.new} new` : "Import anyway"}
          </Button>
        </div>
      </div>
    </div>
  );
}

/** The pipeline the button starts, named once so it is not a surprise. */
function WhatHappensNext() {
  const steps = ["Copy files", "Create records", "Dial each account", "Quarantine refusals", "Report"];
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
      <span className="text-faint">Next:</span>
      {steps.map((step, index) => (
        <span key={step} className="flex items-center gap-1.5">
          <span className="rounded-[5px] border border-line bg-sunken px-1.5 py-0.5">{step}</span>
          {index < steps.length - 1 && <Icon.ChevronRight size={11} {...ICON} className="text-faint" />}
        </span>
      ))}
    </div>
  );
}

type ChipTone = "good" | "warn" | "bad" | "neutral";

function GroupChip({
  label,
  count,
  tone,
  active,
  onClick,
}: {
  label: string;
  count: number;
  tone?: ChipTone;
  active: boolean;
  onClick: () => void;
}) {
  const figure = {
    good: "text-good",
    warn: "text-warn",
    bad: "text-bad",
    neutral: "text-muted",
  }[tone ?? "neutral"];
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={cx(
        "press inline-flex h-[26px] items-center gap-1.5 rounded-full border px-2.5 text-sm",
        active
          ? "border-accent-line bg-accent-soft text-accent"
          : "border-line bg-surface text-muted hover:border-line-strong hover:text-ink",
      )}
    >
      <span className={cx("font-mono font-semibold tabular-nums", active ? "" : count ? figure : "text-faint")}>
        {count}
      </span>
      {label}
    </button>
  );
}
