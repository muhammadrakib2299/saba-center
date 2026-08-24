/**
 * The shell: sidebar, routes, and the lock screen.
 *
 * The window itself never scrolls. The sidebar is fixed, the page header is fixed, and
 * exactly one region inside each page moves — which is what separates an application from
 * a web page, and matters here because the operator reads these tables for an hour at a
 * time.
 *
 * The status rail at the bottom of the sidebar is always visible, because a locked vault,
 * a dead worker or a queue that stopped draining should never be something you find out by
 * navigating somewhere.
 */

import { useCallback, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./api/client";
import * as Icon from "./components/icons";
import { ThemeProvider, useTheme } from "./components/theme";
import { ToastProvider } from "./components/toast";
import { Button, Count, Field, IconButton, cx, inputClass } from "./components/ui";
import { BuyersPage } from "./features/buyers/BuyersPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { ImportsPage } from "./features/imports/ImportsPage";
import { InventoryPage } from "./features/inventory/InventoryPage";
import { PricesPage } from "./features/prices/PricesPage";
import { SalesPage } from "./features/sales/SalesPage";
import { SellPage } from "./features/sell/SellPage";
import { SettingsPage } from "./features/settings/SettingsPage";

type NavItem = {
  to: string;
  label: string;
  icon: (props: { size?: number }) => React.ReactElement;
  /** Which health/dashboard number, if any, belongs beside this item. */
  badge?: "attention" | "quarantine" | "tasks";
};

const NAV: NavItem[] = [
  { to: "/dashboard", label: "Dashboard", icon: Icon.Gauge },
  { to: "/inventory", label: "Inventory", icon: Icon.Package },
  { to: "/sell", label: "Sell", icon: Icon.Send, badge: "attention" },
  { to: "/prices", label: "Prices", icon: Icon.Tag },
  { to: "/sales", label: "Sales", icon: Icon.Receipt },
  { to: "/buyers", label: "Buyers", icon: Icon.Bot },
  { to: "/imports", label: "Imports", icon: Icon.Upload, badge: "quarantine" },
  { to: "/settings", label: "Settings", icon: Icon.Sliders },
];

const COLLAPSE_KEY = "tgsell.sidebar";

export function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <Gate />
      </ToastProvider>
    </ThemeProvider>
  );
}

function Gate() {
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });

  if (session.isLoading) {
    return (
      <div className="flex h-full items-center justify-center gap-2 bg-app text-[13px] text-muted">
        <Icon.Spinner size={15} />
        Starting
      </div>
    );
  }
  if (session.data && !session.data.authenticated) {
    return <LockScreen initialised={session.data.initialised} />;
  }

  return <Shell />;
}

function Shell() {
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === "1";
    } catch {
      return false;
    }
  });

  const toggle = useCallback(() => {
    setCollapsed((current) => {
      const next = !current;
      try {
        localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0");
      } catch {
        // A forgotten preference is a small loss; refusing to collapse would be a bigger one.
      }
      return next;
    });
  }, []);

  // Ctrl+B, the shortcut every editor uses for exactly this.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "b") {
        event.preventDefault();
        toggle();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle]);

  return (
    <div className="flex h-full overflow-hidden bg-app text-ink">
      <Sidebar collapsed={collapsed} onToggle={toggle} />
      <main className="flex min-w-0 flex-1 flex-col overflow-hidden">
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

function Sidebar({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const queryClient = useQueryClient();
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const dashboard = useQuery({
    queryKey: ["dashboard"],
    queryFn: api.dashboard,
    refetchInterval: 60_000,
  });

  const lock = useMutation({
    mutationFn: api.lock,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["session"] }),
  });

  const badges: Record<string, number> = {
    attention: dashboard.data?.needs_attention ?? 0,
    quarantine: health.data?.open_quarantine ?? 0,
    tasks: health.data?.pending_tasks ?? 0,
  };

  return (
    <nav
      className={cx(
        "flex shrink-0 flex-col border-r border-line bg-surface transition-[width] duration-150",
        collapsed ? "w-[52px]" : "w-[212px]",
      )}
    >
      <div
        className={cx(
          "flex h-[52px] shrink-0 items-center border-b border-line",
          collapsed ? "justify-center px-1" : "justify-between pl-4 pr-2",
        )}
      >
        {!collapsed && (
          <div className="min-w-0">
            <p className="truncate text-[13px] font-semibold leading-tight">TG Sell</p>
            <p className="truncate text-[10.5px] leading-tight text-faint">Automations</p>
          </div>
        )}
        <IconButton
          label={collapsed ? "Expand sidebar (Ctrl+B)" : "Collapse sidebar (Ctrl+B)"}
          onClick={onToggle}
        >
          <Icon.PanelLeft size={16} />
        </IconButton>
      </div>

      <ul className={cx("flex-1 space-y-0.5 overflow-y-auto py-2", collapsed ? "px-1.5" : "px-2")}>
        {NAV.map((item) => {
          const badge = item.badge ? badges[item.badge] : 0;
          return (
            <li key={item.to}>
              <NavLink
                to={item.to}
                title={collapsed ? item.label : undefined}
                className={({ isActive }) =>
                  cx(
                    "flex h-[32px] items-center gap-2.5 rounded-[6px] text-[13px] font-medium transition-colors",
                    collapsed ? "justify-center px-0" : "px-2.5",
                    isActive
                      ? "bg-accent text-white"
                      : "text-muted hover:bg-sunken hover:text-ink",
                  )
                }
              >
                <item.icon size={16} />
                {!collapsed && <span className="truncate">{item.label}</span>}
                {!collapsed && badge > 0 && (
                  <Count value={badge} tone={item.badge === "attention" ? "warn" : "neutral"} />
                )}
                {collapsed && badge > 0 && (
                  <span
                    className="absolute ml-6 -mt-4 h-[6px] w-[6px] rounded-full bg-warn"
                    aria-hidden="true"
                  />
                )}
              </NavLink>
            </li>
          );
        })}
      </ul>

      <StatusRail
        collapsed={collapsed}
        worker={!!health.data?.worker_running}
        vault={!!health.data?.vault_unlocked}
        safeMode={!!health.data?.safe_mode}
        tasks={health.data?.pending_tasks ?? 0}
        onLock={() => lock.mutate()}
        locking={lock.isPending}
      />
    </nav>
  );
}

function StatusRail({
  collapsed,
  worker,
  vault,
  safeMode,
  tasks,
  onLock,
  locking,
}: {
  collapsed: boolean;
  worker: boolean;
  vault: boolean;
  safeMode: boolean;
  tasks: number;
  onLock: () => void;
  locking: boolean;
}) {
  if (collapsed) {
    return (
      <div className="flex shrink-0 flex-col items-center gap-1 border-t border-line px-1.5 py-2">
        <span
          title={`Worker ${worker ? "running" : "stopped"} · Vault ${vault ? "unlocked" : "locked"} · Safe mode ${safeMode ? "on" : "OFF"}`}
          className={cx(
            "h-[7px] w-[7px] rounded-full",
            worker && vault && safeMode ? "bg-good" : worker && vault ? "bg-warn" : "bg-bad",
          )}
        />
        <ThemeControl collapsed />
        <IconButton label="Lock the vault" onClick={onLock} disabled={locking}>
          <Icon.Lock size={15} />
        </IconButton>
      </div>
    );
  }

  return (
    <div className="shrink-0 space-y-2 border-t border-line px-3 py-2.5">
      <div className="space-y-1">
        <StatusLine label="Worker" ok={worker} okText="running" badText="stopped" />
        <StatusLine label="Vault" ok={vault} okText="unlocked" badText="locked" />
        <StatusLine label="Safe mode" ok={safeMode} okText="on" badText="OFF" />
        {tasks > 0 && (
          <p className="flex items-center justify-between text-[11px] text-muted">
            <span>Queue</span>
            <span className="tabular-nums">{tasks} pending</span>
          </p>
        )}
      </div>

      <div className="flex items-center justify-between gap-2 pt-1">
        <ThemeControl />
        <IconButton label="Lock the vault" onClick={onLock} disabled={locking}>
          {locking ? <Icon.Spinner size={15} /> : <Icon.Lock size={15} />}
        </IconButton>
      </div>
    </div>
  );
}

function StatusLine({
  label,
  ok,
  okText,
  badText,
}: {
  label: string;
  ok: boolean;
  okText: string;
  badText: string;
}) {
  return (
    <p className="flex items-center justify-between text-[11px]">
      <span className="text-faint">{label}</span>
      <span className={cx("font-medium", ok ? "text-good" : "text-bad")}>
        {ok ? okText : badText}
      </span>
    </p>
  );
}

/** Light / system / dark. Three explicit choices beat a two-state switch, because
 *  "follow the machine" is a real preference and a toggle cannot express it. */
function ThemeControl({ collapsed }: { collapsed?: boolean }) {
  const { theme, setTheme } = useTheme();
  const options = [
    { value: "light" as const, icon: <Icon.Sun size={14} />, label: "Light" },
    { value: "system" as const, icon: <Icon.Monitor size={14} />, label: "Follow the system" },
    { value: "dark" as const, icon: <Icon.Moon size={14} />, label: "Dark" },
  ];

  if (collapsed) {
    const order = ["light", "system", "dark"] as const;
    const next = order[(order.indexOf(theme) + 1) % order.length];
    const current = options.find((option) => option.value === theme)!;
    return (
      <IconButton label={`Theme: ${current.label}. Click for ${next}.`} onClick={() => setTheme(next)}>
        {current.icon}
      </IconButton>
    );
  }

  return (
    <div className="inline-flex rounded-[6px] border border-line-strong bg-sunken p-[2px]">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          title={option.label}
          aria-label={option.label}
          aria-pressed={theme === option.value}
          onClick={() => setTheme(option.value)}
          className={cx(
            "inline-flex h-[22px] w-[26px] items-center justify-center rounded-[4px] transition-colors",
            theme === option.value
              ? "bg-surface text-ink shadow-sm"
              : "text-faint hover:text-ink",
          )}
        >
          {option.icon}
        </button>
      ))}
    </div>
  );
}

/* ================================================================ lock screen */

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
    <div className="flex h-full items-center justify-center bg-app p-6">
      <div className="panel w-full max-w-[380px] p-6 shadow-sm">
        <div className="mb-4 flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-[8px] bg-accent-soft text-accent">
            {initialised ? <Icon.Lock size={18} /> : <Icon.Key size={18} />}
          </span>
          <div>
            <h1 className="text-[15px] font-semibold leading-tight text-ink">
              {initialised ? "Unlock the vault" : "Set a passphrase"}
            </h1>
            <p className="text-[11px] text-faint">TG Sell Automations</p>
          </div>
        </div>

        <p className="text-[12.5px] leading-relaxed text-muted">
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
              autoComplete="current-password"
              className={inputClass}
              value={passphrase}
              onChange={(event) => setPassphrase(event.target.value)}
            />
          </Field>
          {error && (
            <p className="rounded-[6px] bg-bad-soft px-2.5 py-2 text-[12px] text-bad">{error}</p>
          )}
          <Button
            variant="primary"
            className="w-full"
            type="submit"
            loading={submit.isPending}
            disabled={passphrase.trim().length < 8}
          >
            {initialised ? "Unlock" : "Create vault"}
          </Button>
        </form>
      </div>
    </div>
  );
}
