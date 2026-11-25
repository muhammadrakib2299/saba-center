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
 * hairline and the tools that follow you everywhere — search, help, the theme, the bell — on
 * the right of it. The rail's head holds the brand and the button that folds the rail; its
 * foot is the person signed in, with their menu (the owner, 2026-11-19: "in sidebar bottom
 * keep my profile like you just built in admin portal").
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
import { BrandWord } from "./components/brand";
import { LoadingScreen, MarkLoader } from "./components/motion";
import {
  markScreenOpened,
  ConfirmDialog,
  Dropdown,
  HeaderToolsContext,
  IconButton,
  MenuDivider,
  MenuItem,
  MenuLabel,
  cx,
  problemOf,
  useHotkey,
} from "./components/ui";
import { Avatar } from "./features/account/Avatar";
import { Gate } from "./features/account/Gate";
import { ScreenPinDialog, useReturnAfterUnlock } from "./features/account/ScreenLock";
import { offeredHere, shownHere } from "./features/account/onAServer";
import { ROLE_LABEL, permissionsOf, useCan, useInstalledApp, useOnAServer } from "./features/account/session";
import { HelpMenu, Shortcuts } from "./features/onboarding/HelpMenu";
import { useOnboarding } from "./features/onboarding/GettingStarted";
import { SetupJourney } from "./features/onboarding/SetupPage";
import { lockedWhileSettingUp, routeWhileSettingUp, setupState } from "./features/onboarding/setupGate";
import { MAIN_TOUR } from "./features/onboarding/tourSteps";
import { Tooltip } from "./components/tooltip";
import { StatusStrip } from "./components/StatusStrip";
import { splitNav } from "./components/navSplit";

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
const HubPage = page(() => import("./features/hub/HubPage"), "HubPage");
const AssistantPage = page(() => import("./features/ai/AssistantPage"), "AssistantPage");
const ImportsPage = page(() => import("./features/imports/ImportsPage"), "ImportsPage");
const InventoryPage = page(() => import("./features/inventory/InventoryPage"), "InventoryPage");
const RunsPage = page(() => import("./features/inventory/RunsPage"), "RunsPage");
const UsersPage = page(() => import("./features/people/UsersPage"), "UsersPage");
const PricesPage = page(() => import("./features/prices/PricesPage"), "PricesPage");
const AccountDetailPage = page(() => import("./features/profile/AccountDetailPage"), "AccountDetailPage");
const ProfilePage = page(() => import("./features/profile/ProfilePage"), "ProfilePage");
const ApiKeysPage = page(() => import("./features/settings/ApiKeysPage"), "ApiKeysPage");
const SalesPage = page(() => import("./features/sales/SalesPage"), "SalesPage");
const SettingsPage = page(() => import("./features/settings/SettingsPage"), "SettingsPage");
const SetupPage = page(() => import("./features/onboarding/SetupPage"), "SetupPage");
const TgLabPage = page(() => import("./features/tglab/TgLabPage"), "TgLabPage");


type NavItem = {
  to: string;
  label: string;
  icon: typeof Icon.Dashboard;
  badge?: "sellable" | "quarantine";
  key: string;
  /** Drawn only for a person holding this permission. The server decides regardless. */
  permission?: string;
  /** Pinned to the foot of the rail rather than drawn in its group (2026-11-04, the operator). */
  bottom?: boolean;
  /** Shut until the guided setup is done (A4): drawn with a padlock, and goes nowhere. */
  locked?: boolean;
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
      // The site's alone (D221): answers from the owner's AI keys, for `ai.use`.
      { to: "/assistant", label: "Assistant", icon: Icon.Assistant, key: "j", permission: "ai.use" },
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
    // center.sabamobela.com's alone (D219, D220): the fleet of desktops and the one log, for
    // the people who may read them. The desktop app leaves the group out (`onAServer.ts`).
    label: "Hub",
    items: [{ to: "/hub", label: "Hub", icon: Icon.Hub, key: "h", permission: "hub.read" }],
  },
  {
    label: "System",
    // Order asked for by the operator, and it happens to be the order of the work: bring
    // stock in, connect the accounts that sell it, configure, then read what happened.
    items: [
      { to: "/imports", label: "Imports", icon: Icon.Imports, badge: "quarantine", key: "t" },
      // "Profile" described a person; this page is a list of connected Telegram accounts and
      // always was. `Icon.Phone` over `Icon.Profile` for the same reason — the avatar glyph
      // said "your account here", when the page is about several accounts elsewhere.
      // **Connects** since 2026-10-07 (todo.md §5), at the operator's request: two tabs, the
      // Telegram accounts and the proxies imported accounts dial through. The address stays
      // `/profile`, so every link, notice and bookmark to it still lands.
      { to: "/profile", label: "Connects", icon: Icon.Phone, key: "u" },
      // A page of its own since 2026-11-19, out of App settings, at the owner's word: a key is
      // how another program comes in -- the desktop app that keeps in step with
      // center.sabamobela.com among them -- and that is reached for daily, not set up once.
      // The site's only since 2026-11-23 ("keep API Key in center.sabamobela.com"): the
      // desktop app leaves it out (`onAServer.ts`).
      { to: "/api-keys", label: "API keys", icon: Icon.Vault, key: "k" },
      // *Users* stood here until 2026-11-12, when the operator took it out ("we don't need
      // this currently"): who may sign in is decided on the Saba Center gateway now (task
      // A6). The page is still at `/users`, kept for when it is wanted again; it is just not
      // offered — not on the rail, in Ctrl+K, or as a key.
      // *My account* is deliberately not here: the person's own icon at the foot of the rail
      // opens it, and a page reachable from two places on the same strip is one place too many.
      // Account Lab sits at the foot of the rail, just above App settings: the operator's
      // order, 2026-11-18 ("keep this sidebar item in the bottom before App setting"). The
      // site's alone since 2026-11-25 (the owner: "remove that in desktop exe, keep the TG Lab
      // page in center.sabamobela.com only"): the desktop app leaves it out (`onAServer.ts`).
      // Its login codes ask `sell.run` (routes/accounts.py), so a person without it is not
      // offered a page whose main step they cannot take.
      { to: "/tglab", label: "Account Lab", icon: Icon.Lab, key: "l", bottom: true, permission: "sell.run" },
      { to: "/settings", label: "App settings", icon: Icon.Settings, key: ",", bottom: true },
      { to: "/activity", label: "Audits & Logs", icon: Icon.ActivityLog, key: "a", bottom: true },
    ],
  },
];

const COLLAPSE_KEY = "tgsell.sidebar";

/** The host of an address, as a person reads it: `center.sabamobela.com`. */
function siteOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return "center.sabamobela.com";
  }
}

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
  const query = "(max-width: 1279px)";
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
  const onAServer = useOnAServer();
  const installedApp = useInstalledApp();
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
  // The screen lock is the desktop app's (`onAServer.ts`): on a website the shortcut, the
  // palette and the menu do not offer it, and the server refuses it.
  const screenLockHere = offeredHere("screenLock", onAServer);
  const lockNow = useCallback(() => {
    // A PIN belongs to a person. The passphrase-only session of an unclaimed installation
    // has no account to hang one on, so the padlock is dead there rather than offering a
    // dialog the server would refuse.
    if (!user || !screenLockHere) return;
    if (!session?.screen_pin_set) setPinDialog({ after: "lock" });
    else lockScreen.mutate();
  }, [user, screenLockHere, session?.screen_pin_set, lockScreen]);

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

  // Until a Telegram account and the proxy account are connected, the app is the setup page
  // (A4, setupGate.ts): every other page sends you there and the rail draws them shut. The
  // answer is the Dashboard checklist's, read from the tables.
  const onboarding = useOnboarding();
  // On a server the connections are optional and hold nothing shut (D197).
  const setup = setupState(onboarding.data, onAServer);
  // Ready is drawn once, when this shell watched setup finish — not for somebody whose setup
  // was done long ago and who simply opened the app.
  const sawSetup = useRef(false);
  if (setup && !setup.done) sawSetup.current = true;
  const [readyDismissed, setReadyDismissed] = useState(false);

  // The groups this person may see. The server still refuses what the rail hides.
  const nav = useMemo(() => {
    const groups: { label: string; items: NavItem[] }[] = NAV.map((group) => ({
      ...group,
      items: group.items
        .filter((item) => !item.permission || can(item.permission))
        // API keys (2026-11-23) and Account Lab (2026-11-25) are the site's; the desktop app
        // leaves them out (`onAServer.ts`).
        .filter((item) => shownHere(item.to, onAServer))
        .map((item) => ({ ...item, locked: lockedWhileSettingUp(item.to, setup) })),
    })).filter((group) => group.items.length > 0);
    if (setup && !setup.done) {
      groups.unshift({
        label: "Start here",
        items: [{ to: "/setup", label: "Set up", icon: Icon.ListChecks, key: "e" }],
      });
    }
    return groups;
  }, [can, setup, onAServer]);

  // A temporary password opens nothing but the account page (the server refuses the rest
  // with `auth.password_change_required`), so land there rather than on a wall of 403s.
  useEffect(() => {
    if (user?.must_change_password && !location.pathname.startsWith("/account")) {
      navigate("/account?tab=security", { replace: true });
    }
  }, [user?.must_change_password, location.pathname, navigate]);

  // The close guard belongs to the app window only. In Chromium's app mode (`--app`, no
  // toolbar) closing the window is closing the app, and the prompt guards the stop. In a
  // browser tab a reload is a reload: prompting there stopped every refresh and every
  // headless check on a dialog.
  useEffect(() => {
    const appWindow =
      (typeof matchMedia === "function" && matchMedia("(display-mode: standalone)").matches) ||
      window.toolbar?.visible === false;
    if (!appWindow) return;
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
      return "";
    };

    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, []);

  // Strip native OS window frame if running in Chromium desktop app mode. Our own × (Stop) is
  // drawn only when that worked: where the native frame stays — a browser tab, a window the
  // server could not find — its own close button is already there, and two read as a mistake
  // (the operator, 2026-11-13: "i saw two close icons, keep one").
  const [frameless, setFrameless] = useState(false);
  useEffect(() => {
    // The copy on a server has no window of its own to strip, and refuses to try (V2b). The
    // installed app's window is its shell's, and keeps Windows' frame and close (D237): asked
    // here, the server found it by its title and took its title bar off right after sign-in.
    if (!offeredHere("window", onAServer, installedApp)) return;
    api
      .systemWindowStripFrame()
      .then((result) =>
        setFrameless(
          Boolean(result.ok) && (result.action === "frame_stripped" || result.action === "already_frameless"),
        ),
      )
      .catch(() => setFrameless(false));
  }, [onAServer, installedApp]);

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
      ...(user && screenLockHere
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
    [navigate, tour, theme, setTheme, nav, user, can, signOut, lockNow, screenLockHere],
  );

  // The search is an icon on every page (Ctrl K opens it from anywhere); the trail is the
  // state of the machine, in one order: the guard, search, help, the bell, the stop.
  const tools = useMemo(
    () => ({
      mobileNav: {
        open: mobileNavOpen,
        toggle: () => setMobileNavOpen((prev) => !prev),
        close: () => setMobileNavOpen(false),
      },
      trail: (
        <>
          <SafeModeIndicator />
          <IconButton label="Search or jump anywhere (Ctrl K)" onClick={() => setPalette(true)} data-tour="search">
            <Icon.Search {...ICON} />
          </IconButton>
          <HelpMenu />
          {/* Light, dark or the machine's: it was at the foot of the rail, which is the
              person's now. Beside the bell, as in the website's Admin Portal. */}
          <ThemeButton />
          <NotificationBell />
          {frameless && <DesktopWindowControls />}
        </>
      ),
    }),
    [mobileNavOpen, frameless],
  );

  // Until both connections are in, the journey is the app (A4, journey.ts) — no rail, no
  // topbar, nothing on screen that cannot be used yet.
  if (onboarding.isLoading) return <LoadingScreen label="Starting" />;
  if (setup && (!setup.done || (sawSetup.current && !readyDismissed))) {
    return (
      <SetupJourney
        state={setup}
        onFinish={(to) => {
          setReadyDismissed(true);
          navigate(to);
        }}
      />
    );
  }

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
          onLockScreen={screenLockHere ? lockNow : undefined}
          lockingScreen={lockScreen.isPending}
          canLockVault={can("vault.lock")}
          onLockVault={() => setConfirmLock(true)}
          user={user}
          onSignOut={() => signOut.mutate()}
          signingOut={signOut.isPending}
          readOnly={!offeredHere("profileEdit", onAServer)}
          manageAt={session?.account_url ?? null}
        />
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          
          <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
            {/* One boundary per page, keyed by the path: a page that throws takes itself
                down and leaves the rail, the banner and the footer standing, and moving
                to another page draws a fresh one. The root boundary in App stays for
                anything outside a page. */}
            <ErrorBoundary key={location.pathname} where="This page">
            <Suspense
              fallback={
                <div className="flex flex-1 items-center justify-center p-6">
                  <MarkLoader size={28} />
                </div>
              }
            >
            {setup === null && onboarding.isLoading ? (
              <div className="flex flex-1 items-center justify-center p-6">
                <MarkLoader size={28} />
              </div>
            ) : routeWhileSettingUp(location.pathname, setup) ? (
              <Navigate to="/setup" replace />
            ) : (
            <Routes>
              <Route path="/" element={<Navigate to="/dashboard" replace />} />
              <Route path="/setup" element={<SetupPage />} />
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
              {/* The site's alone (D219-D221): on a PC their addresses go to the dashboard. */}
              <Route path="/assistant" element={onAServer ? <AssistantPage /> : <Navigate to="/dashboard" replace />} />
              <Route path="/hub" element={onAServer ? <HubPage /> : <Navigate to="/dashboard" replace />} />
              <Route path="/hub/installations" element={onAServer ? <HubPage /> : <Navigate to="/dashboard" replace />} />
              <Route path="/hub/deliveries" element={onAServer ? <HubPage /> : <Navigate to="/dashboard" replace />} />
              <Route path="/hub/clients" element={onAServer ? <HubPage /> : <Navigate to="/dashboard" replace />} />
              <Route path="/hub/alerts" element={onAServer ? <HubPage /> : <Navigate to="/dashboard" replace />} />
              <Route path="/hub/log" element={onAServer ? <HubPage /> : <Navigate to="/dashboard" replace />} />
              <Route path="/profile" element={<ProfilePage />} />
              <Route path="/profile/:phone" element={<AccountDetailPage />} />
              {/* Each tab is a URL, so it can be linked, bookmarked, opened in a second
                  window and reached with Back. The tab was component state, which meant
                  every one of the four tabs was the same address: a reload dropped the
                  operator back on Overview, Back left the page entirely, and there was no
                  way to send anyone "look at this account's buyer history". */}
              <Route path="/profile/:phone/:tab" element={<AccountDetailPage />} />
              {/* The site's page, not the desktop app's (2026-11-23, `onAServer.ts`). */}
              <Route
                path="/api-keys"
                element={onAServer ? <ApiKeysPage /> : <Navigate to="/dashboard" replace />}
              />
              {/* The site's page since 2026-11-25: on a PC its address goes to the dashboard. */}
              <Route
                path="/tglab"
                element={onAServer ? <TgLabPage /> : <Navigate to="/dashboard" replace />}
              />
              <Route path="/account" element={<AccountPage />} />
              <Route
                path="/users"
                // The site's alone on a PC since SP-03 (who signs in is the website's, D181).
                element={
                  onAServer && can("users.read") ? <UsersPage /> : <Navigate to={onAServer ? "/account" : "/dashboard"} replace />
                }
              />
              {/* The Teams page went on 2026-09-05 (D60): a team is a label on the person. */}
              <Route path="/teams" element={<Navigate to="/users" replace />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<Navigate to="/dashboard" replace />} />
            </Routes>
            )}
            </Suspense>
            </ErrorBoundary>
          </main>
          <StatusStrip />
        </div>
      </div>

      <CommandPalette open={palette} onClose={() => setPalette(false)} commands={commands} />
      {shortcuts && <Shortcuts onClose={() => setShortcuts(false)} />}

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
          "press inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-control",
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
        toast.error("Could not stop Saba Center", problemOf(error)?.detail);
      });
  }, [toast]);

  return (
    <>
      <span aria-hidden="true" className="mx-1 h-5 w-px bg-line" />
      <IconButton label="Stop Saba Center" tone="danger" onClick={() => setConfirmExit(true)}>
        <Icon.Close {...ICON} />
      </IconButton>

      {confirmExit && (
        <ConfirmDialog
          title="Stop Saba Center?"
          tone="danger"
          icon={<Icon.Power size={16} {...ICON} />}
          body={
            <>
              Stops the worker, the Telegram sessions and the server.
              <span className="mt-2 block text-muted">
                Start it again with <code className="font-mono text-ink">start.bat</code>.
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
        <div className="fixed inset-0 z-[9999] flex flex-col items-center justify-center bg-app text-ink">
          <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-float bg-bad-soft text-bad">
            <Icon.Power size={24} {...ICON} />
          </div>
          <h2 className="text-lg font-semibold text-ink">
            {stopState === "stopped" ? "Saba Center stopped" : "Stopping Saba Center…"}
          </h2>
          <p className="mt-1.5 text-sm text-muted">
            {stopState === "stopped" ? "Run start.bat to start it again." : "Asking the server to stop."}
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
  readOnly,
  manageAt,
}: {
  groups: typeof NAV;
  collapsed: boolean;
  onToggle: () => void;
  /** False while the window is too narrow to expand into — the control would do nothing. */
  canToggle?: boolean;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
  /** Covers this screen at once, or offers to set the PIN first (**D80**). No confirmation:
   *  a lock you have to agree to is a lock nobody uses. Absent on the copy on a server, where
   *  the screen lock is not offered (`onAServer.ts`). */
  onLockScreen?: () => void;
  lockingScreen: boolean;
  /** Only an owner or admin may drop the data key for everyone. */
  canLockVault: boolean;
  /** Raises the shell's own confirm dialog, so the menu and the palette share one. */
  onLockVault: () => void;
  user: User | null;
  onSignOut: () => void;
  signingOut: boolean;
  /** The desktop app (2026-11-25): the person's details are read-only here. */
  readOnly: boolean;
  /** Where they are changed instead: center.sabamobela.com's My account; null on the server. */
  manageAt: string | null;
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

  // Settings and Audits & Logs sit at the foot of the rail, the rest in their groups.
  const pinned = splitNav(groups);

  const badgeTitles: Record<string, string> = {
    sellable: `${sellable} number${sellable === 1 ? "" : "s"} ready to sell`,
    quarantine: `${quarantine} number${quarantine === 1 ? "" : "s"} in quarantine`,
  };

  return (
    <>
      {/* Below 1024 the rail is a drawer over the page, behind a scrim. */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 bg-scrim lg:hidden" onClick={onCloseMobile} aria-hidden="true" />
      )}
      <nav
        data-tour="nav"
        aria-label="Main"
        className={cx(
          "z-50 flex shrink-0 select-none flex-col border-r border-rail-line bg-rail text-rail-ink",
          "max-lg:fixed max-lg:inset-y-0 max-lg:left-0 max-lg:w-[232px] max-lg:shadow-float max-lg:motion-base",
          mobileOpen ? "max-lg:translate-x-0" : "max-lg:-translate-x-full",
          "lg:static lg:translate-x-0",
          collapsed ? "lg:w-14" : "lg:w-[232px]",
        )}
      >
        {/* The brand block is the top bar's height, so the two make one band. */}
        <div
          className={cx(
            "flex h-12 shrink-0 select-none items-center border-b border-rail-line",
            collapsed ? "justify-between px-3 lg:justify-center lg:px-0" : "justify-between pl-4 pr-2",
          )}
        >
          <div className={cx("flex min-w-0 items-center", collapsed && "lg:hidden")}>
            <BrandWord compact={collapsed && !mobileOpen} className="truncate text-base text-rail-ink" />
          </div>
          {/* The fold, in the rail's own head (the owner, 2026-11-19, of the website's Admin
              Portal: "the sidebar expand and collapse button keep inside on sidebar"). Folded,
              it is all the head holds: the rail is a column of signs, and the brand returns
              with the room to say it. Not drawn where the window is too narrow to unfold into. */}
          {canToggle && (
            <IconButton
              label={collapsed ? "Expand sidebar (Ctrl+B)" : "Collapse sidebar (Ctrl+B)"}
              onClick={onToggle}
              className="max-lg:hidden"
            >
              {collapsed ? <Icon.ExpandSidebar size={15} {...ICON} /> : <Icon.CollapseSidebar size={15} {...ICON} />}
            </IconButton>
          )}
          {onCloseMobile && (
            <IconButton label="Close navigation" size="sm" onClick={onCloseMobile} className="lg:hidden">
              <Icon.X {...ICON} />
            </IconButton>
          )}
        </div>

        <div className={cx("rail-scroll flex-1 py-3", collapsed ? "px-2" : "px-2.5")}>
          {pinned.main.map((group, index) => (
            <div key={group.label || index} className={index > 0 ? "mt-4" : undefined}>
              {group.label &&
                (collapsed ? (
                  <>
                    <p className="mb-1 px-2.5 text-xs font-medium text-rail-muted lg:hidden">{group.label}</p>
                    {index > 0 && <div className="mx-2 mb-2 hidden border-t border-rail-line lg:block" />}
                  </>
                ) : (
                  <p className="mb-1 px-2.5 text-xs font-medium text-rail-muted">{group.label}</p>
                ))}
              <ul className="space-y-0.5">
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
          ))}
        </div>

        {pinned.bottom.length > 0 && (
          <ul className={cx("shrink-0 space-y-0.5 border-t border-rail-line py-2", collapsed ? "px-2" : "px-2.5")}>
            {pinned.bottom.map((item) => (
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
        )}

        <RailFoot
          collapsed={collapsed}
          onLockScreen={onLockScreen}
          lockingScreen={lockingScreen}
          canLockVault={canLockVault}
          onLockVault={onLockVault}
          user={user}
          onSignOut={onSignOut}
          signingOut={signingOut}
          readOnly={readOnly}
          manageAt={manageAt}
        />
      </nav>
    </>
  );
}

/**
 * Who is signed in, at the foot of the rail: their picture or initials, their name and their
 * role, and behind it their menu (the owner, 2026-11-19: "in sidebar bottom keep my profile
 * like you just built in admin portal").
 *
 * It was an icon among four -- the person, the screen lock, the theme, the fold -- after the
 * operator had asked on 2026-09-05 for the name to go from the rail. The owner asked for it
 * back, as the website's Admin Portal has it: the person is who the rail is for. The theme
 * went to the top bar and the fold to the rail's head; the screen lock is in this menu, on the
 * desktop app only. Folded, the rail shows the picture alone, and its tooltip says the rest.
 *
 * On the desktop app it is read-only since 2026-11-25 (the owner: "in sidebar bottom keep only
 * login user information, read-only, user can't edit anything; keep edit, update, all those
 * actions in center.sabamobela.com"): the menu shows who is signed in, links to My account on
 * center.sabamobela.com for any change, and keeps what changes no detail -- the login activity,
 * the two locks and signing out. My account here is the same card, to read.
 */
function UserButton({
  user,
  collapsed,
  onSignOut,
  signingOut,
  canLockVault,
  onLockVault,
  onLockScreen,
  lockingScreen,
  readOnly,
  manageAt,
}: {
  user: User | null;
  collapsed: boolean;
  onSignOut: () => void;
  signingOut: boolean;
  /** Only an owner or admin may drop the data key for everyone. */
  canLockVault: boolean;
  onLockVault: () => void;
  /** The screen lock: on the desktop app only, and for a person (D80). */
  onLockScreen?: () => void;
  lockingScreen: boolean;
  /** The desktop app: the person's details are read here and changed on the site. */
  readOnly: boolean;
  /** Where they are changed: center.sabamobela.com's My account. */
  manageAt: string | null;
}) {
  const navigate = useNavigate();
  const name = user ? user.full_name || user.username : "Operator";
  const role = user ? ROLE_LABEL[user.role] : "vault-key session";
  const siteName = manageAt ? siteOf(manageAt) : "center.sabamobela.com";
  return (
    <Dropdown
      align="left"
      side="top"
      width={240}
      trigger={({ toggle, open }) => (
        <button
          type="button"
          onClick={toggle}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label={`${name}, ${role}: account, login activity, sign out`}
          title={collapsed ? `${name} · ${role}` : undefined}
          data-tour="user-chip"
          className={cx(
            "press motion-fast flex w-full min-w-0 items-center gap-2.5 rounded-control text-left",
            collapsed ? "justify-start px-2 py-1.5 lg:justify-center lg:px-0" : "px-2 py-1.5",
            open ? "bg-rail-raised text-rail-ink" : "text-rail-ink hover:bg-rail-raised",
          )}
        >
          {user ? (
            <Avatar user={user} src={api.userAvatarUrl(user.id, user.avatar_at)} size={30} className="shrink-0 ring-rail-line" />
          ) : (
            <span className="inline-flex size-[30px] shrink-0 items-center justify-center rounded-full bg-rail-raised">
              <Icon.Account size={15} {...ICON} />
            </span>
          )}
          <span className={cx("min-w-0 flex-1 leading-tight", collapsed && "lg:hidden")}>
            <span className="block truncate text-sm font-semibold">{name}</span>
            <span className="block truncate text-xs text-rail-muted">{role}</span>
          </span>
          <Icon.ChevronsUpDown size={14} {...ICON} className={cx("shrink-0 text-rail-muted", collapsed && "lg:hidden")} />
        </button>
      )}
    >
      {(close) => (
        <>
          <MenuLabel>
            {name}
            <span className="ml-1.5 normal-case tracking-normal text-faint">· {role}</span>
          </MenuLabel>
          {readOnly && user?.email && (
            // Who is signed in, to read: the address they sign in with. Not a button.
            <p className="break-all px-3 pb-1.5 text-xs text-muted">{user.email}</p>
          )}
          {readOnly && user && manageAt && (
            <MenuItem
              icon={<Icon.ExternalLink size={14} {...ICON} />}
              onClick={() => {
                close();
                // The desktop app hands an http(s) address to the system's browser.
                window.open(manageAt, "_blank", "noopener,noreferrer");
              }}
            >
              Manage on {siteName}
            </MenuItem>
          )}
          <MenuItem
            icon={<Icon.Account size={14} {...ICON} />}
            onClick={() => {
              close();
              navigate("/account");
            }}
          >
            {readOnly ? "View my account" : "My account"}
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
          {onLockScreen && user && (
            <MenuItem
              icon={<Icon.Lock size={14} {...ICON} />}
              disabled={lockingScreen}
              right={<span className="font-mono text-xs text-faint">Ctrl+Shift+L</span>}
              onClick={() => {
                close();
                onLockScreen();
              }}
            >
              Lock the screen
            </MenuItem>
          )}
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
 * One row of the rail. The open page is an accent pill with a 2 px bar on its left edge.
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
  const count = badge > 99 ? "99+" : String(badge);
  if (item.locked) {
    return (
      <li>
        <Tooltip tip="Connect your Telegram account and the proxy account first — Set up">
          <span
            aria-disabled="true"
            aria-label={`${item.label} — shut until the setup is done`}
            className={cx(
              "relative flex h-[34px] cursor-not-allowed select-none items-center gap-2.5 rounded-control text-base font-medium text-rail-muted opacity-50 [&_svg]:size-4",
              collapsed ? "justify-start px-2.5 lg:justify-center lg:px-0" : "px-2.5",
            )}
          >
            <item.icon {...ICON} className="shrink-0" />
            <span className={cx("truncate", collapsed && "lg:hidden")}>{item.label}</span>
            <Icon.Lock {...ICON} className={cx("ml-auto shrink-0", collapsed && "lg:hidden")} />
          </span>
        </Tooltip>
      </li>
    );
  }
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
          className={({ isActive }) =>
            cx(
              "press motion-fast relative flex h-[34px] select-none items-center gap-2.5 rounded-control text-base font-medium [&_svg]:size-4",
              collapsed ? "justify-start px-2.5 lg:justify-center lg:px-0" : "px-2.5",
              isActive
                ? "nav-active bg-rail-raised text-rail-ink"
                : "text-rail-muted hover:bg-rail-raised hover:text-rail-ink",
            )
          }
        >
          <item.icon {...ICON} className="shrink-0" />
          <span className={cx("truncate", collapsed && "lg:hidden")}>{item.label}</span>
          {badge > 0 && (
            <Tooltip tip={badgeTitle || undefined}>
              <span
                className={cx(
                  "ml-auto inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-control bg-rail-raised px-1.5 font-mono text-xs text-rail-ink",
                  collapsed && "lg:hidden",
                )}
              >
                {count}
              </span>
            </Tooltip>
          )}
          {collapsed && badge > 0 && (
            <span
              aria-hidden="true"
              className="absolute right-1.5 top-1.5 hidden h-1.5 w-1.5 rounded-full bg-accent lg:block"
            />
          )}
        </NavLink>
      </Tooltip>
    </li>
  );
}

/**
 * The foot of the rail: the person signed in, and nothing else (the owner, 2026-11-19).
 *
 * It was four signs in a row -- the person, the screen lock, the theme, the fold -- and before
 * that five lines of telemetry (worker, vault, safe mode, account count, version), none of it
 * actionable there: an alarm is the banner across the top of the page (`SystemBanner`). The
 * theme is in the top bar now, the fold in the rail's head, and the screen lock in the
 * person's own menu, on the desktop app only (**D80**; `onAServer.ts`). The vault lock, the
 * heavy one that drops the data key and signs everyone out, stays in that menu beside *Sign
 * out*, with its confirmation.
 */
function RailFoot({
  collapsed,
  onLockScreen,
  lockingScreen,
  canLockVault,
  onLockVault,
  user,
  onSignOut,
  signingOut,
  readOnly,
  manageAt,
}: {
  collapsed: boolean;
  onLockScreen?: () => void;
  lockingScreen: boolean;
  canLockVault: boolean;
  onLockVault: () => void;
  user: User | null;
  onSignOut: () => void;
  signingOut: boolean;
  readOnly: boolean;
  manageAt: string | null;
}) {
  return (
    <div data-tour="rail-status" className={cx("shrink-0 border-t border-rail-line py-2", collapsed ? "px-2" : "px-2.5")}>
      <UserButton
        user={user}
        collapsed={collapsed}
        onSignOut={onSignOut}
        signingOut={signingOut}
        canLockVault={canLockVault}
        onLockVault={onLockVault}
        onLockScreen={onLockScreen}
        lockingScreen={lockingScreen}
        readOnly={readOnly}
        manageAt={manageAt}
      />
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
