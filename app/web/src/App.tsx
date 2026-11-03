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
 * Since 2026-09-05 a session names a person, and the rail carries who. What each person may
 * *see* is decided here from the permissions the session reports; what they may *do* is
 * decided on the server for every request, whatever this file draws.
 *
 * The gate in front of all of it — set up, sign in, the vault, the code — is
 * `features/account/Gate.tsx`, and the shell is its children: nothing below is built until
 * the session says this browser may act.
 */

import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./api/client";
import { useLiveEvents } from "./api/live";
import type { User } from "./api/client";
import { ErrorBoundary } from "./components/boundary";
import { CommandPalette, useCommandHotkey, type Command } from "./components/command";
import * as Icon from "./components/icons";
import { ICON } from "./components/icons";
import { NotificationBell } from "./components/notifications";
import { ThemeProvider, useTheme } from "./components/theme";
import { ToastProvider, useToast } from "./components/toast";
import { TourProvider, useTour } from "./components/tour";
import { BrandMark } from "./components/brand";
import {
  Banner,
  Button,
  markScreenOpened,
  ConfirmDialog,
  Dropdown,
  HeaderToolsContext,
  IconButton,
  Kbd,
  MenuDivider,
  MenuItem,
  MenuLabel,
  cx,
  problemOf,
  useHotkey,
} from "./components/ui";
import { Avatar } from "./features/account/Avatar";
import { ClaimDialog } from "./features/account/Claim";
import { Gate } from "./features/account/Gate";
import { ScreenPinDialog, useReturnAfterUnlock } from "./features/account/ScreenLock";
import { ROLE_LABEL, permissionsOf, useCan } from "./features/account/session";
import { HelpMenu, Shortcuts, WelcomeDialog } from "./features/onboarding/HelpMenu";
import { MAIN_TOUR } from "./features/onboarding/tourSteps";
import { Tooltip } from "./components/tooltip";
import { AppFooter } from "./components/AppFooter";

/* Each page is its own chunk, fetched on first visit (F2 of the 2026-11-03 workflow
   roadmap). The shell — rail, banner, palette, footer — loads alone; a page's 300 kB of
   tables and charts is paid for when that page is opened, not before. Named exports are
   kept on the pages themselves; `lazy` wants a default, so each is wrapped here once. */
function page<T extends Record<string, unknown>>(load: () => Promise<T>, name: keyof T) {
  return lazy(async () => ({ default: (await load())[name] as ComponentType }));
}
const AccountPage = page(() => import("./features/account/AccountPage"), "AccountPage");
const ActivityPage = page(() => import("./features/activity/ActivityPage"), "ActivityPage");
const BuyersPage = page(() => import("./features/buyers/BuyersPage"), "BuyersPage");
const DashboardPage = page(() => import("./features/dashboard/DashboardPage"), "DashboardPage");
const ImportsPage = page(() => import("./features/imports/ImportsPage"), "ImportsPage");
const InventoryPage = page(() => import("./features/inventory/InventoryPage"), "InventoryPage");
const RunsPage = page(() => import("./features/inventory/RunsPage"), "RunsPage");
const UsersPage = page(() => import("./features/people/UsersPage"), "UsersPage");
const PricesPage = page(() => import("./features/prices/PricesPage"), "PricesPage");
const AccountDetailPage = page(() => import("./features/profile/AccountDetailPage"), "AccountDetailPage");
const ProfilePage = page(() => import("./features/profile/ProfilePage"), "ProfilePage");
const SalesPage = page(() => import("./features/sales/SalesPage"), "SalesPage");
const SettingsPage = page(() => import("./features/settings/SettingsPage"), "SettingsPage");
const TgLabPage = page(() => import("./features/tglab/TgLabPage"), "TgLabPage");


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
      { to: "/runs", label: "Live run", icon: Icon.LiveRun, key: "r" },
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
      // **Connects** since 2026-10-07 (todo.md §5), at the operator's request: two tabs, the
      // Telegram accounts and the proxies imported accounts dial through. The address stays
      // `/profile`, so every link, notice and bookmark to it still lands.
      { to: "/profile", label: "Connects", icon: Icon.Phone, key: "u" },
      { to: "/tglab", label: "TG Lab", icon: Icon.Lab, key: "l" },
      // Who can sign in, and how they are grouped. They had a group of their own for a day;
      // the operator put them here, between the accounts the app sells from and the
      // settings. Drawn only for someone who may read them — a member sees no such rows
      // rather than a page that refuses.
      { to: "/users", label: "Users", icon: Icon.People, key: "o", permission: "users.read" },
      // *My account* is deliberately not here: the person's own icon at the foot of the rail
      // opens it, and a page reachable from two places on the same strip is one place too many.
      { to: "/settings", label: "Settings", icon: Icon.Settings, key: "," },
      { to: "/activity", label: "Audits & Logs", icon: Icon.ActivityLog, key: "a" },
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
            <Gate>
              <Shell />
            </Gate>
          </TourProvider>
        </ErrorBoundary>
      </ToastProvider>
    </ThemeProvider>
  );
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
  // Coming back from a locked screen, land on the page it was drawn over (D80).
  useReturnAfterUnlock();
  const navigate = useNavigate();
  const location = useLocation();
  // Wound during render, before any chart of the new screen asks whether it is opening (§254).
  const screen = useRef(location.pathname);
  if (screen.current !== location.pathname) {
    screen.current = location.pathname;
    markScreenOpened();
  }
  const queryClient = useQueryClient();
  const tour = useTour();
  const { theme, setTheme } = useTheme();
  const { can, user } = useCan();
  const session = useQuery({ queryKey: ["session"], queryFn: api.session }).data;
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem(COLLAPSE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const cramped = useCramped();
  const railCollapsed = collapsed || cramped;
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname]);

  const [palette, setPalette] = useState(false);
  const [shortcuts, setShortcuts] = useState(false);
  const [confirmLock, setConfirmLock] = useState(false);
  // `after` is what the PIN dialog does once the server agrees. Opened by the rail's lock
  // button when there is no PIN yet, it locks the moment there is one — so the click that
  // meant "lock" still ends in a locked screen rather than in a settings page.
  const [pinDialog, setPinDialog] = useState<null | { after: "lock" | "nothing" }>(null);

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
  /**
   * The screen lock (**D80**). Instant, and deliberately without a confirmation: a lock you
   * have to agree to is one you stop using, and this one costs nothing to undo. The vault
   * lock keeps its dialog, because that one signs other people out.
   */
  const lockScreen = useMutation({
    mutationFn: api.lockScreen,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["session"] }),
  });
  const lockNow = useCallback(() => {
    // A PIN belongs to a person. The passphrase-only session of an unclaimed installation
    // has no account to hang one on, so the padlock is dead there rather than offering a
    // dialog the server would refuse.
    if (!user) return;
    if (!session?.screen_pin_set) setPinDialog({ after: "lock" });
    else lockScreen.mutate();
  }, [user, session?.screen_pin_set, lockScreen]);

  const signOut = useMutation({
    mutationFn: api.logout,
    onSuccess: (result) => {
      // The logout answer *is* the new session state. Seeding it draws the sign-in form in
      // the same frame; `clear()` then `invalidateQueries()` made the browser ask for the
      // session it had just been told about, and the wait was visible.
      navigate("/", { replace: true });
      queryClient.clear();
      queryClient.setQueryData(["session"], result);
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

  // Prompt user with confirmation modal when attempting to close tab/window via browser cross icon (X)
  useEffect(() => {
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
      return "";
    };

    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, []);

  // Strip native OS window frame if running in Chromium desktop app mode
  useEffect(() => {
    api.systemWindowStripFrame().catch(() => {});
  }, []);

  // Ctrl+B, the shortcut every editor uses for exactly this.
  useHotkey("ctrl+b", (event) => {
    event.preventDefault();
    toggle();
  });
  useHotkey("?", () => setShortcuts(true));
  // Ctrl+Shift+L. Win+L belongs to Windows and cannot be intercepted, and Ctrl+L is the
  // address bar in every browser — this is the nearest thing a web page is allowed to have.
  useHotkey(
    "ctrl+shift+l",
    (event) => {
      event.preventDefault();
      lockNow();
    },
    { always: true },
  );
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
        keywords: "seller login profile settings connects",
        run: () => navigate("/profile?connect=1"),
      },
      {
        id: "proxy-account",
        label: "Connect the proxy account",
        icon: <Icon.Globe size={14} {...ICON} />,
        group: "Actions",
        keywords: "kookeey security name pass identity proxy provider exit connects",
        run: () => navigate("/profile?tab=proxy&provider=1"),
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
      ...(user
        ? [
            {
              id: "screen-lock",
              label: "Lock the screen",
              icon: <Icon.Lock size={14} {...ICON} />,
              group: "Actions" as const,
              keywords: "pin away afk curtain",
              run: () => lockNow(),
            },
          ]
        : []),
      ...(can("vault.lock")
        ? [
            {
              id: "lock",
              label: "Lock the vault (signs everyone out)",
              icon: <Icon.Vault size={14} {...ICON} />,
              group: "Actions" as const,
              run: () => setConfirmLock(true),
            },
          ]
        : []),
    ],
    [navigate, tour, theme, setTheme, nav, user, can, signOut, lockNow],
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
      mobileNav: {
        open: mobileNavOpen,
        toggle: () => setMobileNavOpen((prev) => !prev),
        close: () => setMobileNavOpen(false),
      },
      lead: onDashboard ? (
        <Tooltip tip="Search or jump anywhere (Ctrl+K)">
          <button
            type="button"
            onClick={() => setPalette(true)}
            data-tour="search"
            className="press inline-flex h-[30px] items-center gap-2 rounded-[6px] border border-line-strong bg-surface pl-2.5 pr-1.5 text-sm text-muted hover:bg-sunken hover:text-ink"
          >
            <Icon.Search size={13} {...ICON} />
            <span className="w-[140px] sm:w-[200px] text-left truncate">Search or jump…</span>
            <Kbd>Ctrl K</Kbd>
          </button>
        </Tooltip>
      ) : null,
      // The right is the state of the machine, worst-first: the guard, then help, then the
      // bell.
      trail: (
        <>
          <SafeModeIndicator />
          <HelpMenu />
          <NotificationBell />
          <DesktopWindowControls />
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
          mobileOpen={mobileNavOpen}
          onCloseMobile={() => setMobileNavOpen(false)}
          onLockScreen={lockNow}
          lockingScreen={lockScreen.isPending}
          canLockVault={can("vault.lock")}
          onLockVault={() => setConfirmLock(true)}
          user={user}
          onSignOut={() => signOut.mutate()}
          signingOut={signOut.isPending}
        />
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          <SystemBanner />
          <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
            {/* One boundary per page, keyed by the path: a page that throws takes itself
                down and leaves the rail, the banner and the footer standing, and moving
                to another page draws a fresh one. The root boundary in App stays for
                anything outside a page. */}
            <ErrorBoundary key={location.pathname} where="This page">
            <Suspense
              fallback={
                <div className="flex flex-1 items-center justify-center p-6 text-sm text-muted">
                  Opening…
                </div>
              }
            >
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
              <Route path="/tglab" element={<TgLabPage />} />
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
            </Suspense>
            </ErrorBoundary>
          </main>
          <AppFooter />
        </div>
      </div>

      <CommandPalette open={palette} onClose={() => setPalette(false)} commands={commands} />
      {shortcuts && <Shortcuts onClose={() => setShortcuts(false)} />}
      <WelcomeDialog />

      {pinDialog && (
        <ScreenPinDialog
          mode="set"
          onClose={() => setPinDialog(null)}
          onDone={() => {
            if (pinDialog.after === "lock") lockScreen.mutate();
          }}
        />
      )}

      {confirmLock && (
        <ConfirmDialog
          title="Lock the vault?"
          icon={<Icon.Lock size={16} {...ICON} />}
          body={
            <>
              The data key is dropped from memory and <strong>everyone</strong> is signed out —
              every screen goes blank until someone enters the vault key again.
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
 * vault key alone still opens everything — a state worth ending. Anything narrower belongs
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
          You are in with the vault key alone. Create the owner account so that sign-ins name a
          person — the vault key keeps unlocking the vault.
        </Banner>
        {claiming && <ClaimDialog onClose={() => setClaiming(false)} />}
      </>
    );
  }

  if (!data) return null;

  if (!data.worker_running) {
    return (
      <Banner tone="bad" icon={<Icon.Alert size={13} {...ICON} />}>
        {data.worker_stall_reason
          ? `The worker is not taking work: ${data.worker_stall_reason} Nothing queued will run until it does.`
          : "The worker is not running. Nothing scheduled will happen — no price refresh, no verification sweep, no backup."}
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
    <Tooltip tip={label} describes={false}>
      <button
        type="button"
        onClick={() => navigate("/settings?tab=site")}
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
    </Tooltip>
  );
}

/**
 * Project Exit & Stop Control.
 *
 * Dedicated clean stop trigger in the top-right header:
 * - Close (✕): Prompts with a confirmation modal before cleanly stopping the
 *   entire project (server process, background tasks, and application window).
 */
function DesktopWindowControls() {
  const [confirmExit, setConfirmExit] = useState(false);
  // "stopped" only once the server has said it is stopping: the overlay used to claim the
  // whole project had stopped the moment it was clicked, and stayed up — with no way off it —
  // when the request failed and the server ran on.
  const [stopState, setStopState] = useState<"idle" | "stopping" | "stopped">("idle");
  const toast = useToast();

  // Stop Project Handler (Clean server shutdown + window termination)
  const handleConfirmClose = useCallback(() => {
    setConfirmExit(false);
    setStopState("stopping");
    api
      .systemStop()
      .then(() => {
        setStopState("stopped");
        setTimeout(() => window.close(), 1200);
      })
      .catch((error) => {
        setStopState("idle");
        toast.error("Could not stop TG Sell Automations", problemOf(error)?.detail);
      });
  }, [toast]);

  return (
    <>
      <div className="flex items-center ml-1 pl-1.5 border-l border-line/60">
        {/* Project Close / Stop Button */}
        <Tooltip tip="Stop TG Sell Automations (✕)">
          <button
            type="button"
            onClick={() => setConfirmExit(true)}
            className="press inline-flex h-7 w-7 items-center justify-center rounded text-muted hover:bg-bad-soft hover:text-bad transition-colors"
            aria-label="Stop TG Sell Automations"
          >
            <Icon.Close size={14} {...ICON} />
          </button>
        </Tooltip>
      </div>

      {confirmExit && (
        <ConfirmDialog
          title="Stop TG Sell Automations?"
          tone="danger"
          icon={<Icon.Power size={16} {...ICON} />}
          body={
            <>
              Are you sure you want to stop TG Sell Automations?
              <span className="mt-2 block text-muted">
                This will cleanly stop all background workers, Telegram session monitors, and the server process. You can restart the project anytime by running <code className="font-mono text-ink">start.bat</code>.
              </span>
            </>
          }
          confirmLabel="Stop project"
          cancelLabel="Keep running"
          onConfirm={handleConfirmClose}
          onCancel={() => setConfirmExit(false)}
        />
      )}

      {stopState !== "idle" && (
        <div className="fixed inset-0 z-[9999] flex flex-col items-center justify-center bg-black/90 backdrop-blur-md text-ink animate-in fade-in duration-200">
          <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-bad-soft text-bad mb-3 shadow-lg shadow-bad/10 animate-pulse">
            <Icon.Power size={26} {...ICON} />
          </div>
          <h2 className="text-xl font-semibold tracking-tight text-ink">
            {stopState === "stopped" ? "TG Sell Automations Stopped" : "Stopping TG Sell Automations…"}
          </h2>
          <p className="mt-1.5 text-sm text-muted">
            {stopState === "stopped"
              ? "Server process, background tasks, and Telegram sessions are shutting down."
              : "Asking the server to stop."}
          </p>
          <p className="mt-4 text-xs font-mono text-muted/70 bg-sunken px-3 py-1.5 rounded-md border border-line">
            Run <span className="text-brand">start.bat</span> anytime to start the project again.
          </p>
        </div>
      )}
    </>
  );
}

/* ===================================================================== sidebar */

function Sidebar({
  groups,
  collapsed,
  onToggle,
  canToggle = true,
  mobileOpen = false,
  onCloseMobile,
  onLockScreen,
  lockingScreen,
  canLockVault,
  onLockVault,
  user,
  onSignOut,
  signingOut,
}: {
  groups: typeof NAV;
  collapsed: boolean;
  onToggle: () => void;
  /** False while the window is too narrow to expand into — the control would do nothing. */
  canToggle?: boolean;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
  /** Covers this screen at once, or offers to set the PIN first (**D80**). No confirmation:
   *  a lock you have to agree to is a lock nobody uses. */
  onLockScreen: () => void;
  lockingScreen: boolean;
  /** Only an owner or admin may drop the data key for everyone. */
  canLockVault: boolean;
  /** Raises the shell's own confirm dialog, so the menu and the palette share one. */
  onLockVault: () => void;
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
    <>
      {/* Mobile backdrop scrim */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/60 backdrop-blur-xs transition-opacity md:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <nav
        data-tour="nav"
        // The rail's edge is drawn by `.rail-edge` rather than a border, so the open page's
        // tab can lie over it and read as attached to the page (styles.css).
        className={cx(
          "rail-edge flex shrink-0 flex-col bg-rail text-rail-ink transition-all duration-200 z-50 select-none",
          /* On mobile: off-canvas drawer that slides out */
          "max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:w-[240px] max-md:shadow-2xl",
          mobileOpen ? "max-md:translate-x-0" : "max-md:-translate-x-full",
          /* On md+: desktop sidebar */
          "md:static md:translate-x-0",
          collapsed ? "md:w-[60px]" : "md:w-[216px]",
        )}
      >
        {/* The brand block is the same height as a page's topbar, so the two form one seamless band. */}
        <div
          className={cx(
            "flex h-[50px] sm:h-[52px] shrink-0 items-center border-b border-rail-line select-none",
            collapsed
              ? "justify-between md:justify-center px-3.5 md:px-2"
              : "justify-between pl-3.5 pr-2",
          )}
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <BrandMark />
            {(!collapsed || mobileOpen) && (
              <div className="min-w-0">
                <p className="truncate text-base font-semibold leading-tight text-rail-ink">TG Sell</p>
                <p className="truncate font-mono text-2xs uppercase leading-tight tracking-[0.1em] text-rail-muted">
                  Automations
                </p>
              </div>
            )}
          </div>
          {onCloseMobile && (
            <button
              type="button"
              onClick={onCloseMobile}
              className="press inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-[6px] text-rail-muted hover:bg-rail-raised hover:text-rail-ink md:hidden"
              aria-label="Close navigation menu"
            >
              <Icon.X size={16} {...ICON} />
            </button>
          )}
        </div>

        <div className={cx("rail-scroll flex-1 py-3", collapsed ? "px-2.5 md:px-2" : "px-2.5")}>
          {groups.map((group, index) => {
            const showLabel = Boolean(group.label && group.label.toLowerCase() !== "trade");
            return (
              <div key={group.label || index} className={index > 0 ? "mt-4" : undefined}>
                {showLabel ? (
                  collapsed ? (
                    <>
                      <p className="mb-1 px-2.5 text-2xs font-semibold uppercase tracking-[0.08em] text-rail-muted md:hidden">
                        {group.label}
                      </p>
                      {index > 0 && <div className="mx-2 mb-2 hidden md:block border-t border-rail-line" />}
                    </>
                  ) : (
                    <p className="mb-1 px-2.5 text-2xs font-semibold uppercase tracking-[0.08em] text-rail-muted">
                      {group.label}
                    </p>
                  )
                ) : (
                  collapsed && index > 0 ? <div className="mx-2 mb-2 hidden md:block border-t border-rail-line" /> : null
                )}
                <ul className="space-y-[2px]">
                {group.items.map((item) => (
                  <NavRow
                    key={item.to}
                    item={item}
                    collapsed={collapsed}
                    badge={item.badge ? badges[item.badge] : 0}
                    badgeTitle={item.badge ? badgeTitles[item.badge] : undefined}
                    onNavigate={onCloseMobile}
                  />
                ))}
              </ul>
            </div>
          );
        })}
      </div>

        <RailFoot
          collapsed={collapsed}
          onToggle={canToggle ? onToggle : undefined}
          onLockScreen={onLockScreen}
          lockingScreen={lockingScreen}
          canLockVault={canLockVault}
          onLockVault={onLockVault}
          user={user}
          onSignOut={onSignOut}
          signingOut={signingOut}
        />
      </nav>
    </>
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
  canLockVault,
  onLockVault,
}: {
  user: User | null;
  onSignOut: () => void;
  signingOut: boolean;
  /** Only an owner or admin may drop the data key for everyone. */
  canLockVault: boolean;
  onLockVault: () => void;
}) {
  const navigate = useNavigate();
  const name = user ? user.full_name || user.username : "Operator";
  const role = user ? ROLE_LABEL[user.role] : "vault-key session";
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
          {canLockVault && (
            <MenuItem
              icon={<Icon.Vault size={14} {...ICON} />}
              onClick={() => {
                close();
                onLockVault();
              }}
            >
              Lock the vault
            </MenuItem>
          )}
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
  onNavigate,
}: {
  item: NavItem;
  collapsed: boolean;
  badge: number;
  /** What the number is a count of. Without it an amber 1 is just an amber 1. */
  badgeTitle?: string;
  onNavigate?: () => void;
}) {
  // The list has 10px of padding on its right (8px collapsed); the tab extends through it
  // to the rail's edge. That is inside the scroll region's padding box, so it is not clipped.
  const reach = collapsed ? 8 : 10;
  return (
    <li>
      {/* Collapsed, the link is an icon: the label is its name, said by `aria-label`, and the
          tooltip is the same word on screen. */}
      <Tooltip tip={collapsed ? item.label : undefined} describes={false}>
        <NavLink
          to={item.to}
          onClick={onNavigate}
          aria-label={collapsed ? item.label : undefined}
          data-tour={`nav-${item.to.slice(1)}`}
          style={({ isActive }) =>
            isActive ? { marginRight: -reach, paddingRight: collapsed ? reach : 10 } : undefined
          }
          className={({ isActive }) =>
            cx(
              "press relative flex h-[34px] items-center gap-2.5 text-base font-medium select-none",
              collapsed ? "justify-start px-2.5 md:justify-center md:px-0" : "px-2.5",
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
              <span className={cx("truncate", collapsed ? "inline md:hidden" : "inline")}>
                {item.label}
              </span>
              {!collapsed && badge > 0 && (
                <Tooltip tip={badgeTitle || undefined}>
                  <span
                    className={cx(
                      "ml-auto inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1.5 font-mono text-xs font-semibold tabular-nums",
                      isActive
                        ? "bg-sunken text-muted ring-1 ring-line"
                        : "bg-rail-raised text-rail-ink ring-1 ring-rail-line",
                    )}
                  >
                    {badge > 99 ? "99+" : badge}
                  </span>
                </Tooltip>
              )}
              {collapsed && badge > 0 && (
                <>
                  <Tooltip tip={badgeTitle || undefined}>
                    <span
                      className={cx(
                        "ml-auto inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1.5 font-mono text-xs font-semibold tabular-nums md:hidden",
                        isActive
                          ? "bg-sunken text-muted ring-1 ring-line"
                          : "bg-rail-raised text-rail-ink ring-1 ring-rail-line",
                      )}
                    >
                      {badge > 99 ? "99+" : badge}
                    </span>
                  </Tooltip>
                  <Tooltip tip={badgeTitle || undefined}>
                    <span
                      className={cx(
                        "absolute right-[7px] top-[6px] hidden md:block h-[7px] w-[7px] rounded-full bg-accent ring-2",
                        isActive ? "ring-[var(--c-surface)]" : "ring-[var(--c-rail)]",
                      )}
                      aria-hidden="true"
                    />
                  </Tooltip>
                </>
              )}
            </>
          )}
        </NavLink>
      </Tooltip>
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
 * Since §217 the padlock is the **screen lock** (**D80**) — one click or `Ctrl+Shift+L` and
 * the curtain is drawn over this session, instantly and without a dialog, because a lock you
 * have to agree to is a lock nobody uses. The *vault* lock is the heavy one — it drops the
 * data key and signs everyone out — and it moved into the account menu beside *Sign out*,
 * where an action with that reach belongs and where its confirmation still stands.
 */
function RailFoot({
  collapsed,
  onToggle,
  onLockScreen,
  lockingScreen,
  canLockVault,
  onLockVault,
  user,
  onSignOut,
  signingOut,
}: {
  collapsed: boolean;
  /** Absent while the window is too narrow to expand into: no control rather than a dead one. */
  onToggle?: () => void;
  onLockScreen: () => void;
  lockingScreen: boolean;
  canLockVault: boolean;
  onLockVault: () => void;
  user: User | null;
  onSignOut: () => void;
  signingOut: boolean;
}) {
  const lockButton = (
    <IconButton
      label={
        user
          ? "Lock the screen (Ctrl+Shift+L)"
          : "Locking the screen needs a person's account, not the vault key alone"
      }
      disabled={!user || lockingScreen}
      onClick={onLockScreen}
    >
      <Icon.Lock size={15} {...ICON} />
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
      <UserButton
        user={user}
        onSignOut={onSignOut}
        signingOut={signingOut}
        canLockVault={canLockVault}
        onLockVault={onLockVault}
      />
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



// `permissionsOf` is what the rail and the routes read; exported for the palette's tests.
export { permissionsOf };
