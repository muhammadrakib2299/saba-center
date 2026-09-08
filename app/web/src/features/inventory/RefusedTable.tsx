/**
 * The numbers Telegram refused — dead stock, on a screen at last.
 *
 * **D41** takes custody of every readable pair and then lets Telegram decide. A session it
 * refuses is not inventory: the pair goes to `data/quarantine/` with the verdict on it and
 * the account row is removed, which is the right call for every total the operator reads —
 * a revoked session is not stock and counting it as stock is what made 31 of 50 accounts on
 * the operator's laptop a lie.
 *
 * What that left was a population with no screen. Thirty-eight numbers on the operator's own
 * machine had been taken in, dialled and refused, and the only place they appeared was the
 * Imports page's *Dead & broken* list — which showed **files**: a `.session` and a `.json`
 * per number, so every number was there twice, under a filename, with no country and nothing
 * to sort by.
 *
 * They belong here, beside the fates the operator sets by hand, because the question is the
 * same one — *what happened to this number* — and only the answer's author differs. The two
 * are kept in separate tabs for exactly that reason: a fate is a judgement and can be undone;
 * a refusal is Telegram's and cannot.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type RefusedNumber } from "../../api/client";
import { countryName } from "../../components/countries";
import { Flag } from "../../components/flag";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column, type QuickFilter } from "../../components/table";
import {
  Button,
  CopyButton,
  Drawer,
  EmptyState,
  Pill,
  RelativeTime,
  Row,
  dayLabel,
  timeLabel,
} from "../../components/ui";
import { useToast } from "../../components/toast";

/** Telegram's two verdicts, which mean different things commercially: a revoked session may
 *  sit on a perfectly good number, a ban does not. */
const VERDICT: Record<string, { label: string; tone: "bad" | "warn"; why: string }> = {
  dead_session: {
    label: "dead session",
    tone: "warn",
    why: "Telegram refused the authorisation behind these files. The number itself may be fine — a re-registration would import and be asked again.",
  },
  banned_account: {
    label: "banned",
    tone: "bad",
    why: "Telegram says the account is banned. Unlike a revoked session, this is about the number.",
  },
};

function verdictOf(reason: string) {
  return VERDICT[reason] ?? { label: reason.replace(/_/g, " "), tone: "bad" as const, why: "" };
}

export function RefusedTable({
  search,
  onSearch,
  quick,
}: {
  search: string;
  onSearch: (next: string) => void;
  /** The Inventory tab bar, so leaving this view is where entering it was. */
  quick: QuickFilter;
}) {
  const refused = useQuery({
    queryKey: ["refused", search],
    queryFn: () => api.refusedNumbers({ q: search || undefined, limit: 500 }),
  });
  const rows = refused.data?.items ?? [];
  const [open, setOpen] = useState<RefusedNumber | null>(null);

  const columns: Column<RefusedNumber>[] = [
    {
      key: "number",
      /* Number and country in one cell, the way the sellable table reads them.
         They were two columns and a third for the import, which is three column headers for
         one answer: *which number is this, and where did it come from*. The number leads
         because it is what you search for and copy; the country and the delivery sit under it
         in the quiet type, and the import id is a link back to the report that took it in. */
      header: "Number",
      width: "300px",
      required: true,
      grow: true,
      value: (row) => `${row.phone ?? ""} ${row.country_iso ?? ""} ${row.import_id ?? ""}`,
      render: (row) => (
        <span className="flex items-center gap-2.5">
          <Flag iso={row.country_iso} size={20} />
          <span className="min-w-0">
            <span className="block truncate font-mono text-[12.5px] leading-tight text-ink">
              +{row.phone}
            </span>
            <span className="block truncate text-[11px] leading-tight text-faint">
              {row.country_iso ? countryName(row.country_iso) : "country not known"}
              {row.import_id ? (
                <>
                  {" · "}
                  <span
                    className="font-mono"
                    title={row.import_path ? `Taken in from ${row.import_path}` : undefined}
                  >
                    import #{row.import_id}
                  </span>
                </>
              ) : null}
            </span>
          </span>
        </span>
      ),
    },
    {
      key: "reason",
      header: "Telegram said",
      width: "132px",
      filter: "select",
      value: (row) => row.reason,
      render: (row) => {
        const verdict = verdictOf(row.reason);
        return (
          <Pill value={verdict.label} kind="plain" size="sm" tone={verdict.tone} title={verdict.why} />
        );
      },
    },
    {
      key: "note",
      header: "Note",
      grow: true,
      width: "300px",
      /* Written at the moment of rejection, in Telegram's own words, by `reject_account`. It
         has been in the database since D41 and on no screen until now — and a note clipped to
         one line is the same as no note, because the words that say *why* are at the end of
         it. Up to two lines here, all of it in the drawer. */
      value: (row) => row.note ?? "",
      render: (row) => (
        <span className="block whitespace-normal py-1 text-[11.5px] leading-snug text-muted">
          {row.note ?? "—"}
        </span>
      ),
    },
    {
      key: "refused_at",
      header: "Refused",
      width: "156px",
      sortable: true,
      value: (row) => row.refused_at,
      render: (row) => (
        <span
          className="flex flex-col leading-tight"
          title={new Date(row.refused_at).toLocaleString()}
        >
          <span className="text-[11.5px] tabular-nums text-muted">{dayLabel(row.refused_at)}</span>
          <span className="text-[10.5px] text-faint">
            {timeLabel(row.refused_at)} · <RelativeTime value={row.refused_at} />
          </span>
        </span>
      ),
    },
    {
      key: "files",
      header: "Files kept",
      width: "104px",
      align: "right",
      hideBelow: "lg",
      /* Two for a whole pair. It is worth showing because it is the answer to "is anything
         recoverable" — nothing was destroyed, and one file rather than two says the delivery
         was already half a pair when it arrived. */
      title: "Artefacts held in data/quarantine/ for this number. Nothing is ever destroyed.",
      value: (row) => row.files.length,
      render: (row) => <span className="font-mono tabular-nums text-muted">{row.files.length}</span>,
    },
  ];

  return (
    <>
      <DataTable
        id="refused"
        rows={rows}
        columns={columns}
        getKey={(row) => `${row.phone}:${row.reason}`}
        search={search}
        onSearchChange={onSearch}
        searchPlaceholder="Number"
        quick={quick}
        loading={refused.isLoading}
        error={refused.error}
        onRetry={() => refused.refetch()}
        striped
        onRowClick={(row) => setOpen(row)}
        activeKey={open ? `${open.phone}:${open.reason}` : undefined}
        empty={
          <EmptyState
            title={search ? "No refused number matches" : "Telegram has refused nothing"}
            hint={
              search
                ? "Clear the search to see them all."
                : "Every account this app took in has been accepted. Refusals appear here with the verdict Telegram gave."
            }
            icon={<Icon.Alert size={16} {...ICON} />}
            compact
          />
        }
        footer={
          <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span>
              {rows.length} number{rows.length === 1 ? "" : "s"} Telegram refused
            </span>
            <span className="text-faint">
              The files are kept in <span className="font-mono">data/quarantine/</span> — nothing is
              destroyed, and re-delivering the folder asks Telegram again.
            </span>
          </span>
        }
      />
      {open && (
        <RefusedDrawer
          row={open}
          sameVerdict={rows.filter((row) => row.reason === open.reason).length}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  );
}

/**
 * Everything recorded about one refused number.
 *
 * A row can hold the verdict and the first line of the note; this is where the whole of it
 * goes, with the two questions a row has no room for: **where are the files**, and **which
 * delivery did this arrive in**. Both matter because a rejection destroys nothing — the pair
 * is still on disk under `data/quarantine/`, and re-delivering the folder asks Telegram again.
 */
function RefusedDrawer({
  row,
  sameVerdict,
  onClose,
}: {
  row: RefusedNumber;
  /** How many numbers carry this same verdict, so the action can say what it covers. */
  sameVerdict: number;
  onClose: () => void;
}) {
  const verdict = verdictOf(row.reason);
  const queryClient = useQueryClient();
  const toast = useToast();
  const resolve = useMutation({
    mutationFn: () => api.resolveQuarantine({ reason: row.reason }),
    onSuccess: (items) => {
      toast.success(
        `${items.length} refused number${items.length === 1 ? "" : "s"} marked seen`,
        "The files are still on disk with the verdict Telegram gave.",
      );
      queryClient.invalidateQueries({ queryKey: ["refused"] });
      queryClient.invalidateQueries({ queryKey: ["quarantine"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
      queryClient.invalidateQueries({ queryKey: ["accounts", "stats"] });
      onClose();
    },
    onError: (error: Error) => toast.error("Could not mark those seen", error.message),
  });
  return (
    <Drawer
      title={`+${row.phone}`}
      subtitle={
        <span className="flex items-center gap-2">
          <Flag iso={row.country_iso} size={14} />
          {row.country_iso ? countryName(row.country_iso) : "country not known"}
          <Pill value={verdict.label} kind="plain" size="sm" tone={verdict.tone} />
        </span>
      }
      onClose={onClose}
      width="max-w-md"
    >
      <div className="space-y-4">
        <p className="rounded-[6px] border border-line bg-sunken px-2.5 py-2 text-[12px] leading-relaxed text-muted">
          {verdict.why}
        </p>

        <section>
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.05em] text-faint">
            What Telegram said
          </p>
          <dl>
            {/* The whole note, wrapped. A rejection's own words are the only account of why
                this number is not stock. */}
            <Row label="Note">
              <span className="whitespace-pre-wrap text-[12px] leading-relaxed">
                {row.note ?? "—"}
              </span>
            </Row>
            <Row label="Refused">
              {dayLabel(row.refused_at)} {timeLabel(row.refused_at)} ·{" "}
              <RelativeTime value={row.refused_at} />
            </Row>
          </dl>
        </section>

        <section>
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.05em] text-faint">
            Where it came from
          </p>
          <dl>
            <Row label="Import">{row.import_id ? `#${row.import_id}` : "—"}</Row>
            {row.import_path && (
              <Row label="Folder">
                <span className="break-all font-mono text-[11px]">{row.import_path}</span>
              </Row>
            )}
            {row.detail && <Row label="The import said">{row.detail}</Row>}
          </dl>
        </section>

        <section>
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.05em] text-faint">
            The files, still held
          </p>
          {row.files.length === 0 ? (
            <p className="text-[12px] text-faint">Nothing is on disk for this number.</p>
          ) : (
            <ul className="rounded-[6px] border border-line">
              {row.files.map((file) => (
                <li
                  key={file.stored_path}
                  className="flex items-start gap-2 border-b border-line px-2.5 py-1.5 last:border-0"
                >
                  <Icon.File size={12} {...ICON} className="mt-0.5 shrink-0 text-faint" />
                  <span className="min-w-0 flex-1">
                    <span className="block font-mono text-[11.5px] text-ink">{file.filename}</span>
                    <span className="block break-all text-[10.5px] text-faint">
                      {file.stored_path}
                    </span>
                  </span>
                  <CopyButton value={file.stored_path} label="Copy the path" />
                </li>
              ))}
            </ul>
          )}
          <p className="mt-1.5 text-[11px] leading-relaxed text-faint">
            A rejection destroys nothing. Re-delivering the folder imports the number and asks
            Telegram again — which is what should happen if it is ever re-registered.
          </p>
        </section>

        {/* `POST /quarantine/resolve` was built and reachable from nowhere: `QuarantinePanel`
            is imported by no file, so the rail badge and the standing notice could never be
            cleared. Marking *seen* deletes nothing — the files stay on disk with the verdict
            Telegram gave — it records that a person has looked, so a heap of correctly-refused
            sessions stops being reported as work.

            By verdict rather than one at a time: 120 dead sessions are one fact about one
            delivery, and the endpoint refuses "resolve everything" on purpose. */}
        <section>
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.05em] text-faint">
            When you have read it
          </p>
          <Button
            size="sm"
            variant="ghost"
            loading={resolve.isPending}
            onClick={() => resolve.mutate()}
          >
            {`Mark all ${sameVerdict} “${verdict.label}” seen`}
          </Button>
          <p className="mt-1.5 text-[11px] leading-relaxed text-faint">
            Nothing is deleted. This clears the badge, and the numbers stay on this page with
            their files.
          </p>
        </section>
      </div>
    </Drawer>
  );
}
