/**
 * The shell: sidebar, routes, status footer, and the lock screen.
 *
 * Three fixed edges and one moving middle. The window never scrolls; the sidebar is fixed,
 * every page header is fixed, the footer is fixed, and exactly one region inside each page
 * moves. That matters here because the operator reads these tables for an hour at a time.
 *
 * The sidebar's brand block is the same height as a page header, so the two form one
 * continuous band across the top rather than two rectangles that nearly line up.
 */

import { useCallback, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./api/client";
import * as Icon from "./components/icons";
import { ICON } from "./components/icons";
import { NotificationBell, useNotifications } from "./components/notifications";
import { ThemeProvider, useTheme } from "./components/theme";
import { ToastProvider } from "./components/toast";
import {
  Button,
  ConfirmDialog,
  Count,
  Field,
  Footer,
  IconButton,
  cx,
  inputClass,
} from "./components/ui";
import { ActivityPage } from "./features/activity/ActivityPage";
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
  icon: typeof Icon.Dashboard;
  badge?: "attention" | "quarantine";
};

const NAV: NavItem[] = [
  { to: "/dashboard", label: "Dashboard", icon: Icon.Dashboard },
  { to: "/inventory", label: "Inventory", icon: Icon.Inventory },
  { to: "/sell", label: "Sell", icon: Icon.Sell, badge: "attention" },
  { to: "/prices", label: "Prices", icon: Icon.Prices },
  { to: "/sales", label: "Sales", icon: Icon.Sales },
  { to: "/buyers", label: "Buyers", icon: Icon.Buyers },
  { to: "/imports", label: "Imports", icon: Icon.Imports, badge: "quarantine" },
];

/** Below the rule: things you reach for occasionally rather than work inside. */
const NAV_FOOT: NavItem[] = [
  { to: "/activity", label: "Activity log", icon: Icon.ActivityLog },
  { to: "/settings", label: "Settings", icon: Icon.Settings },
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
      <div className="flex h-full items-center justify-center gap-2 bg-app text-[12.5px] text-muted">
        <Icon.Spinner size={14} {...ICON} className="animate-spin" />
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
        // A forgotten preference is a small loss; refusing to collapse is a bigger one.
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
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <Routes>
            <Route path="/" element={<Navigate to="/dashboard" replace />} />
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/inventory" element={<InventoryPage />} />
            <Route path="/sell" element={<SellPage />} />
            <Route path="/prices" element={<PricesPage />} />
            <Route path="/sales" element={<SalesPage />} />
            <Route path="/buyers" element={<BuyersPage />} />
            <Route path="/imports" element={<ImportsPage />} />
            <Route path="/activity" element={<ActivityPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
        </main>
        <StatusBar />
      </div>
    </div>
  );
}

/* ===================================================================== sidebar */

function Sidebar({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const queryClient = useQueryClient();
  const [confirmLock, setConfirmLock] = useState(false);

  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const dashboard = useQuery({
    queryKey: ["dashboard"],
    queryFn: api.dashboard,
    refetchInterval: 60_000,
  });

  const lock = useMutation({
    mutationFn: api.lock,
    onSuccess: () => {
      setConfirmLock(false);
      queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  const badges: Record<string, number> = {
    attention: dashboard.data?.needs_attention ?? 0,
    quarantine: health.data?.open_quarantine ?? 0,
  };

  return (
    <>
      <nav
        className={cx(
          "flex shrink-0 flex-col border-r border-line bg-surface transition-[width] duration-150",
          collapsed ? "w-[52px]" : "w-[200px]",
        )}
      >
        {/* Same height as a page header, so the two form one band. */}
        <div
          className={cx(
            "flex h-[52px] shrink-0 items-center border-b border-line",
            collapsed ? "justify-center px-2" : "justify-between pl-3.5 pr-1.5",
          )}
        >
          {!collapsed && (
            <div className="flex min-w-0 items-center gap-2">
              <span className="flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-[7px] bg-accent text-white">
                <Icon.Sell size={14} {...ICON} />
              </span>
              <div className="min-w-0">
                <p className="truncate text-[12.5px] font-semibold leading-tight">TG Sell</p>
                <p className="truncate text-[10px] leading-tight text-faint">Automations</p>
              </div>
            </div>
          )}
          <IconButton
            label={collapsed ? "Expand sidebar (Ctrl+B)" : "Collapse sidebar (Ctrl+B)"}
            onClick={onToggle}
          >
            {collapsed ? (
              <Icon.ExpandSidebar size={15} {...ICON} />
            ) : (
              <Icon.CollapseSidebar size={15} {...ICON} />
            )}
          </IconButton>
        </div>

        <ul className={cx("flex-1 space-y-[2px] overflow-y-auto py-2", collapsed ? "px-1.5" : "px-2")}>
          {NAV.map((item) => (
            <NavRow
              key={item.to}
              item={item}
              collapsed={collapsed}
              badge={item.badge ? badges[item.badge] : 0}
            />
          ))}
        </ul>

        <div className={cx("space-y-[2px] border-t border-line py-2", collapsed ? "px-1.5" : "px-2")}>
          {NAV_FOOT.map((item) => (
            <NavRow key={item.to} item={item} collapsed={collapsed} badge={0} />
          ))}
        </div>

        <SidebarTools collapsed={collapsed} onLock={() => setConfirmLock(true)} />
      </nav>

      {confirmLock && (
        <ConfirmDialog
          title="Lock the vault?"
          icon={<Icon.Lock size={16} {...ICON} />}
          body={
            <>
              The data key is dropped from memory and every screen goes blank until the
              passphrase is entered again.
              <span className="mt-2 block text-muted">
                Anything already running in the worker keeps running.
              </span>
            </>
          }
          confirmLabel="Lock"
          cancelLabel="Stay unlocked"
          loading={lock.isPending}
          onConfirm={() => lock.mutate()}
          onCancel={() => setConfirmLock(false)}
        />
      )}
    </>
  );
}

function NavRow({
  item,
  collapsed,
  badge,
}: {
  item: NavItem;
  collapsed: boolean;
  badge: number;
}) {
  return (
    <li>
      <NavLink
        to={item.to}
        title={collapsed ? item.label : undefined}
        className={({ isActive }) =>
          cx(
            "press relative flex h-[30px] items-center gap-2.5 rounded-[7px] text-[12.5px] font-medium",
            collapsed ? "justify-center px-0" : "px-2.5",
            isActive ? "bg-accent text-white" : "text-muted hover:bg-sunken hover:text-ink",
          )
        }
      >
        <item.icon size={15} {...ICON} className="shrink-0" />
        {!collapsed && <span className="truncate">{item.label}</span>}
        {!collapsed && badge > 0 && (
          <span className="ml-auto">
            <Count value={badge} tone={item.badge === "attention" ? "warn" : "neutral"} />
          </span>
        )}
        {collapsed && badge > 0 && (
          <span
            className="absolute right-[6px] top-[5px] h-[6px] w-[6px] rounded-full bg-warn ring-2 ring-[var(--c-surface)]"
            aria-hidden="true"
          />
        )}
      </NavLink>
    </li>
  );
}

/** Notifications, theme, lock. Everything that is a control rather than a place. */
function SidebarTools({ collapsed, onLock }: { collapsed: boolean; onLock: () => void }) {
  return (
    <div
      className={cx(
        "flex shrink-0 items-center gap-1 border-t border-line py-2",
        collapsed ? "flex-col px-1.5" : "px-2",
      )}
    >
      <NotificationBell collapsed={collapsed} />
      <ThemeButton />
      {!collapsed && <span className="flex-1" />}
      <IconButton label="Lock the vault" onClick={onLock} className="hover:text-bad">
        <Icon.Lock size={15} {...ICON} />
      </IconButton>
    </div>
  );
}

/**
 * One button, cycling light → dark → system.
 *
 * A three-way segmented control spent a row of the sidebar explaining a choice most people
 * make once. The icon shows what is in force — the sun, the moon, or the monitor when the
 * machine is deciding — and the tooltip says what a click will do next.
 */
function ThemeButton() {
  const { theme, resolved, setTheme } = useTheme();
  const order = ["light", "dark", "system"] as const;
  const next = order[(order.indexOf(theme) + 1) % order.length];

  const current =
    theme === "system" ? (
      <Icon.Monitor size={15} {...ICON} />
    ) : theme === "dark" ? (
      <Icon.Moon size={15} {...ICON} />
    ) : (
      <Icon.Sun size={15} {...ICON} />
    );

  const describe = (value: string) =>
    value === "system" ? `follow the machine (${resolved})` : value;

  return (
    <IconButton
      label={`Theme: ${describe(theme)}. Click for ${describe(next)}.`}
      onClick={() => setTheme(next)}
    >
      {current}
    </IconButton>
  );
}

/* =================================================================== status bar */

/** The strip along the bottom of the window. Always visible, because a locked vault or a
 *  stopped worker should never be something you find out by navigating somewhere. */
function StatusBar() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const { unread, critical } = useNotifications();
  const data = health.data;

  return (
    <Footer
      left={
        <>
          <Dot
            ok={!!data?.worker_running}
            label={data?.worker_running ? "Worker running" : "Worker stopped"}
          />
          <Dot ok={!!data?.vault_unlocked} label={data?.vault_unlocked ? "Vault unlocked" : "Vault locked"} />
          <Dot
            ok={!!data?.safe_mode}
            label={data?.safe_mode ? "Safe mode on" : "Safe mode OFF — sales are irreversible"}
            tone={data?.safe_mode ? "good" : "bad"}
          />
          {!!data?.pending_tasks && (
            <span className="tabular-nums">{data.pending_tasks} queued</span>
          )}
        </>
      }
      right={
        <>
          {unread.length > 0 && (
            <span className={critical ? "font-medium text-bad" : "text-warn"}>
              {unread.length} notification{unread.length === 1 ? "" : "s"}
            </span>
          )}
          <span className="tabular-nums">{data?.accounts ?? 0} accounts</span>
          <span className="text-faint">v{data?.version ?? "—"}</span>
        </>
      }
    />
  );
}

function Dot({ ok, label, tone }: { ok: boolean; label: string; tone?: "good" | "bad" }) {
  const good = tone ? tone === "good" : ok;
  return (
    <span className="flex items-center gap-1.5" title={label}>
      <span className={cx("h-[6px] w-[6px] rounded-full", good ? "bg-good" : "bg-bad")} />
      {label}
    </span>
  );
}

/* ================================================================= lock screen */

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
      <div className="panel dialog-in w-full max-w-[368px] p-6">
        <div className="mb-4 flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-[9px] bg-accent text-white">
            {initialised ? <Icon.Lock size={17} {...ICON} /> : <Icon.Vault size={17} {...ICON} />}
          </span>
          <div>
            <h1 className="text-[14.5px] font-semibold leading-tight text-ink">
              {initialised ? "Unlock the vault" : "Set a passphrase"}
            </h1>
            <p className="text-[10.5px] text-faint">TG Sell Automations</p>
          </div>
        </div>

        <p className="text-[12px] leading-relaxed text-muted">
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
              className={cx(inputClass, "h-[34px]")}
              value={passphrase}
              onChange={(event) => setPassphrase(event.target.value)}
            />
          </Field>
          {error && (
            <p className="flex items-start gap-2 rounded-[7px] bg-bad-soft px-2.5 py-2 text-[11.5px] text-bad">
              <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
              {error}
            </p>
          )}
          <Button
            variant="primary"
            size="lg"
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
