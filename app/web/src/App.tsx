/**
 * The shell: the rail, the topbar tools, routes, the status footer, and the sign-in screens.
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
 *
 * Since 2026-09-05 a session names a person. The gate in front of the shell has four faces
 * — first run, the passphrase alone (an installation nobody has claimed), the sign-in form,
 * and the code step — and the rail carries who is signed in. What each person may *see* is
 * decided here from the permissions the session reports; what they may *do* is decided on
 * the server for every request, whatever this file draws.
 */

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError } from "./api/client";
import { useLiveEvents } from "./api/live";
import type { Session, User } from "./api/client";
import { ErrorBoundary } from "./components/boundary";
import { CommandPalette, useCommandHotkey, type Command } from "./components/command";
import * as Icon from "./components/icons";
import { ICON } from "./components/icons";
import { NotificationBell } from "./components/notifications";
import { ThemeProvider, useTheme } from "./components/theme";
import { ToastProvider } from "./components/toast";
import { TourProvider, useTour } from "./components/tour";
import {
  Banner,
  Button,
  ConfirmDialog,
  Dropdown,
  Field,
  Footer,
  HeaderToolsContext,
  IconButton,
  Kbd,
  MenuDivider,
  MenuItem,
  MenuLabel,
  SecretInput,
  cx,
  inputClass,
  problemOf,
  useHotkey,
} from "./components/ui";
import { AccountPage } from "./features/account/AccountPage";
import { Avatar } from "./features/account/Avatar";
import { ClaimDialog, EMPTY_OWNER, OwnerFields, ownerReady } from "./features/account/Claim";
import { ROLE_LABEL, permissionsOf, useCan } from "./features/account/session";
import { ActivityPage } from "./features/activity/ActivityPage";
import { BuyersPage } from "./features/buyers/BuyersPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { ImportsPage } from "./features/imports/ImportsPage";
import { InventoryPage } from "./features/inventory/InventoryPage";
import { RunsPage } from "./features/inventory/RunsPage";
import { HelpMenu, Shortcuts, WelcomeDialog } from "./features/onboarding/HelpMenu";
import { MAIN_TOUR } from "./features/onboarding/tourSteps";
import { UsersPage } from "./features/people/UsersPage";
import { PricesPage } from "./features/prices/PricesPage";
import { AccountDetailPage } from "./features/profile/AccountDetailPage";
import { ProfilePage } from "./features/profile/ProfilePage";
import { SalesPage } from "./features/sales/SalesPage";
import { SettingsPage } from "./features/settings/SettingsPage";

type NavItem = {
  to: string;
  label: string;
  icon: typeof Icon.Dashboard;
  badge?: "sellable" | "quarantine";
  key: string;
  /** Drawn only for a person holding this permission. The server decides regardless. */
  permission?: string;
};

/**
 * The navigation, grouped by what you are *doing* rather than listed flat.
 *
 * Ten equal-weight items is a list you re-read every time. Three short groups — the day's
 * work, the money, the machinery — is a shape you learn once.
 */
const NAV: { label: string; items: NavItem[] }[] = [
  {
    label: "Trade",
    items: [
      { to: "/dashboard", label: "Dashboard", icon: Icon.Dashboard, key: "d" },
      { to: "/inventory", label: "Inventory", icon: Icon.Inventory, badge: "sellable", key: "i" },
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
    // Order asked for by the operator, and it happens to be the order of the work: bring
    // stock in, connect the accounts that sell it, decide who else may sign in, configure,
    // then read what happened.
    items: [
      { to: "/imports", label: "Imports", icon: Icon.Imports, badge: "quarantine", key: "t" },
      // "Profile" described a person; this page is a list of connected Telegram accounts and
      // always was. `Icon.Phone` over `Icon.Profile` for the same reason — the avatar glyph
      // said "your account here", when the page is about several accounts elsewhere.
      { to: "/profile", label: "Telegram accounts", icon: Icon.Phone, key: "u" },
      // Who can sign in, and how they are grouped. They had a group of their own for a day;
      // the operator put them here, between the accounts the app sells from and the
      // settings. Drawn only for someone who may read them — a member sees no such rows
      // rather than a page that refuses.
      { to: "/users", label: "Users", icon: Icon.People, key: "o", permission: "users.read" },
      // *My account* is deliberately not here: the person's own icon at the foot of the rail
      // opens it, and a page reachable from two places on the same strip is one place too many.
      { to: "/settings", label: "Settings", icon: Icon.Settings, key: "," },
      { to: "/activity", label: "Activity log", icon: Icon.ActivityLog, key: "a" },
    ],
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
          className="rounded-[6px] bg-accent px-3 py-1.5 text-[12.5px] font-medium text-accent-ink"
        >
          Try again
        </button>
      </div>
    );
  }
  const state = session.data;
  if (!state.authenticated) {
    if (!state.initialised) return <RegisterScreen />;
    if (state.twofa_required) return <CodeScreen pendingId={state.twofa_pending_id} />;
    if (state.users_exist) return <SignInScreen unlocked={state.unlocked} />;
    return <UnlockScreen />;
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
  // One live feed per signed-in shell: prices, alerts, sales and runs invalidate their
  // queries the moment the server writes them (D58). Every timer below it stays.
  useLiveEvents();
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const tour = useTour();
  const { theme, setTheme } = useTheme();
  const { can, user } = useCan();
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
  const signOut = useMutation({
    mutationFn: api.logout,
    onSuccess: () => {
      queryClient.clear();
      queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  // The groups this person may see. The server still refuses what the rail hides.
  const nav = useMemo(
    () =>
      NAV.map((group) => ({
        ...group,
        items: group.items.filter((item) => !item.permission || can(item.permission)),
      })).filter((group) => group.items.length > 0),
    [can],
  );

  // A temporary password opens nothing but the account page (the server refuses the rest
  // with `auth.password_change_required`), so land there rather than on a wall of 403s.
  useEffect(() => {
    if (user?.must_change_password && !location.pathname.startsWith("/account")) {
      navigate("/account?tab=security", { replace: true });
    }
  }, [user?.must_change_password, location.pathname, navigate]);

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
        const item = nav.flatMap((group) => group.items).find((entry) => entry.key === event.key);
        if (item) {
          event.preventDefault();
          navigate(item.to);
        }
      }
      armed = 0;
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, nav]);

  const commands = useMemo<Command[]>(
    () => [
      ...nav.flatMap((group) =>
        group.items.map<Command>((item) => ({
          id: `go:${item.to}`,
          label: item.label,
          hint: `g ${item.key}`,
          icon: <item.icon size={14} {...ICON} />,
          group: "Go to",
          keywords: group.label,
          run: () => navigate(item.to),
        })),
      ),
      {
        // The button on Inventory only appears while something is running. This is how you
        // reach the board the rest of the time — to read what a run did after it finished,
        // which is exactly what §121 took away when the run list came off Inventory.
        id: "runs",
        label: "Live runs",
        icon: <Icon.Sell size={14} {...ICON} />,
        group: "Go to",
        keywords: "selling workflows monitor console board live",
        run: () => navigate("/runs"),
      },
      {
        // Not in the rail (the foot icon opens it); still one keystroke away from anywhere.
        id: "account",
        label: "My account",
        icon: <Icon.Account size={14} {...ICON} />,
        group: "Go to",
        keywords: "profile password two-factor login activity me",
        run: () => navigate("/account"),
      },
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
      ...(user
        ? [
            {
              id: "signout",
              label: "Sign out",
              icon: <Icon.LogOut size={14} {...ICON} />,
              group: "Actions" as const,
              keywords: "logout leave",
              run: () => signOut.mutate(),
            },
          ]
        : []),
      ...(can("vault.lock")
        ? [
            {
              id: "lock",
              label: "Lock the vault",
              icon: <Icon.Lock size={14} {...ICON} />,
              group: "Actions" as const,
              run: () => setConfirmLock(true),
            },
          ]
        : []),
    ],
    [navigate, tour, theme, setTheme, nav, user, can, signOut],
  );

  /* The search box is drawn on the Dashboard and nowhere else.
     It leads the header, on the left beside the page title, because it is how you *leave* a
     page — but on a page you are working in, a box that only opens the palette is a control
     the rail already offers and Ctrl+K opens from anywhere. Drawn on nine headers it was
     nine copies of the same affordance; drawn on the one screen you arrive at, it is a
     starting point. The shortcut is unchanged and still works on every page. */
  const onDashboard = location.pathname === "/dashboard" || location.pathname === "/";

  const tools = useMemo(
    () => ({
      lead: onDashboard ? (
        <button
          type="button"
          onClick={() => setPalette(true)}
          title="Search or jump anywhere (Ctrl+K)"
          data-tour="search"
          className="press hidden h-[30px] items-center gap-2 rounded-[6px] border border-line-strong bg-surface pl-2.5 pr-1.5 text-[12px] text-muted hover:bg-sunken hover:text-ink lg:inline-flex"
        >
          <Icon.Search size={13} {...ICON} />
          <span className="w-[200px] text-left">Search or jump…</span>
          <Kbd>Ctrl K</Kbd>
        </button>
      ) : null,
      // The right is the state of the machine, worst-first: the guard, then help, then the
      // bell.
      trail: (
        <>
          <SafeModeIndicator />
          <HelpMenu />
          <NotificationBell />
          {/* The theme and the lock used to sit here as well as nowhere else. They are
              machine-level controls, not page tools, so they now live once — at the foot of
              the rail, beside the frame they belong to. */}
        </>
      ),
    }),
    [onDashboard],
  );

  return (
    <HeaderToolsContext.Provider value={tools}>
      <div className="flex h-full overflow-hidden bg-app text-ink">
        <Sidebar
          groups={nav}
          collapsed={railCollapsed}
          onToggle={toggle}
          canToggle={!cramped}
          canLock={can("vault.lock")}
          onLock={() => setConfirmLock(true)}
          user={user}
          onSignOut={() => signOut.mutate()}
          signingOut={signOut.isPending}
        />
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          <SystemBanner />
          <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <Routes>
              <Route path="/" element={<Navigate to="/dashboard" replace />} />
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/inventory" element={<InventoryPage />} />
              {/* The board behind Inventory's *Live runs* button. Not in the rail: it is empty
                  most of the time, and an eleventh permanent item costs every other page a
                  little. Reachable from the button, from the palette, and by URL. */}
              <Route path="/runs" element={<RunsPage />} />
              <Route path="/sell" element={<Navigate to="/inventory" replace />} />
              <Route path="/prices" element={<PricesPage />} />
              <Route path="/sales" element={<SalesPage />} />
              <Route path="/buyers" element={<BuyersPage />} />
              <Route path="/imports" element={<ImportsPage />} />
              <Route path="/activity" element={<ActivityPage />} />
              <Route path="/profile" element={<ProfilePage />} />
              <Route path="/profile/:phone" element={<AccountDetailPage />} />
              {/* Each tab is a URL, so it can be linked, bookmarked, opened in a second
                  window and reached with Back. The tab was component state, which meant
                  every one of the four tabs was the same address: a reload dropped the
                  operator back on Overview, Back left the page entirely, and there was no
                  way to send anyone "look at this account's buyer history". */}
              <Route path="/profile/:phone/:tab" element={<AccountDetailPage />} />
              <Route path="/account" element={<AccountPage />} />
              <Route
                path="/users"
                element={can("users.read") ? <UsersPage /> : <Navigate to="/account" replace />}
              />
              {/* The Teams page went on 2026-09-05 (D60): a team is a label on the person. */}
              <Route path="/teams" element={<Navigate to="/users" replace />} />
              <Route path="/settings" element={<SettingsPage />} />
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
              The data key is dropped from memory and <strong>everyone</strong> is signed out —
              every screen goes blank until someone enters the passphrase again.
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
 * Only four things qualify. Safe mode off means a run can destroy an account. A stopped
 * worker means nothing scheduled is happening. A development instance on the fake Telegram
 * means nothing on screen is real. And an installation nobody has claimed is one where the
 * passphrase alone still opens everything — a state worth ending. Anything narrower belongs
 * on the screen it affects, or in the bell — a banner for a local problem teaches people to
 * close banners.
 */
function SystemBanner() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });
  const [claiming, setClaiming] = useState(false);
  const data = health.data;

  if (session.data?.claim_required) {
    return (
      <>
        <Banner
          tone="info"
          icon={<Icon.Account size={13} {...ICON} />}
          action={
            <Button size="sm" variant="primary" onClick={() => setClaiming(true)}>
              Create your account
            </Button>
          }
        >
          You are in with the passphrase alone. Create the owner account so that sign-ins name a
          person — the passphrase keeps unlocking the vault.
        </Banner>
        {claiming && <ClaimDialog onClose={() => setClaiming(false)} />}
      </>
    );
  }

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

  // Safe mode used to be the third banner here. It is now `SafeModeIndicator` in the header,
  // because it is a *standing state* rather than an event: the banner said the same sentence
  // on every screen for as long as the guard was down, and a strip that never changes is a
  // strip people stop reading. The indicator is always present, always shows which way the
  // guard is set, and is one click from the switch that changes it.
  //
  // The two conditions left are genuinely abnormal and genuinely temporary.

  return null;
}

/**
 * Safe mode, in the frame rather than across it.
 *
 * A glyph, not a word: it sits in a row of icons and a label made it the only thing in the
 * header shouting. Colour is deliberately not the only signal — the shield changes shape as
 * well as hue (guarded vs struck through), and the title and accessible name say which state
 * it is in outright, so it still reads for someone who cannot separate this green from this
 * amber, and for a screen reader.
 *
 * Clicking it goes to the switch. That is the point of putting it here: the old banner
 * announced the problem on every screen and offered no way to fix it, because until now
 * there was none short of editing `.env` and restarting.
 */
function SafeModeIndicator() {
  const navigate = useNavigate();
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const on = health.data?.safe_mode;
  if (on === undefined) return null;

  const label = on
    ? "Safe mode is on — nothing can sign an account out except a sale you confirmed. Open Site Settings."
    : "Safe mode is OFF — a live run can sign accounts out, and that cannot be undone. Open Site Settings.";

  return (
    <button
      type="button"
      onClick={() => navigate("/settings?tab=site")}
      title={label}
      aria-label={label}
      data-tour="safe-mode"
      className={cx(
        "press inline-flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-[6px]",
        on
          ? "text-good hover:bg-good-soft"
          : "border border-warn bg-warn-soft text-warn",
      )}
    >
      {on ? <Icon.Secure size={16} {...ICON} /> : <Icon.Insecure size={16} {...ICON} />}
    </button>
  );
}

/* ===================================================================== sidebar */

function Sidebar({
  groups,
  collapsed,
  onToggle,
  canToggle = true,
  canLock,
  onLock,
  user,
  onSignOut,
  signingOut,
}: {
  groups: typeof NAV;
  collapsed: boolean;
  onToggle: () => void;
  /** False while the window is too narrow to expand into — the control would do nothing. */
  canToggle?: boolean;
  /** Only an owner or admin may drop the key for everyone; a member sees a dead padlock. */
  canLock: boolean;
  /** Raises the shell's own confirm dialog, so the rail and the command palette share one. */
  onLock: () => void;
  user: User | null;
  onSignOut: () => void;
  signingOut: boolean;
}) {
  // One query, not two: the rail no longer reads the dashboard, because nothing it draws
  // comes from there any more.
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });

  const quarantine = health.data?.open_quarantine ?? 0;
  //: Live stock. The badge beside Inventory used to carry offers wanting attention — a
  //: different thing about a different noun — and the operator read it as a count of numbers
  //: twice, once out loud. It is now the count they were reading it as. What wants attention
  //: is in the bell, which is the thing built to hold it.
  const sellable = health.data?.sellable ?? 0;

  const badges: Record<string, number> = {
    sellable,
    quarantine,
  };

  const badgeTitles: Record<string, string> = {
    sellable: `${sellable} number${sellable === 1 ? "" : "s"} ready to sell`,
    quarantine: `${quarantine} number${quarantine === 1 ? "" : "s"} in quarantine`,
  };

  return (
    <nav
      data-tour="nav"
      // The rail's edge is drawn by `.rail-edge` rather than a border, so the open page's
      // tab can lie over it and read as attached to the page (styles.css).
      className={cx(
        "rail-edge flex shrink-0 flex-col bg-rail text-rail-ink transition-[width] duration-150",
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
          <BrandMark />
          {!collapsed && canToggle && (
            <div className="min-w-0">
              <p className="truncate text-[13px] font-semibold leading-tight text-rail-ink">TG Sell</p>
              <p className="truncate font-mono text-[9.5px] uppercase leading-tight tracking-[0.1em] text-rail-muted">
                Automations
              </p>
            </div>
          )}
        </div>
      </div>

      <div className={cx("rail-scroll flex-1 py-3", collapsed ? "px-2" : "px-2.5")}>
        {groups.map((group, index) => (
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
                  badgeTitle={item.badge ? badgeTitles[item.badge] : undefined}
                />
              ))}
            </ul>
          </div>
        ))}
      </div>

      <RailFoot
        collapsed={collapsed}
        onToggle={canToggle ? onToggle : undefined}
        onLock={onLock}
        canLock={canLock}
        user={user}
        onSignOut={onSignOut}
        signingOut={signingOut}
      />
    </nav>
  );
}

/**
 * Who is signed in, as one control among the rail foot's icons.
 *
 * It was a two-line chip above the foot — name and role — and the operator asked for the
 * name to go: the rail is for navigating, and a strip that names you on every screen is a
 * label nobody reads twice. The picture (or initials) in a button the size of the lock, the
 * theme and the collapse beside it says who as well, and opens the same three things: the
 * account page, the login activity, and sign out. The name and role live in the tooltip and
 * at the head of the menu.
 */
function UserButton({
  user,
  onSignOut,
  signingOut,
}: {
  user: User | null;
  onSignOut: () => void;
  signingOut: boolean;
}) {
  const navigate = useNavigate();
  const name = user ? user.full_name || user.username : "Operator";
  const role = user ? ROLE_LABEL[user.role] : "passphrase session";
  return (
    <Dropdown
      align="left"
      side="top"
      width={220}
      trigger={({ toggle, open }) => (
        <IconButton
          label={`${name} · ${role} — account, login activity, sign out`}
          active={open}
          onClick={toggle}
          data-tour="user-chip"
        >
          {user ? (
            <Avatar user={user} src={api.userAvatarUrl(user.id, user.avatar_at)} size={18} className="ring-rail-line" />
          ) : (
            <Icon.Account size={15} {...ICON} />
          )}
        </IconButton>
      )}
    >
      {(close) => (
        <>
          <MenuLabel>
            {name}
            <span className="ml-1.5 normal-case tracking-normal text-faint">· {role}</span>
          </MenuLabel>
          <MenuItem
            icon={<Icon.Account size={14} {...ICON} />}
            onClick={() => {
              close();
              navigate("/account");
            }}
          >
            My account
          </MenuItem>
          <MenuItem
            icon={<Icon.SignIn size={14} {...ICON} />}
            onClick={() => {
              close();
              navigate("/account?tab=activity");
            }}
          >
            Login activity
          </MenuItem>
          <MenuDivider />
          <MenuItem
            icon={<Icon.LogOut size={14} {...ICON} />}
            disabled={signingOut}
            onClick={() => {
              close();
              onSignOut();
            }}
          >
            {user ? "Sign out" : "End this session"}
          </MenuItem>
        </>
      )}
    </Dropdown>
  );
}

/**
 * The mark: a numero sign on the ink-blue tile.
 *
 * The stock this app keeps is phone numbers, and the books it keeps are numbered rows — № is
 * the one glyph that says both, and the buyers this operator deals with write it on their
 * own receipts. Set in the mono, like every other figure on the screen.
 */
function BrandMark({ size = 30 }: { size?: number }) {
  return (
    <span
      aria-hidden="true"
      className="flex shrink-0 select-none items-center justify-center rounded-[6px] bg-accent font-mono font-semibold leading-none text-accent-ink shadow-sm"
      style={{ width: size, height: size, fontSize: Math.round(size * 0.58) }}
    >
      №
    </span>
  );
}

/**
 * One row of the rail. The open page's row is a tab cut from the page: the page's own
 * paper, joined to it across the rail's edge — the thumb index of a ledger, where the open
 * section is the one whose tab you can see the paper of.
 */
function NavRow({
  item,
  collapsed,
  badge,
  badgeTitle,
}: {
  item: NavItem;
  collapsed: boolean;
  badge: number;
  /** What the number is a count of. Without it an amber 1 is just an amber 1. */
  badgeTitle?: string;
}) {
  // The list has 10px of padding on its right (8px collapsed); the tab extends through it
  // to the rail's edge. That is inside the scroll region's padding box, so it is not clipped.
  const reach = collapsed ? 8 : 10;
  return (
    <li>
      <NavLink
        to={item.to}
        title={collapsed ? item.label : undefined}
        data-tour={`nav-${item.to.slice(1)}`}
        style={({ isActive }) =>
          isActive ? { marginRight: -reach, paddingRight: collapsed ? reach : 10 } : undefined
        }
        className={({ isActive }) =>
          cx(
            "press relative flex h-[34px] items-center gap-2.5 text-[12.5px] font-medium",
            collapsed ? "justify-center px-0" : "px-2.5",
            isActive
              ? "tab"
              : "rounded-[6px] text-rail-muted hover:bg-rail-raised hover:text-rail-ink",
          )
        }
      >
        {({ isActive }) => (
          <>
            <item.icon
              size={16}
              {...ICON}
              className={cx("shrink-0", isActive ? "text-accent" : "")}
            />
            {!collapsed && <span className="truncate">{item.label}</span>}
            {!collapsed && badge > 0 && (
              <span
                title={badgeTitle || undefined}
                className={cx(
                  "ml-auto inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1.5 font-mono text-[10.5px] font-semibold tabular-nums",
                  isActive
                    ? "bg-sunken text-muted ring-1 ring-line"
                    : "bg-rail-raised text-rail-ink ring-1 ring-rail-line",
                )}
              >
                {badge > 99 ? "99+" : badge}
              </span>
            )}
            {collapsed && badge > 0 && (
              <span
                title={badgeTitle || undefined}
                className={cx(
                  "absolute right-[7px] top-[6px] h-[7px] w-[7px] rounded-full bg-accent ring-2",
                  isActive ? "ring-[var(--c-surface)]" : "ring-[var(--c-rail)]",
                )}
                aria-hidden="true"
              />
            )}
          </>
        )}
      </NavLink>
    </li>
  );
}

/**
 * The foot of the rail: you, lock, theme, collapse. Four controls, nothing to read.
 * (The person joined on 2026-09-05, §157, replacing a name-and-role chip above the foot.)
 *
 * It used to print worker · vault · safe mode · account count · version — five lines of
 * telemetry in the one place a person looks to *navigate*. None of it was actionable there:
 * a stopped worker or safe mode off already raises the banner across the top of the page
 * (`SystemBanner`), which is where an alarm belongs, and the account count is the Inventory
 * page's own headline. What is left is the two machine-level controls that had no home of
 * their own — they were duplicated into the topbar of every page — plus the collapse toggle.
 *
 * The vault state stays, but as the lock button's own appearance rather than as a sentence:
 * a locked vault shows a closed padlock and stops offering to lock again.
 */
function RailFoot({
  collapsed,
  onToggle,
  onLock,
  canLock,
  user,
  onSignOut,
  signingOut,
}: {
  collapsed: boolean;
  /** Absent while the window is too narrow to expand into: no control rather than a dead one. */
  onToggle?: () => void;
  onLock: () => void;
  canLock: boolean;
  user: User | null;
  onSignOut: () => void;
  signingOut: boolean;
}) {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const unlocked = health.data?.vault_unlocked ?? false;

  const lockButton = (
    <IconButton
      label={
        !unlocked
          ? "The vault is already locked"
          : canLock
            ? "Lock the vault (signs everyone out)"
            : "Only an owner or admin can lock the vault"
      }
      disabled={!unlocked || !canLock}
      tone={unlocked && canLock ? "danger" : undefined}
      onClick={onLock}
    >
      {unlocked ? <Icon.Unlock size={15} {...ICON} /> : <Icon.Lock size={15} {...ICON} />}
    </IconButton>
  );

  const collapseButton = onToggle ? (
    <IconButton
      label={collapsed ? "Expand sidebar (Ctrl+B)" : "Collapse sidebar (Ctrl+B)"}
      onClick={onToggle}
    >
      {collapsed ? <Icon.ExpandSidebar size={15} {...ICON} /> : <Icon.CollapseSidebar size={15} {...ICON} />}
    </IconButton>
  ) : null;

  return (
    <div
      data-tour="rail-status"
      className={cx(
        "flex shrink-0 items-center gap-1 border-t border-rail-line py-2",
        collapsed ? "flex-col px-2" : "justify-center px-2.5",
      )}
    >
      <UserButton user={user} onSignOut={onSignOut} signingOut={signingOut} />
      {lockButton}
      <ThemeButton />
      {collapseButton}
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

/**
 * The footer, reduced to what is *true about this connection*.
 *
 * It used to carry Worker / Safe mode / tasks / notifications / Ctrl-K / version — a row of
 * app telemetry in a strip nobody reads for it. The two facts that matter are surfaced where
 * they belong: safe-mode-off already raises the banner across the top (`SystemBanner`), and
 * notifications live in the bell. What is left here is the session: who is connected, from
 * where, on what — real request data, never invented. A loopback address has no city, so its
 * honest label is "Local"; the same fields carry a real client if this is ever put behind a
 * proxy.
 */
function StatusBar() {
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 60_000 });
  const data = session.data;
  const parts = [
    data?.device,
    data?.client_label && `${data.client_label === "Local" ? "Local session" : data.client_label}`,
  ].filter(Boolean);

  return (
    <Footer
      left={
        <span className="flex items-center gap-1.5" title="This session is private to your machine.">
          <Icon.Secure size={11} {...ICON} className="text-good" />
          <span className="text-muted">
            {data?.user ? (
              <>
                Signed in as <span className="text-ink">{data.user.username}</span> ·{" "}
                {ROLE_LABEL[data.user.role]}
              </>
            ) : (
              "Private session"
            )}
          </span>
        </span>
      }
      right={
        parts.length > 0 ? (
          <span className="flex items-center gap-1.5 text-faint">
            {data?.device && <span>{data.device}</span>}
            {data?.device && data?.client_label && <span className="text-line-strong">·</span>}
            {data?.client_label && (
              <span className="inline-flex items-center gap-1">
                <Icon.Globe size={10} {...ICON} />
                {data.client_label === "Local" ? "Local (127.0.0.1)" : data.client_label}
              </span>
            )}
          </span>
        ) : null
      }
    />
  );
}

/* ================================================================ the gate */

/** The frame every sign-in screen shares: the mark, the name, one panel, one footnote. */
function GateFrame({
  subtitle,
  icon,
  title,
  children,
  wide,
}: {
  subtitle: string;
  icon: ReactNode;
  title: string;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <div className="flex h-full items-center justify-center overflow-y-auto bg-app p-6">
      <div className={cx("w-full", wide ? "max-w-[560px]" : "max-w-[400px]")}>
        <div className="mb-5 flex items-center gap-3">
          <BrandMark size={44} />
          <div>
            <p className="text-[16px] font-semibold leading-tight text-ink">TG Sell Automations</p>
            <p className="text-[11.5px] text-muted">{subtitle}</p>
          </div>
        </div>
        <div className="panel dialog-in p-6">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-[7px] bg-accent-soft text-accent">
              {icon}
            </span>
            <h1 className="text-[15px] font-semibold leading-tight text-ink">{title}</h1>
          </div>
          {children}
        </div>
        <p className="mt-3 text-center text-[11px] text-faint">
          Runs on 127.0.0.1 only. Nothing leaves this machine except what you send to a buyer.
        </p>
      </div>
    </div>
  );
}

function GateError({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p className="flex items-start gap-2 rounded-[6px] bg-bad-soft px-2.5 py-2 text-[11.5px] text-bad">
      <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
      {error}
    </p>
  );
}

/** First run: the passphrase that protects the vault, and the person who owns it. */
function RegisterScreen() {
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const [owner, setOwner] = useState(EMPTY_OWNER);
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () =>
      api.setup(passphrase, {
        username: owner.username,
        email: owner.email,
        phone: owner.phone,
        password: owner.password,
        full_name: owner.full_name,
      }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries();
    },
    onError: (err) => setError((err as ApiError).problem?.detail ?? "That did not work."),
  });

  const ready = passphrase.trim().length >= 8 && ownerReady(owner);

  return (
    <GateFrame
      subtitle="First run"
      icon={<Icon.Vault size={16} {...ICON} />}
      title="Set up this installation"
      wide
    >
      <p className="mt-3 text-[12.5px] leading-relaxed text-muted">
        Two things, once. A <strong className="text-ink">passphrase</strong> encrypts every stored
        secret on this machine — there is no recovery, so write it down. And{" "}
        <strong className="text-ink">your own account</strong>: you become the owner, and every
        sign-in from here names a person.
      </p>
      <form
        className="mt-4 space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <Field label="Vault passphrase" hint="At least 8 characters. Asked for whenever the vault is locked.">
          <SecretInput
            autoFocus
            autoComplete="new-password"
            className="h-[38px] text-[14px]"
            value={passphrase}
            onChange={setPassphrase}
          />
        </Field>
        <div className="border-t border-line pt-4">
          <p className="mb-3 text-[12.5px] font-semibold text-ink">The owner</p>
          <OwnerFields value={owner} onChange={setOwner} />
        </div>
        <GateError error={error} />
        <Button variant="primary" size="lg" className="w-full" type="submit" loading={submit.isPending} disabled={!ready}>
          Create vault and owner account
        </Button>
      </form>
    </GateFrame>
  );
}

/** A person signs in: username or email, the password, and the passphrase while the vault is shut. */
function SignInScreen({ unlocked }: { unlocked: boolean }) {
  const queryClient = useQueryClient();
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [needPassphrase, setNeedPassphrase] = useState(!unlocked);
  useEffect(() => {
    if (!unlocked) setNeedPassphrase(true);
  }, [unlocked]);

  const submit = useMutation({
    mutationFn: () => api.login(identifier.trim(), password, needPassphrase ? passphrase : undefined),
    onSuccess: (result: Session) => {
      setError(null);
      if (result.twofa_required) queryClient.setQueryData(["session"], result);
      else queryClient.invalidateQueries();
    },
    onError: (err) => {
      const problem = (err as ApiError).problem;
      if (problem?.code === "auth.vault_locked") setNeedPassphrase(true);
      setPassword("");
      setError(problem?.detail ?? "That did not work.");
    },
  });

  const ready = identifier.trim().length > 0 && password.length > 0 && (!needPassphrase || passphrase.trim().length >= 8);

  return (
    <GateFrame subtitle="Sign in" icon={<Icon.SignIn size={16} {...ICON} />} title="Sign in as yourself">
      <p className="mt-3 text-[12.5px] leading-relaxed text-muted">
        {needPassphrase
          ? "The vault is locked, so the passphrase is needed as well as your password: one opens the machine's secrets, the other says who you are."
          : "Your username or email, and your password. Every attempt is written down."}
      </p>
      <form
        className="mt-4 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit.mutate();
        }}
      >
        <Field label="Username or email">
          <input
            autoFocus
            autoComplete="username"
            className={cx(inputClass, "h-[38px] text-[14px]")}
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
          />
        </Field>
        <Field label="Password">
          <SecretInput
            autoComplete="current-password"
            className="h-[38px] text-[14px]"
            value={password}
            onChange={setPassword}
          />
        </Field>
        {needPassphrase && (
          <Field label="Vault passphrase" hint="The one chosen when this installation was set up.">
            <SecretInput
              autoComplete="off"
              className="h-[38px] text-[14px]"
              value={passphrase}
              onChange={setPassphrase}
            />
          </Field>
        )}
        <GateError error={error} />
        <Button variant="primary" size="lg" className="w-full" type="submit" loading={submit.isPending} disabled={!ready}>
          Sign in
        </Button>
      </form>
      <p className="mt-3 text-[11px] leading-relaxed text-faint">
        Forgotten your password? An owner can reset it from the Users page, or from the machine
        itself with <code className="font-mono">tgsell users reset-password</code>.
      </p>
    </GateFrame>
  );
}

/** The code step — a person's own second factor, or the unclaimed installation's. */
function CodeScreen({ pendingId }: { pendingId: string | null }) {
  const queryClient = useQueryClient();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  const verify = useMutation({
    mutationFn: () => api.verify2fa(code.trim(), pendingId),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries();
    },
    onError: (err) => {
      setCode("");
      setError((err as ApiError).problem?.detail ?? "That code did not work.");
    },
  });

  return (
    <GateFrame subtitle="Two-factor authentication" icon={<Icon.Secure size={16} {...ICON} />} title="Enter your code">
      <p className="mt-3 text-[12.5px] leading-relaxed text-muted">
        Open your authenticator app and enter the 6-digit code. Lost your phone? Enter one of your
        recovery codes instead.
      </p>
      <form
        className="mt-4 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (code.trim()) verify.mutate();
        }}
      >
        <Field label="Authentication code">
          <input
            autoFocus
            inputMode="text"
            autoComplete="one-time-code"
            placeholder="123456"
            className={cx(inputClass, "h-[38px] text-center font-mono text-[16px] tracking-[0.3em]")}
            value={code}
            onChange={(event) => {
              setError(null);
              setCode(event.target.value);
            }}
          />
        </Field>
        <GateError error={error} />
        <Button variant="primary" size="lg" className="w-full" type="submit" loading={verify.isPending} disabled={code.trim().length < 6}>
          Verify
        </Button>
        <button
          type="button"
          className="press w-full text-center text-[11.5px] text-muted hover:text-ink"
          onClick={() => api.logout().finally(() => queryClient.invalidateQueries())}
        >
          Start over
        </button>
      </form>
    </GateFrame>
  );
}

/** An installation with a vault and no people: the passphrase alone, exactly as before. */
function UnlockScreen() {
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: () => api.unlock(passphrase),
    onSuccess: (result) => {
      setError(null);
      // Passphrase accepted. If a second factor is now required, stay on this screen — the
      // session refetch flips it to the code step; otherwise we are in.
      if (!result.twofa_required) queryClient.invalidateQueries();
      else queryClient.setQueryData(["session"], result);
    },
    onError: (err) => setError((err as ApiError).problem?.detail ?? "That did not work."),
  });

  return (
    <GateFrame subtitle="Inventory · prices · recorded sales" icon={<Icon.Lock size={16} {...ICON} />} title="Unlock the vault">
      <p className="mt-3 text-[12.5px] leading-relaxed text-muted">
        The passphrase decrypts the stored secrets. Without it the app can read nothing sensitive.
        Nobody has an account here yet, so it is also the whole sign-in — for now.
      </p>
      <form
        className="mt-4 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          submit.mutate();
        }}
      >
        <Field label="Passphrase">
          <SecretInput
            autoFocus
            autoComplete="current-password"
            className="h-[38px] text-[14px]"
            value={passphrase}
            onChange={setPassphrase}
          />
        </Field>
        <GateError error={error} />
        <Button variant="primary" size="lg" className="w-full" type="submit" loading={submit.isPending} disabled={passphrase.trim().length < 8}>
          Unlock
        </Button>
      </form>
    </GateFrame>
  );
}

// `permissionsOf` is what the rail and the routes read; exported for the palette's tests.
export { permissionsOf };
