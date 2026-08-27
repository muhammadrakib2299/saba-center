/**
 * The shell: the rail, the topbar tools, routes, the status footer, and the lock screen.
 *
 * Three fixed edges and one moving middle. The window never scrolls; the rail is fixed,
 * every page's topbar is fixed, the footer is fixed, and exactly one region inside each
 * page moves. That matters here because the operator reads these tables for an hour at a
 * time.
 *
 * The rail is darker than the page in both themes, so navigation reads as the frame and
 * the content as the work. The topbar carries the page's own actions on the left of a
 * hairline and the tools that follow you everywhere — search, help, the bell, the theme,
 * the lock — on the right of it.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./api/client";
import { ErrorBoundary } from "./components/boundary";
import { CommandPalette, useCommandHotkey, type Command } from "./components/command";
import * as Icon from "./components/icons";
import { ICON } from "./components/icons";
import { NotificationBell, useNotifications } from "./components/notifications";
import { ThemeProvider, useTheme } from "./components/theme";
import { ToastProvider } from "./components/toast";
import { TourProvider, useTour } from "./components/tour";
import {
  Banner,
  Button,
  ConfirmDialog,
  Field,
  Footer,
  HeaderToolsContext,
  IconButton,
  Kbd,
  cx,
  inputClass,
  problemOf,
  useHotkey,
} from "./components/ui";
import { ActivityPage } from "./features/activity/ActivityPage";
import { BuyersPage } from "./features/buyers/BuyersPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { ImportsPage } from "./features/imports/ImportsPage";
import { InventoryPage } from "./features/inventory/InventoryPage";
import { AccountsLabPage } from "./features/lab/AccountsLabPage";
import { HelpMenu, Shortcuts, WelcomeDialog } from "./features/onboarding/HelpMenu";
import { MAIN_TOUR } from "./features/onboarding/tourSteps";
import { PricesPage } from "./features/prices/PricesPage";
import { AccountDetailPage } from "./features/profile/AccountDetailPage";
import { ProfilePage } from "./features/profile/ProfilePage";
import { SalesPage } from "./features/sales/SalesPage";
import { SellPage } from "./features/sell/SellPage";
import { SettingsPage } from "./features/settings/SettingsPage";

type NavItem = {
  to: string;
  label: string;
  icon: typeof Icon.Dashboard;
  badge?: "attention" | "quarantine";
  soon?: boolean;
  key: string;
};

/**
 * The navigation, grouped by what you are *doing* rather than listed flat.
 *
 * Ten equal-weight items is a list you re-read every time. Four short groups — the day's
 * work, the money, the machinery, the lab — is a shape you learn once.
 */
const NAV: { label: string; items: NavItem[] }[] = [
  {
    label: "Trade",
    items: [
      { to: "/dashboard", label: "Dashboard", icon: Icon.Dashboard, key: "d" },
      { to: "/inventory", label: "Inventory", icon: Icon.Inventory, key: "i" },
      { to: "/sell", label: "Sell", icon: Icon.Sell, badge: "attention", key: "s" },
      { to: "/prices", label: "Prices", icon: Icon.Prices, key: "p" },
    ],
  },
  {
    label: "Money",
    items: [
      { to: "/sales", label: "Sales", icon: Icon.Sales, key: "m" },
      { to: "/buyers", label: "Buyers", icon: Icon.Buyers, key: "b" },
    ],
  },
  {
    label: "System",
    items: [
      { to: "/imports", label: "Imports", icon: Icon.Imports, badge: "quarantine", key: "t" },
      { to: "/activity", label: "Activity log", icon: Icon.ActivityLog, key: "a" },
      { to: "/profile", label: "Profile", icon: Icon.Profile, key: "u" },
      { to: "/settings", label: "Settings", icon: Icon.Settings, key: "," },
    ],
  },
  {
    label: "Labs",
    items: [{ to: "/lab", label: "Accounts Lab", icon: Icon.Lab, soon: true, key: "l" }],
  },
];

const COLLAPSE_KEY = "tgsell.sidebar";

export function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <ErrorBoundary where="The app">
          <TourProvider>
            <Gate />
          </TourProvider>
        </ErrorBoundary>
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
  // An *error* is not the same as "not authenticated". Falling through to the Shell here
  // rendered the whole application with every panel failing, which reads as the app being
  // broken rather than the backend being down.
  if (session.isError || !session.data) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 bg-app px-6 text-center">
        <Icon.Alert size={20} {...ICON} className="text-bad" />
        <p className="text-[13px] font-medium text-ink">The app is not answering</p>
        <p className="max-w-xs text-[12px] leading-relaxed text-muted">
          {problemOf(session.error)?.detail ??
            "The server did not respond. It may still be starting, or it may have stopped."}
        </p>
        <button
          type="button"
          onClick={() => void session.refetch()}
          className="rounded-[7px] bg-accent px-3 py-1.5 text-[12.5px] font-medium text-accent-ink"
        >
          Try again
        </button>
      </div>
    );
  }
  if (!session.data.authenticated) {
    return <LockScreen initialised={session.data.initialised} />;
  }
  return <Shell />;
}

/**
 * Is the window too narrow to spend 216px on navigation?
 *
 * The rail's collapsed state is a stored preference, so below `lg` it stayed expanded and
 * ate more than half of a 390px window — the page got ~200px and the table was reduced to
 * its Actions column. The preference is left untouched; it is simply overridden while there
 * is no room, and honoured again as soon as there is.
 */
function useCramped(): boolean {
  const query = "(max-width: 1023px)";
  const [cramped, setCramped] = useState(
    () => typeof matchMedia === "function" && matchMedia(query).matches,
  );
  useEffect(() => {
    if (typeof matchMedia !== "function") return;
    const media = matchMedia(query);
    const onChange = () => setCramped(media.matches);
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);
  return cramped;
}

function Shell() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const tour = useTour();
  const { theme, setTheme } = useTheme();
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const cramped = useCramped();
  const railCollapsed = collapsed || cramped;
  const [palette, setPalette] = useState(false);
  const [shortcuts, setShortcuts] = useState(false);
  const [confirmLock, setConfirmLock] = useState(false);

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

  const lock = useMutation({
    mutationFn: api.lock,
    onSuccess: () => {
      setConfirmLock(false);
      queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  // Ctrl+B, the shortcut every editor uses for exactly this.
  useHotkey("ctrl+b", (event) => {
    event.preventDefault();
    toggle();
  });
  useHotkey("?", () => setShortcuts(true));
  useCommandHotkey(useCallback(() => setPalette(true), []));

  // "g then i" — two keystrokes, the way GitHub and Linear do it.
  useEffect(() => {
    let armed = 0;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing =
        target &&
        (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable);
      if (typing || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "g") {
        armed = Date.now();
        return;
      }
      if (armed && Date.now() - armed < 1200) {
        const item = NAV.flatMap((group) => group.items).find((entry) => entry.key === event.key);
        if (item) {
          event.preventDefault();
          navigate(item.to);
        }
      }
      armed = 0;
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate]);

  const commands = useMemo<Command[]>(
    () => [
      ...NAV.flatMap((group) =>
        group.items.map<Command>((item) => ({
          id: `go:${item.to}`,
          label: item.label,
          hint: item.soon ? "Coming soon" : `g ${item.key}`,
          icon: <item.icon size={14} {...ICON} />,
          group: "Go to",
          keywords: group.label,
          run: () => navigate(item.to),
        })),
      ),
      {
        id: "tour",
        label: "Take the tour",
        icon: <Icon.Tour size={14} {...ICON} />,
        group: "Actions",
        keywords: "help onboarding guide",
        run: () => tour.start(MAIN_TOUR, "main"),
      },
      {
        id: "theme",
        label: `Theme: ${theme} → ${theme === "light" ? "dark" : theme === "dark" ? "system" : "light"}`,
        icon: <Icon.Moon size={14} {...ICON} />,
        group: "Actions",
        keywords: "dark light system appearance",
        run: () => setTheme(theme === "light" ? "dark" : theme === "dark" ? "system" : "light"),
      },
      {
        id: "shortcuts",
        label: "Keyboard shortcuts",
        icon: <Icon.Keyboard size={14} {...ICON} />,
        group: "Actions",
        run: () => setShortcuts(true),
      },
      {
        id: "connect",
        label: "Connect a Telegram account",
        icon: <Icon.Phone size={14} {...ICON} />,
        group: "Actions",
        keywords: "seller login profile settings",
        run: () => navigate("/profile?connect=1"),
      },
      {
        id: "import",
        label: "Import a folder",
        icon: <Icon.Imports size={14} {...ICON} />,
        group: "Actions",
        run: () => navigate("/imports"),
      },
      {
        id: "lock",
        label: "Lock the vault",
        icon: <Icon.Lock size={14} {...ICON} />,
        group: "Actions",
        run: () => setConfirmLock(true),
      },
    ],
    [navigate, tour, theme, setTheme],
  );

  const tools = useMemo(
    () => (
      <>
        <button
          type="button"
          onClick={() => setPalette(true)}
          title="Search or jump anywhere (Ctrl+K)"
          data-tour="search"
          className="press hidden h-[30px] items-center gap-2 rounded-[8px] border border-line-strong bg-surface pl-2.5 pr-1.5 text-[12px] text-muted hover:bg-sunken hover:text-ink lg:inline-flex"
        >
          <Icon.Search size={13} {...ICON} />
          <span className="w-[120px] text-left">Search or jump…</span>
          <Kbd>Ctrl K</Kbd>
        </button>
        <HelpMenu />
        <NotificationBell />
        <ThemeButton />
        <IconButton label="Lock the vault" onClick={() => setConfirmLock(true)} tone="danger">
          <Icon.Lock size={15} {...ICON} />
        </IconButton>
      </>
    ),
    [],
  );

  return (
    <HeaderToolsContext.Provider value={tools}>
      <div className="flex h-full overflow-hidden bg-app text-ink">
        <Sidebar collapsed={railCollapsed} onToggle={toggle} canToggle={!cramped} />
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          <SystemBanner />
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
              <Route path="/profile" element={<ProfilePage />} />
              <Route path="/profile/:phone" element={<AccountDetailPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/lab" element={<AccountsLabPage />} />
              <Route path="*" element={<Navigate to="/dashboard" replace />} />
            </Routes>
          </main>
          <StatusBar />
        </div>
      </div>

      <CommandPalette open={palette} onClose={() => setPalette(false)} commands={commands} />
      {shortcuts && <Shortcuts onClose={() => setShortcuts(false)} />}
      <WelcomeDialog />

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
    </HeaderToolsContext.Provider>
  );
}

/**
 * One strip across the top, for the condition that changes what every screen means.
 *
 * Only three things qualify. Safe mode off means a run can destroy an account. A stopped
 * worker means nothing scheduled is happening. A development instance on the fake Telegram
 * means nothing on screen is real. Anything narrower belongs on the screen it affects, or
 * in the bell — a banner for a local problem teaches people to close banners.
 */
function SystemBanner() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const data = health.data;
  if (!data) return null;

  if (!data.worker_running) {
    return (
      <Banner tone="bad" icon={<Icon.Alert size={13} {...ICON} />}>
        The worker is not running. Nothing scheduled will happen — no price refresh, no
        verification sweep, no backup.
      </Banner>
    );
  }

  if (data.telegram_fake) {
    return (
      <Banner tone="info" icon={<Icon.Lab size={13} {...ICON} />}>
        Development instance: every Telegram call goes to an in-memory fake. Nothing here talks
        to a real account or a real buyer.
      </Banner>
    );
  }

  if (!data.safe_mode) {
    return (
      <Banner tone="warn" icon={<Icon.Insecure size={13} {...ICON} />}>
        Safe mode is off. A live run can sign accounts out, and that cannot be undone.
      </Banner>
    );
  }

  return null;
}

/* ===================================================================== sidebar */

function Sidebar({
  collapsed,
  onToggle,
  canToggle = true,
}: {
  collapsed: boolean;
  onToggle: () => void;
  /** False while the window is too narrow to expand into — the control would do nothing. */
  canToggle?: boolean;
}) {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const dashboard = useQuery({
    queryKey: ["dashboard"],
    queryFn: api.dashboard,
    refetchInterval: 60_000,
  });

  const badges: Record<string, number> = {
    attention: (dashboard.data?.needs_attention ?? 0) + (dashboard.data?.unreviewed_unknowns ?? 0),
    quarantine: health.data?.open_quarantine ?? 0,
  };

  return (
    <nav
      data-tour="nav"
      className={cx(
        "flex shrink-0 flex-col border-r border-rail-line bg-rail text-rail-ink transition-[width] duration-150",
        collapsed ? "w-[60px]" : "w-[216px]",
      )}
    >
      {/* The brand block is the same height as a page's topbar, so the two form one band. */}
      <div
        className={cx(
          "flex h-[56px] shrink-0 items-center border-b border-rail-line",
          collapsed ? "justify-center px-2" : "justify-between pl-3.5 pr-2",
        )}
      >
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-[9px] bg-accent text-accent-ink shadow-sm">
            <Icon.Sell size={15} {...ICON} />
          </span>
          {!collapsed && canToggle && (
            <div className="min-w-0">
              <p className="truncate text-[13px] font-semibold leading-tight text-rail-ink">TG Sell</p>
              <p className="truncate text-[10.5px] leading-tight text-rail-muted">Automations</p>
            </div>
          )}
        </div>
        {!collapsed && (
          <button
            type="button"
            onClick={onToggle}
            title="Collapse sidebar (Ctrl+B)"
            aria-label="Collapse sidebar"
            className="press flex h-7 w-7 items-center justify-center rounded-[7px] text-rail-muted hover:bg-rail-raised hover:text-rail-ink"
          >
            <Icon.CollapseSidebar size={15} {...ICON} />
          </button>
        )}
      </div>

      <div className={cx("scroll-area flex-1 py-3", collapsed ? "px-2" : "px-2.5")}>
        {NAV.map((group, index) => (
          <div key={group.label} className={index > 0 ? "mt-4" : undefined}>
            {collapsed ? (
              index > 0 && <div className="mx-2 mb-2 border-t border-rail-line" />
            ) : (
              <p className="mb-1 px-2.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-rail-muted">
                {group.label}
              </p>
            )}
            <ul className="space-y-[2px]">
              {group.items.map((item) => (
                <NavRow
                  key={item.to}
                  item={item}
                  collapsed={collapsed}
                  badge={item.badge ? badges[item.badge] : 0}
                />
              ))}
            </ul>
          </div>
        ))}
      </div>

      <RailStatus collapsed={collapsed} onToggle={canToggle ? onToggle : undefined} />
    </nav>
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
        data-tour={`nav-${item.to.slice(1)}`}
        className={({ isActive }) =>
          cx(
            "press relative flex h-[34px] items-center gap-2.5 rounded-[8px] text-[12.5px] font-medium",
            collapsed ? "justify-center px-0" : "px-2.5",
            isActive
              ? "bg-rail-raised text-rail-ink shadow-[inset_2px_0_0_var(--c-rail-accent)]"
              : "text-rail-muted hover:bg-rail-raised hover:text-rail-ink",
          )
        }
      >
        {({ isActive }) => (
          <>
            <item.icon
              size={16}
              {...ICON}
              className={cx("shrink-0", isActive ? "text-rail-accent" : "")}
            />
            {!collapsed && <span className="truncate">{item.label}</span>}
            {!collapsed && item.soon && (
              <span className="ml-auto rounded-full bg-rail-raised px-1.5 py-px text-[9.5px] font-semibold uppercase tracking-wide text-rail-accent ring-1 ring-rail-line">
                soon
              </span>
            )}
            {!collapsed && badge > 0 && (
              <span
                className={cx(
                  "ml-auto inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1.5 text-[10.5px] font-bold tabular-nums",
                  item.badge === "attention" ? "bg-warn text-white" : "bg-rail-raised text-rail-ink ring-1 ring-rail-line",
                )}
              >
                {badge > 99 ? "99+" : badge}
              </span>
            )}
            {collapsed && badge > 0 && (
              <span
                className="absolute right-[7px] top-[6px] h-[7px] w-[7px] rounded-full bg-warn ring-2 ring-[var(--c-rail)]"
                aria-hidden="true"
              />
            )}
          </>
        )}
      </NavLink>
    </li>
  );
}

/** The bottom of the rail: worker · vault · safe mode, and the collapse control when the
 *  rail is narrow. Always visible, because a stopped worker should never be something you
 *  find out by navigating somewhere. */
function RailStatus({
  collapsed,
  onToggle,
}: {
  collapsed: boolean;
  /** Absent while the window is too narrow to expand into: no control rather than a dead one. */
  onToggle?: () => void;
}) {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const data = health.data;
  // Until `/health` answers we do not know any of this. Saying "Worker stopped" and
  // "Safe mode OFF" as a *loading* state is alarming and untrue, and it appeared on every
  // cold start.
  const unknown = !data;
  const rows = [
    {
      label: "Worker",
      ok: !!data?.worker_running,
      text: unknown ? "checking…" : data?.worker_running ? "running" : "stopped",
    },
    {
      label: "Vault",
      ok: !!data?.vault_unlocked,
      text: unknown ? "checking…" : data?.vault_unlocked ? "unlocked" : "locked",
    },
    {
      label: "Safe mode",
      ok: !!data?.safe_mode,
      text: unknown ? "checking…" : data?.safe_mode ? "on" : "OFF",
      bad: data ? !data.safe_mode : false,
    },
  ];

  if (collapsed) {
    return (
      <div className="flex shrink-0 flex-col items-center gap-2 border-t border-rail-line px-2 py-2.5">
        <div className="flex items-center gap-1" title={rows.map((r) => `${r.label}: ${r.text}`).join(" · ")}>
          {rows.map((row) => (
            <span
              key={row.label}
              className={cx("h-[6px] w-[6px] rounded-full", row.ok ? "bg-good" : "bg-bad", row.bad && "live-dot")}
            />
          ))}
        </div>
        {onToggle && (
          <button
            type="button"
            onClick={onToggle}
            title="Expand sidebar (Ctrl+B)"
            aria-label="Expand sidebar"
            className="press flex h-7 w-7 items-center justify-center rounded-[7px] text-rail-muted hover:bg-rail-raised hover:text-rail-ink"
          >
            <Icon.ExpandSidebar size={15} {...ICON} />
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="shrink-0 border-t border-rail-line p-2.5" data-tour="rail-status">
      <div className="rounded-[9px] bg-rail-raised px-2.5 py-2 ring-1 ring-rail-line">
        {rows.map((row) => (
          <div key={row.label} className="flex items-center justify-between py-[2px] text-[11px]">
            <span className="text-rail-muted">{row.label}</span>
            <span className={cx("flex items-center gap-1.5 font-medium", row.bad ? "text-bad" : "text-rail-ink")}>
              <span className={cx("h-[6px] w-[6px] rounded-full", row.ok ? "bg-good" : "bg-bad", row.bad && "live-dot")} />
              {row.text}
            </span>
          </div>
        ))}
        <div className="mt-1 flex items-center justify-between border-t border-rail-line pt-1.5 text-[10.5px] text-rail-muted">
          <span className="tabular-nums">{data?.accounts ?? 0} accounts</span>
          <span>v{data?.version ?? "—"}</span>
        </div>
      </div>
    </div>
  );
}

/**
 * One button, cycling light → dark → system.
 *
 * The icon shows what is in force — the sun, the moon, or the monitor when the machine is
 * deciding — and the tooltip says what a click will do next.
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
      data-tour="theme"
    >
      {current}
    </IconButton>
  );
}

/* =================================================================== status bar */

/** The strip along the bottom of the window. */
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
            label={!data ? "Checking…" : data.worker_running ? "Worker running" : "Worker stopped"}
          />
          {data && (
            <Dot
              ok={data.safe_mode}
              label={data.safe_mode ? "Safe mode on" : "Safe mode OFF — sales are irreversible"}
              tone={data.safe_mode ? "good" : "bad"}
            />
          )}
          {!!data?.pending_tasks && (
            <span className="flex items-center gap-1.5 tabular-nums">
              <Icon.Spinner size={11} {...ICON} className="animate-spin text-faint" />
              {data.pending_tasks} task{data.pending_tasks === 1 ? "" : "s"} queued
            </span>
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
          <span className="hidden items-center gap-1 md:flex">
            <Kbd>Ctrl K</Kbd>
            <span className="text-faint">jump</span>
          </span>
          <span className="text-faint">v{data?.version ?? "—"}</span>
        </>
      }
    />
  );
}

function Dot({ ok, label, tone }: { ok: boolean; label: string; tone?: "good" | "bad" }) {
  const good = tone ? tone === "good" : ok;
  return (
    <span className="flex min-w-0 items-center gap-1.5" title={label}>
      <span className={cx("h-[6px] w-[6px] shrink-0 rounded-full", good ? "bg-good" : "bg-bad")} />
      <span className="truncate">{label}</span>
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
      <div className="w-full max-w-[400px]">
        <div className="mb-5 flex items-center gap-3">
          <span className="flex h-11 w-11 items-center justify-center rounded-[12px] bg-accent text-accent-ink shadow-sm">
            <Icon.Sell size={20} {...ICON} />
          </span>
          <div>
            <p className="text-[16px] font-semibold leading-tight text-ink">TG Sell Automations</p>
            <p className="text-[11.5px] text-muted">Inventory · prices · recorded sales</p>
          </div>
        </div>

        <div className="panel dialog-in p-6">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-[9px] bg-accent-soft text-accent">
              {initialised ? <Icon.Lock size={16} {...ICON} /> : <Icon.Vault size={16} {...ICON} />}
            </span>
            <h1 className="text-[15px] font-semibold leading-tight text-ink">
              {initialised ? "Unlock the vault" : "Set a passphrase"}
            </h1>
          </div>

          <p className="mt-3 text-[12.5px] leading-relaxed text-muted">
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
                className={cx(inputClass, "h-[38px] text-[14px]")}
                value={passphrase}
                onChange={(event) => setPassphrase(event.target.value)}
              />
            </Field>
            {error && (
              <p className="flex items-start gap-2 rounded-[8px] bg-bad-soft px-2.5 py-2 text-[11.5px] text-bad">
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
        <p className="mt-3 text-center text-[11px] text-faint">
          Runs on 127.0.0.1 only. Nothing leaves this machine except what you send to a buyer.
        </p>
      </div>
    </div>
  );
}
