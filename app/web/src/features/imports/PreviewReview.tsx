/**
 * The pre-scan, and the review it produces.
 *
 * The whole point of this step is that it costs no disk: the folder is read, every pair is
 * classified against inventory and open quarantine, and the exits are dialled with a real
 * SOCKS5 handshake — and **nothing is copied**. The answer to "what will this do?" arrives
 * before anything is done.
 *
 * **A folder of any size** (D264). The counts are of the whole folder. The rows are for
 * reading: the answer carries at most a thousand, those that need a person first, and says
 * how many it left out. Past forty-eight distinct exits a sample spread across the folder is
 * dialled, and the review says so — every exit is checked by the health scan after the import.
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
import {
  Button,
  Callout,
  EmptyState,
  Pill,
  Segmented,
  cx,
  plural,
  type Tone,
} from "../../components/ui";
import { emptyGroupSaid, rowsLeftOutSaid } from "./manyFolders";
import {
  EXIT_LABEL,
  PREVIEW_GROUPS,
  PREVIEW_LABEL,
  PREVIEW_TONE,
  Tile,
} from "./vocabulary";
import { Tooltip } from "../../components/tooltip";
import { ProviderBadge } from "../../components/provider";
import { DataTable } from "../../components/table";
import { Stepper } from "../../components/stepper";
import { shortReason } from "../../components/format";
import { uniqueKeys } from "../../components/uniqueKeys";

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
          <ProviderBadge provider={provider} />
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
  const leftOut = rowsLeftOutSaid(preview);
  /** Only a sample of the exits was dialled: the failing count is of the pairs behind those. */
  const sampled = (preview.exits_tried ?? 0) < (preview.exits ?? 0);
  const active = PREVIEW_GROUPS.find((entry) => entry.key === group);
  const shown = active
    ? preview.items.filter((item) => (active.statuses as readonly string[]).includes(item.status))
    : preview.items;
  // One stem can sit in two subfolders (the server pairs by folder and stem), so the stem
  // alone is not a key.
  const keyOf = uniqueKeys(shown, (item) => item.stem);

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
        <Callout tone="warn" compact>The folder changed since the scan — pre-scan again</Callout>
      ) : preview.new === 0 && preview.found > 0 ? (
        <Callout tone="neutral" compact>Nothing new — every number is already held or cannot be paired</Callout>
      ) : preview.found === 0 ? (
        <Callout tone="warn" compact>No .session + .json pairs in that folder</Callout>
      ) : (
        <Callout tone="good" compact>{plural(preview.new, "account")} ready to import · nothing copied yet</Callout>
      )}

      {preview.proxy_failing > 0 && (
        <Callout tone="bad" compact>
          {sampled
            ? `${preview.proxy_failing} would dial through an exit that is not answering — of the ${preview.exits_tried} exits tried, out of ${preview.exits}`
            : `${preview.proxy_failing} of ${preview.found} would dial through an exit that is not answering`}
        </Callout>
      )}
      {preview.twofa_protected > 0 && (
        <Callout tone="info" compact>
          {preview.twofa_protected} with a cloud password go to 2FA Waiting for the 7-day reset
        </Callout>
      )}
      {preview.twofa_wall > 0 && (
        <Callout tone="warn" compact>
          {preview.twofa_wall} saved at the password wall go to 2FA Waiting, undialled — the
          registrator&rsquo;s to finish, not sellable from here
        </Callout>
      )}
      {preview.twofa_timer > 0 && (
        <Callout tone="warn" compact>
          {preview.twofa_timer} mid-reset at the wall go to 2FA Waiting, undialled — on each
          row&rsquo;s date the registrator wipes the old account and re-registers the number
        </Callout>
      )}
      {preview.twofa_reregister > 0 && (
        <Callout tone="neutral" compact>
          {preview.twofa_reregister} already reset by the registrator — the number is free to
          register again; this session is dead and the fresh pair will re-import over it
        </Callout>
      )}
      {preview.incomplete > 0 && (
        <Callout tone="bad" compact>
          {preview.incomplete} sidecar{preview.incomplete === 1 ? "" : "s"} without API credentials go to quarantine
        </Callout>
      )}
      {preview.warnings.map((warning) => (
        <Tooltip key={warning} tip={warning}>
          <div>
            <Callout tone="warn" compact>
              {shortReason(warning)}
            </Callout>
          </div>
        </Tooltip>
      ))}

      {/* ------------------------------------------------------------ the pairs */}
      <div className="flex flex-wrap items-center gap-1.5">
        <Segmented
          size="sm"
          ariaLabel="Which pairs"
          value={group}
          onChange={(next) => setGroup(next)}
          options={[
            { value: "all", label: "All", count: preview.items.length + (preview.items_left_out ?? 0) },
            ...PREVIEW_GROUPS.map((entry) => ({
              value: entry.key,
              label: entry.label,
              count: counts[entry.key] ?? 0,
              tone: entry.tone as Tone,
            })),
          ]}
        />
        {Object.keys(preview.by_country).length > 0 && (
          <span className="ml-auto flex flex-wrap items-center gap-1.5 text-xs text-muted">
            {Object.entries(preview.by_country)
              .slice(0, 8)
              .map(([iso, count]) => (
                <Tooltip tip={`${countryName(iso)} — ${count} new`} key={iso}>
                  <span
                    className="inline-flex items-center gap-1 rounded-sm bg-surface px-1.5 py-0.5 ring-1 ring-line"
                  >
                    <Flag iso={iso} size={14} />
                    {iso.toUpperCase()} {count}
                  </span>
                </Tooltip>
              ))}
          </span>
        )}
      </div>

      {leftOut && <p className="text-sm text-muted">{leftOut}</p>}

      {/* Shrinks before the panel around it does. A fixed 280px on a short laptop screen put a
          scrollbar inside a scrollbar, and nesting two is how a list becomes unusable. */}
      <div className="h-[min(300px,36vh)] overflow-hidden rounded-control border border-line">
        <DataTable
          id="import-preview"
          rows={shown}
          getKey={keyOf}
          searchable={false}
          empty={
            <EmptyState
              compact
              title={emptyGroupSaid(
                active ? (counts[active.key] ?? 0) : preview.found,
                preview.items_left_out ?? 0,
              )}
            />
          }
          columns={[
            {
              key: "file",
              header: "File",
              grow: true,
              value: (item) => item.stem,
              render: (item) => <span className="font-mono text-xs text-ink">{item.stem}</span>,
            },
            {
              key: "number",
              header: "Number",
              width: "130px",
              value: (item) => item.phone_masked,
              render: (item) => <span className="font-mono text-xs text-muted">{item.phone_masked}</span>,
            },
            {
              key: "result",
              header: "Result",
              width: "150px",
              value: (item) => item.status,
              render: (item) => (
                <span className="flex items-center gap-1">
                  <Pill size="sm" kind="plain" value={PREVIEW_LABEL[item.status] ?? item.status} tone={PREVIEW_TONE[item.status] ?? "neutral"} />
                  {item.twofa_state === "protected" && (
                    <Pill size="sm" kind="plain" value="cloud password" tone="warn" title="Waits a week in 2FA Waiting after verification" />
                  )}
                  {item.twofa_state === "timer" && (
                    <Pill size="sm" kind="plain" value="reset running" tone="warn" title="At the password wall with the registrator's reset running; goes to 2FA Waiting undialled — the registrator re-registers the number on its date" />
                  )}
                  {item.twofa_state === "reregister" && (
                    <Pill size="sm" kind="plain" value="re-register" tone="neutral" title="The registrator's reset is complete: the number is free to register again; this session dials dead" />
                  )}
                  {item.twofa_state === "held" && (
                    <Pill size="sm" kind="plain" value="password held" tone="neutral" title="The sidecar carries the password" />
                  )}
                  {item.twofa_state === "wall" && (
                    <Pill size="sm" kind="plain" value="password wall" tone="bad" title="Never signed in; goes to 2FA Waiting undialled" />
                  )}
                </span>
              ),
            },
            {
              key: "detail",
              header: "Detail",
              width: "220px",
              value: (item) => item.detail ?? "",
              render: (item) => {
                const text = [item.detail, item.missing_recommended.length ? `no ${item.missing_recommended.join(", no ")}` : ""]
                  .filter(Boolean)
                  .join(" · ");
                return (
                  <Tooltip tip={text} whenClipped>
                    <span className="block truncate text-sm text-muted">{text}</span>
                  </Tooltip>
                );
              },
            },
            { key: "exit", header: "Exit", width: "180px", render: (item) => <ExitCell item={item} /> },
            {
              key: "country",
              header: "Country",
              width: "150px",
              value: (item) => item.country_name ?? item.country_iso ?? "",
              render: (item) =>
                item.country_iso ? (
                  <span className="inline-flex items-center gap-1.5 text-sm text-muted">
                    <Flag iso={item.country_iso} size={14} />
                    {item.country_name ?? countryName(item.country_iso)}
                  </span>
                ) : (
                  "—"
                ),
            },
          ]}
        />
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
  return <Stepper size="sm" steps={steps.map((label) => ({ label }))} current={-1} />;
}
