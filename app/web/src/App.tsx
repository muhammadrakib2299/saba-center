/**
 * The shell: sidebar, routes, and the lock screen.
 *
 * The status block at the bottom of the sidebar is always visible, because a locked
 * vault, a dead worker or an unfinished import should never be something you discover by
 * navigating somewhere.
 */

import { useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./api/client";
import { Button, Field, cx, inputClass } from "./components/ui";
import { BuyersPage } from "./features/buyers/BuyersPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { ImportsPage } from "./features/imports/ImportsPage";
import { InventoryPage } from "./features/inventory/InventoryPage";
import { PricesPage } from "./features/prices/PricesPage";
import { SalesPage } from "./features/sales/SalesPage";
import { SellPage } from "./features/sell/SellPage";
import { SettingsPage } from "./features/settings/SettingsPage";

const NAV = [
  { to: "/dashboard", label: "Dashboard" },
  { to: "/inventory", label: "Inventory" },
  { to: "/sell", label: "Sell" },
  { to: "/prices", label: "Prices" },
  { to: "/sales", label: "Sales" },
  { to: "/buyers", label: "Buyers" },
  { to: "/imports", label: "Imports" },
  { to: "/settings", label: "Settings" },
];

export function App() {
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });

  if (session.isLoading) {
    return <div className="flex h-full items-center justify-center text-sm text-slate-500">Loading…</div>;
  }
  if (session.data && !session.data.authenticated) {
    return <LockScreen initialised={session.data.initialised} />;
  }

  return (
    <div className="flex h-full bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <Sidebar />
      <main className="min-w-0 flex-1">
        <Routes>
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/inventory" element={<InventoryPage />} />
          <Route path="/sell" element={<SellPage />} />
          <Route path="/prices" element={<PricesPage />} />
          <Route path="/sales" element={<SalesPage />} />
          <Route path="/buyers" element={<BuyersPage />} />
          <Route path="/imports" element={<ImportsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </main>
    </div>
  );
}

function Sidebar() {
  const location = useLocation();
  const queryClient = useQueryClient();
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });

  const lock = useMutation({
    mutationFn: api.lock,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["session"] }),
  });

  return (
    <nav className="flex w-56 shrink-0 flex-col border-r border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900">
      <div className="px-4 py-4">
        <p className="text-sm font-semibold tracking-tight">TG Sell</p>
        <p className="text-[11px] text-slate-500">Automations</p>
      </div>

      <ul className="flex-1 space-y-0.5 px-2">
        {NAV.map((item) => (
          <li key={item.to}>
            <NavLink
              to={item.to}
              className={({ isActive }) =>
                cx(
                  "flex items-center rounded px-3 py-1.5 text-sm transition-colors",
                  isActive || location.pathname.startsWith(item.to)
                    ? "bg-indigo-600 text-white"
                    : "text-slate-700 hover:bg-slate-200/70 dark:text-slate-300 dark:hover:bg-slate-800",
                )
              }
            >
              {item.label}
            </NavLink>
          </li>
        ))}
      </ul>

      <div className="space-y-1 border-t border-slate-200 px-4 py-3 text-[11px] text-slate-500 dark:border-slate-800">
        <Status label="Worker" ok={!!health.data?.worker_running} />
        <Status label="Vault" ok={!!health.data?.vault_unlocked} />
        <Status
          label="Safe mode"
          ok={!!health.data?.safe_mode}
          okText="on"
          badText="OFF"
          invertTone
        />
        {!!health.data?.pending_tasks && <p>{health.data.pending_tasks} task(s) queued</p>}
        <Button variant="ghost" className="mt-2 w-full justify-center" onClick={() => lock.mutate()}>
          Lock
        </Button>
      </div>
    </nav>
  );
}

function Status({
  label,
  ok,
  okText = "ok",
  badText = "down",
  invertTone,
}: {
  label: string;
  ok: boolean;
  okText?: string;
  badText?: string;
  invertTone?: boolean;
}) {
  const good = invertTone ? ok : ok;
  return (
    <p className="flex items-center justify-between">
      <span>{label}</span>
      <span className={good ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"}>
        {ok ? okText : badText}
      </span>
    </p>
  );
}

function LockScreen({ initialised }: { initialised: boolean }) {
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () => (initialised ? api.unlock(passphrase) : api.setup(passphrase)),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries();
    },
    onError: (err) => setError((err as ApiError).problem?.detail ?? "That did not work."),
  });

  return (
    <div className="flex h-full items-center justify-center bg-slate-50 p-6 dark:bg-slate-950">
      <div className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h1 className="text-base font-semibold text-slate-900 dark:text-slate-100">
          {initialised ? "Unlock the vault" : "Set a passphrase"}
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          {initialised
            ? "The passphrase decrypts the stored secrets. Without it the app can read nothing sensitive."
            : "This encrypts every stored secret, bound to this machine. There is no recovery — write it down somewhere safe."}
        </p>

        <form
          className="mt-4 space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            submit.mutate();
          }}
        >
          <Field label="Passphrase">
            <input
              type="password"
              autoFocus
              className={inputClass}
              value={passphrase}
              onChange={(event) => setPassphrase(event.target.value)}
            />
          </Field>
          {error && <p className="text-sm text-rose-700 dark:text-rose-300">{error}</p>}
          <Button
            variant="primary"
            className="w-full justify-center"
            type="submit"
            disabled={passphrase.length < 8 || submit.isPending}
          >
            {initialised ? "Unlock" : "Create vault"}
          </Button>
        </form>
      </div>
    </div>
  );
}
