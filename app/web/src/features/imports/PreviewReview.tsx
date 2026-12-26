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
  EmptyState,
  Pill,
  Segmented,
  cx,
  type Tone,
} from "../../components/ui";
import { BatchCard } from "./BatchCard";
import { previewNotes, previewParts } from "./batchWords";
import { emptyGroupSaid, rowsLeftOutSaid } from "./manyFolders";
import {
  EXIT_LABEL,
  PREVIEW_GROUPS,
  PREVIEW_LABEL,
  PREVIEW_TONE,
} from "./vocabulary";
import { Tooltip } from "../../components/tooltip";
import { ProviderBadge } from "../../components/provider";
import { DataTable } from "../../components/table";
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

const number = (n: number) => n.toLocaleString("en-US");

const NOTE_TONE = { neutral: "text-faint", warn: "text-warn", bad: "text-bad" };

/** What the row's cloud password means for it, by the pre-scan's own word. */
const TWOFA: Record<string, { value: string; tone: Tone; title: string }> = {
  protected: { value: "cloud password", tone: "warn", title: "Waits a week in 2FA Waiting after it is checked" },
  timer: {
    value: "reset running",
    tone: "warn",
    title: "At the password wall with the registrator's reset running. Goes to 2FA Waiting undialled; the registrator registers the number again on its date",
  },
  reregister: {
    value: "re-register",
    tone: "neutral",
    title: "The registrator's reset is complete: the number is free to register again, and this session is dead",
  },
  held: { value: "password held", tone: "neutral", title: "Its .json carries the password" },
  wall: { value: "password wall", tone: "bad", title: "Never signed in. Goes to 2FA Waiting undialled" },
};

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
    two_numbers: preview.two_numbers ?? 0,
    incomplete: preview.incomplete,
    unreadable: preview.unreadable + preview.legacy,
  };
  const leftOut = rowsLeftOutSaid(preview);
  const notes = previewNotes(preview);
  const active = PREVIEW_GROUPS.find((entry) => entry.key === group);
  const shown = active
    ? preview.items.filter((item) => (active.statuses as readonly string[]).includes(item.status))
    : preview.items;
  // One stem can sit in two subfolders (the server pairs by folder and stem), so the stem
  // alone is not a key.
  const keyOf = uniqueKeys(shown, (item) => item.stem);

  return (
    <div className={cx("flex flex-col gap-3", stale && "opacity-60")}>
      <BatchCard
        tone={stale ? "warn" : preview.new > 0 ? "good" : preview.found === 0 ? "warn" : "neutral"}
        icon={
          stale || preview.found === 0 ? <Icon.Alert size={18} {...ICON} /> : <Icon.Ok size={18} {...ICON} />
        }
        title={
          preview.new > 0
            ? `${number(preview.new)} new ${preview.new === 1 ? "account" : "accounts"} ready to import`
            : preview.found > 0
              ? "Nothing new in this folder"
              : "No account files in this folder"
        }
        body={
          stale
            ? "The folder changed since the scan. Pre-scan it again"
            : preview.found === 0
              ? "An account is two files with one name: a .session and a .json"
              : "Nothing is copied yet"
        }
        parts={previewParts(preview)}
        // At the top, over the list: under it, the one button this step is for was past the fold.
        actions={
          <>
            <Button variant="ghost" onClick={onBack}>
              <Icon.ChevronLeft size={12} {...ICON} />
              Back
            </Button>
            <Button
              variant="primary"
              loading={busy}
              disabled={stale}
              title={stale ? "Pre-scan the current folder first" : "Copies the files, then checks each account with Telegram"}
              onClick={onImport}
            >
              <Icon.Imports size={12} {...ICON} />
              {preview.new > 0 ? `Import ${number(preview.new)} new` : "Import anyway"}
            </Button>
          </>
        }
      />

      {/* One list of what to know, each line in its own words. They were up to ten coloured bars,
          one under the other, and the one that mattered was the fifth. */}
      {notes.length > 0 && (
        <ul className="flex flex-col gap-1 text-sm">
          {notes.map((note) => (
            <li key={note.text} className="flex items-start gap-2">
              <Icon.Dot size={12} {...ICON} className={cx("mt-1 shrink-0", NOTE_TONE[note.tone])} />
              <span className="text-muted">{note.text}</span>
            </li>
          ))}
        </ul>
      )}

      {/* ------------------------------------------------------------ the pairs */}
      <div className="flex flex-wrap items-center gap-1.5">
        <Segmented
          size="sm"
          ariaLabel="Which pairs"
          value={group}
          onChange={(next) => setGroup(next)}
          options={[
            { value: "all", label: "All", count: preview.items.length + (preview.items_left_out ?? 0) },
            // Only the groups there are: a row of zeros is a row of buttons to nothing.
            ...PREVIEW_GROUPS.filter((entry) => (counts[entry.key] ?? 0) > 0).map((entry) => ({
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
          controls={false}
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
              key: "account",
              header: "Account",
              grow: true,
              width: "240px",
              value: (item) => `${item.phone_masked} ${item.stem} ${item.country_name ?? item.country_iso ?? ""}`,
              render: (item) => (
                <span className="flex min-w-0 items-center gap-2.5">
                  {item.country_iso ? <Flag iso={item.country_iso} size={16} /> : <span className="w-4" />}
                  <span className="min-w-0 leading-tight">
                    <span className="block truncate font-mono text-sm text-ink">{item.phone_masked || item.stem}</span>
                    <span className="block truncate text-xs text-muted">
                      {[item.country_iso ? (item.country_name ?? countryName(item.country_iso)) : "", item.stem]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </span>
                </span>
              ),
            },
            {
              key: "result",
              header: "Result",
              grow: true,
              width: "280px",
              value: (item) => item.status,
              render: (item) => {
                const text = [item.detail, item.missing_recommended.length ? `no ${item.missing_recommended.join(", no ")}` : ""]
                  .filter(Boolean)
                  .join(" · ");
                const twofa = TWOFA[item.twofa_state ?? ""];
                return (
                  <span className="flex min-w-0 flex-col gap-1">
                    <span className="flex items-center gap-1">
                      <Pill size="sm" kind="plain" value={PREVIEW_LABEL[item.status] ?? item.status} tone={PREVIEW_TONE[item.status] ?? "neutral"} />
                      {twofa && <Pill size="sm" kind="plain" value={twofa.value} tone={twofa.tone} title={twofa.title} />}
                    </span>
                    {text && (
                      <Tooltip tip={text} whenClipped>
                        <span className="block truncate text-xs text-muted">{text}</span>
                      </Tooltip>
                    )}
                  </span>
                );
              },
            },
            { key: "exit", header: "Exit", width: "220px", render: (item) => <ExitCell item={item} /> },
          ]}
        />
      </div>

    </div>
  );
}
