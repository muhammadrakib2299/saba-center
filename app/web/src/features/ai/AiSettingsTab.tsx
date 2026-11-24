/**
 * App settings → AI (D221, AI-01): the owner's Claude and Gemini keys, their models, the limits,
 * the brief's hour, and what this month cost in tokens.
 *
 * A key goes in and never comes back: it is tested with one small call and kept sealed only if
 * it works. A Claude or Gemini *subscription* is not an API key -- the keys are made at
 * console.anthropic.com and aistudio.google.com. Owner only (`ai.manage`), on the site only.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../../api/client";
import type { AiConfig, AiProviderRow } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  ErrorState,
  Field,
  Panel,
  Pill,
  RelativeTime,
  SecretInput,
  Segmented,
  SkeletonRows,
  inputClass,
  problemOf,
  selectClass,
} from "../../components/ui";
import { tokens } from "./aiView";

export function AiSettingsTab() {
  const settings = useQuery({ queryKey: ["ai", "settings"], queryFn: api.aiSettings });
  if (settings.isError) return <ErrorState error={settings.error} onRetry={() => settings.refetch()} />;
  if (!settings.data) return <SkeletonRows rows={4} cols={3} />;
  const { providers, config, this_month } = settings.data;
  return (
    <div className="flex flex-col gap-3">
      <Callout compact tone="info" icon={<Icon.Info size={14} {...ICON} />}>
        A chat subscription is not an API key. Make a key at console.anthropic.com (Claude) or
        aistudio.google.com (Gemini) and paste it here; it is tested, then kept sealed on the server.
      </Callout>
      <div className="grid gap-3 lg:grid-cols-2">
        {providers.map((row) => (
          <ProviderCard key={row.name} row={row} />
        ))}
      </div>
      <ConfigPanel config={config} providers={providers} />
      <Panel title="This month" meta="tokens, since the 1st (UTC)" icon={<Icon.Activity size={14} {...ICON} />}>
        {this_month.length === 0 ? (
          <p className="p-3 text-sm text-muted">Nothing used yet this month.</p>
        ) : (
          <table className="w-full border-collapse text-sm">
            <thead className="thead">
              <tr>
                {["Provider", "Model", "Calls", "Sent", "Received"].map((head) => (
                  <th key={head} className="border-b border-line px-3 py-2 text-left font-semibold">
                    {head}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {this_month.map((row) => (
                <tr key={`${row.provider}-${row.model}`} className="border-b border-line">
                  <td className="px-3 py-2 capitalize">{row.provider}</td>
                  <td className="px-3 py-2 font-mono text-xs">{row.model}</td>
                  <td className="px-3 py-2 tabular-nums">{row.calls}</td>
                  <td className="px-3 py-2 tabular-nums">{tokens(row.input_tokens)}</td>
                  <td className="px-3 py-2 tabular-nums">{tokens(row.output_tokens)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  );
}

function ProviderCard({ row }: { row: AiProviderRow }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [key, setKey] = useState("");
  const [model, setModel] = useState(row.model);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["ai"] });
  };
  const models = useQuery({
    queryKey: ["ai", "models", row.name],
    queryFn: () => api.aiModels(row.name),
    enabled: row.set,
    staleTime: 10 * 60_000,
    retry: false,
  });
  const save = useMutation({
    mutationFn: () => api.aiSetProvider(row.name, { key: key.trim() || undefined, model }),
    onSuccess: () => {
      setKey("");
      refresh();
      toast.success(`${row.label} is ready`, "The key answered and is kept sealed.");
    },
    onError: (error) => toast.error(`${row.label} was not saved`, problemOf(error)?.detail),
  });
  const test = useMutation({
    mutationFn: () => api.aiTestProvider(row.name),
    onSuccess: (result) => {
      refresh();
      if (result.ok) toast.success(`${row.label} answered`);
      else toast.error(`${row.label} did not answer`, result.error ?? undefined);
    },
  });
  const remove = useMutation({
    mutationFn: () => api.aiRemoveProvider(row.name),
    onSuccess: () => {
      refresh();
      toast.success(`${row.label} key removed`);
    },
  });
  const choices = Array.from(new Set([row.model, ...(models.data?.models ?? [])]));
  const changed = key.trim().length > 0 || model !== row.model;
  return (
    <Panel
      title={row.label}
      icon={<Icon.Assistant size={14} {...ICON} />}
      meta={
        row.set ? (
          <Pill kind="plain" size="sm" tone={row.test_ok ? "good" : "bad"} value={row.test_ok ? "Ready" : "Failing"} dot />
        ) : (
          <Pill kind="plain" size="sm" tone="neutral" value="No key" />
        )
      }
      actions={
        row.set ? (
          <div className="flex items-center gap-1">
            <Button size="sm" variant="ghost" onClick={() => test.mutate()} loading={test.isPending} title="Try the kept key now">
              <Icon.Refresh {...ICON} />
            </Button>
            <Button size="sm" variant="ghost" onClick={() => remove.mutate()} loading={remove.isPending} title="Remove the key">
              <Icon.Delete {...ICON} />
            </Button>
          </div>
        ) : undefined
      }
    >
      <div className="flex flex-col gap-3 p-3">
        {row.set && (
          <p className="text-sm text-muted">
            Key ending <span className="font-mono text-ink">…{row.last4}</span>
            {row.tested_at && (
              <>
                {" "}· tested <RelativeTime value={row.tested_at} />
              </>
            )}
            {row.error && <span className="block text-bad">{row.error}</span>}
          </p>
        )}
        <Field label={row.set ? "Replace the key" : "API key"} hint={`From ${row.key_page}`}>
          <SecretInput value={key} onChange={setKey} placeholder="Paste the key" autoComplete="off" spellCheck={false} />
        </Field>
        <Field label="Model">
          {row.set && choices.length > 1 ? (
            <select className={selectClass} value={model} onChange={(event) => setModel(event.target.value)}>
              {choices.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          ) : (
            <input className={inputClass} value={model} onChange={(event) => setModel(event.target.value.trim())} spellCheck={false} />
          )}
        </Field>
        <div className="flex justify-end">
          <Button
            variant="primary"
            size="sm"
            onClick={() => save.mutate()}
            loading={save.isPending}
            disabled={!changed || (!row.set && !key.trim())}
          >
            <Icon.Check {...ICON} />
            Test and save
          </Button>
        </div>
      </div>
    </Panel>
  );
}

function ConfigPanel({ config, providers }: { config: AiConfig; providers: AiProviderRow[] }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [perDay, setPerDay] = useState(String(config.per_day));
  const [lookups, setLookups] = useState(String(config.lookups));
  const [briefAt, setBriefAt] = useState(config.brief_at ?? "");
  const save = useMutation({
    mutationFn: (changes: Partial<AiConfig> & { brief_at?: string | null }) => api.aiSetConfig(changes),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ai"] });
      toast.success("AI settings saved");
    },
    onError: (error) => toast.error("Not saved", problemOf(error)?.detail),
  });
  return (
    <Panel title="How it answers" icon={<Icon.SlidersHorizontal size={14} {...ICON} />}>
      <div className="grid gap-3 p-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Answers with" hint="Unless a person picks the other">
          <Segmented
            size="sm"
            ariaLabel="The default provider"
            value={config.default}
            onChange={(next) => save.mutate({ default: next })}
            options={providers.map((row) => ({ value: row.name, label: row.label }))}
          />
        </Field>
        <Field label="Questions a day" hint="Per person, the last 24 hours">
          <input className={inputClass} inputMode="numeric" value={perDay} onChange={(event) => setPerDay(event.target.value)} />
        </Field>
        <Field label="Lookups a question" hint="1 to 20">
          <input className={inputClass} inputMode="numeric" value={lookups} onChange={(event) => setLookups(event.target.value)} />
        </Field>
        <Field label="Daily brief at (UTC)" hint="Empty: no brief on a schedule">
          <input className={inputClass} placeholder="07:00" value={briefAt} onChange={(event) => setBriefAt(event.target.value.trim())} />
        </Field>
      </div>
      <div className="flex justify-end border-t border-line p-3">
        <Button
          size="sm"
          variant="primary"
          loading={save.isPending}
          onClick={() =>
            save.mutate({
              per_day: Number(perDay) || config.per_day,
              lookups: Number(lookups) || config.lookups,
              brief_at: briefAt,
            })
          }
        >
          <Icon.Check {...ICON} />
          Save
        </Button>
      </div>
    </Panel>
  );
}
