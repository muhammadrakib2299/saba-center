/**
 * My account — one card for the signed-in person, the way a ledger keeps an account.
 *
 * The heading of the card is the person: their picture or initials, their name, their row
 * number in the mono (№ 1 — the same mark the app is named by), the handle they sign in
 * with, and their standing stamped beside it. Everything under the heading is a tab of that
 * one card: **Profile** (the details they may change, and the standing they may not),
 * **Security** (the password, the second factor, where they are signed in) and **Login
 * activity** (the last thirty days as bars, the figures, the attempts, the devices).
 *
 * A vault-key-only session — an installation nobody has claimed — gets the same card with
 * an empty seat and the one action that fills it. This is the page a person goes to when
 * they wonder who the app thinks they are, so the answer "nobody yet" belongs here, with the
 * remedy, rather than in a grey box saying so.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api } from "../../api/client";
import type { LoginActivity, LoginStats, PermissionInfo, SessionInfo, User } from "../../api/client";
import { Bars, type Point } from "../../components/charts";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  ConfirmDialog,
  CopyButton,
  CopyValue,
  ErrorState,
  Field,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SkeletonText,
  Stat,
  Tabs,
  cx,
  dayLabel,
  inputClass,
  problemOf,
  useTicker,
} from "../../components/ui";
import { momentLabel } from "../../components/format";
import { Avatar } from "./Avatar";
import { LoginEventsTable, REASON_LABEL, deviceOf } from "./LoginEventsTable";
import { ROLE_LABEL, ROLE_TONE, useCan } from "./session";
import { ScreenLockCard } from "./ScreenLock";
import { VaultKeyCard } from "./VaultKeyCard";
import { Tooltip } from "../../components/tooltip";
import { DevicePermissionsTab } from "./DevicePermissionsTab";
import { offeredHere, thisPlace } from "./onAServer";

type Tab = "profile" | "security" | "activity" | "permissions";
const TABS: Tab[] = ["profile", "security", "activity", "permissions"];

/** ``titled={false}`` in the setup journey's drawer, which carries the title itself. */
export function AccountPage({ titled = true }: { titled?: boolean } = {}) {
  useTicker(30_000);
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") ?? "";
  const tab: Tab = TABS.includes(raw as Tab) ? (raw as Tab) : "profile";
  const setTab = (next: Tab) => {
    const search = new URLSearchParams(params);
    search.set("tab", next);
    setParams(search, { replace: true });
  };

  const { user: sessionUser, session } = useCan();
  // Device access asks Windows; the copy on a server has none, and leaves the tab out (V2b).
  const deviceAccess = offeredHere("deviceAccess", session?.on_a_server);
  // The desktop app shows the person's details to read; they are changed on the site
  // (2026-11-25, `onAServer.ts`), at center.sabamobela.com's own My account.
  const editHere = offeredHere("profileEdit", session?.on_a_server);
  const manageAt = session?.account_url ?? null;
  const shown: Tab = tab === "permissions" && !deviceAccess ? "profile" : tab;
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, enabled: !!sessionUser, retry: false });

  return (
    <Page>
      {titled && <PageHeader title="My account" />}
      <PageFill flush className="scroll-area flex-1 flex flex-col">
        {!sessionUser ? (
          <div className="flex flex-col gap-3 p-3 sm:gap-4 sm:p-4">
            <EmptySeat />
            {deviceAccess ? <DevicePermissionsTab /> : null}
          </div>
        ) : (
          <section className="flex flex-col flex-1 min-h-0">
            {me.isLoading || !me.data ? (
              <div className="p-3 sm:p-4">
                {me.error ? (
                  <ErrorState error={me.error} onRetry={() => me.refetch()} />
                ) : (
                  <SkeletonText lines={4} />
                )}
              </div>
            ) : (
              <>
                <div className="border-b border-line bg-surface">
                  <IdentityBand user={me.data} device={session?.device ?? ""} editHere={editHere} />
                </div>
                <Tabs
                  value={shown}
                  onChange={setTab}
                  tabs={[
                    {
                      value: "profile",
                      label: "Profile",
                      icon: <Icon.Account size={12} {...ICON} />,
                    },
                    {
                      value: "security",
                      label: "Security",
                      icon: <Icon.Lock size={12} {...ICON} />,
                    },
                    {
                      value: "activity",
                      label: "Login activity",
                      icon: <Icon.SignIn size={12} {...ICON} />,
                    },
                    ...(deviceAccess
                      ? [
                          {
                            value: "permissions" as const,
                            label: "Device access",
                            icon: <Icon.ShieldCheck size={12} {...ICON} />,
                          },
                        ]
                      : []),
                  ]}
                />
                <div className="flex-1 p-3 sm:p-4">
                  {shown === "profile" ? (
                    <ProfileTab user={me.data} editHere={editHere} manageAt={manageAt} />
                  ) : shown === "security" ? (
                    <SecurityTab user={me.data} />
                  ) : shown === "activity" ? (
                    <ActivityTab />
                  ) : (
                    <DevicePermissionsTab />
                  )}
                </div>
              </>
            )}
          </section>
        )}
      </PageFill>
    </Page>
  );
}

/* ================================================================ the heading */

/**
 * The account's heading: who this is, stamped with what they are.
 *
 * The row number is set in the mono with the app's own mark, because a person here is a
 * numbered row in the same ledger as everything else — and because the handle beside it is
 * the thing they type to sign in, so it is drawn as an identifier, not a name.
 */
function IdentityBand({ user, device, editHere }: { user: User; device: string; editHere: boolean }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const fileInput = useRef<HTMLInputElement>(null);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["me"] });
    queryClient.invalidateQueries({ queryKey: ["session"] });
    queryClient.invalidateQueries({ queryKey: ["users"] });
  };
  const upload = useMutation({
    mutationFn: (file: File) => api.uploadAvatar(file),
    onSuccess: () => {
      toast.success("Picture updated");
      refresh();
    },
    onError: (error) => toast.error("That picture was refused", problemOf(error)?.detail),
  });
  const remove = useMutation({
    mutationFn: () => api.removeAvatar(),
    onSuccess: () => refresh(),
    onError: (error) => toast.error("Could not remove it", problemOf(error)?.detail),
  });

  return (
    <div className="flex flex-wrap items-start gap-4 sm:gap-5 px-3.5 sm:px-5 pb-3 sm:pb-4 pt-4 sm:pt-5">
      <div className="flex flex-col items-center gap-1.5">
        <Avatar user={user} src={api.myAvatarUrl(user.avatar_at)} size={76} />
        {/* The picture is changed on the site (2026-11-25): the desktop app only shows it. */}
        {editHere && (
          <>
            <input
              ref={fileInput}
              type="file"
              accept="image/png,image/jpeg"
              className="hidden"
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) upload.mutate(file);
                event.target.value = "";
              }}
            />
            <div className="flex items-center gap-0.5">
              <Tooltip tip="PNG or JPEG, under 1 MB">
                <button
                  type="button"
                  className="press rounded px-1 text-xs text-muted hover:text-ink"
                  disabled={upload.isPending}
                  onClick={() => fileInput.current?.click()}
                >
                  {user.avatar_at ? "Change picture" : "Add a picture"}
                </button>
              </Tooltip>
              {user.avatar_at && (
                <>
                  <span className="text-faint">·</span>
                  <button
                    type="button"
                    className="press rounded px-1 text-xs text-muted hover:text-bad"
                    disabled={remove.isPending}
                    onClick={() => remove.mutate()}
                  >
                    Remove
                  </button>
                </>
              )}
            </div>
          </>
        )}
      </div>

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <h2 className="truncate text-xl font-semibold leading-tight text-ink">
            {user.full_name || user.username}
          </h2>
          <Pill value={ROLE_LABEL[user.role]} kind="plain" tone={ROLE_TONE[user.role]} />
          {!user.active ? (
            <Pill value="Deactivated" kind="plain" tone="bad" dot />
          ) : user.must_change_password ? (
            <Pill value="Temporary password" kind="plain" tone="warn" dot />
          ) : (
            <Pill value="Active" kind="plain" tone="good" dot />
          )}
        </div>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 font-mono text-base text-muted">
          <span className="text-accent">№ {user.id}</span>
          <span className="text-line-strong">·</span>
          <span className="text-ink">@{user.username}</span>
        </p>
        <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-sm text-muted">
          <span className="inline-flex items-center gap-1.5">
            <Icon.Email size={12} {...ICON} className="text-faint" />
            {user.email}
          </span>
          {user.phone && (
            <span className="inline-flex items-center gap-1.5 font-mono">
              <Icon.Phone size={12} {...ICON} className="text-faint" />
              {user.phone}
            </span>
          )}
        </p>
        <p className="mt-2 text-sm leading-relaxed text-faint">
          Member since {dayLabel(user.created_at)}
          {user.last_login_at && (
            <>
              {" "}
              · signed in <RelativeTime value={user.last_login_at} />
              {device ? ` from ${device}` : ""}
            </>
          )}
          {" "}
          · {user.login_count} sign-in{user.login_count === 1 ? "" : "s"}
        </p>
      </div>
    </div>
  );
}

/** The same card, for a session that has no person behind it. */
function EmptySeat() {
  return (
    <section className="panel flex flex-col overflow-hidden">
      <div className="flex flex-wrap items-start gap-5 px-5 pb-5 pt-5">
        <span
          aria-hidden="true"
          className="flex h-[76px] w-[76px] shrink-0 items-center justify-center rounded-full border border-dashed border-line-strong text-faint"
        >
          <Icon.Account size={28} {...ICON} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
            <h2 className="text-xl font-semibold leading-tight text-ink">
              Nobody yet
            </h2>
            <Pill value="Recovery-key session" kind="plain" tone="neutral" dot />
          </div>
          <p className="mt-1 font-mono text-base text-muted">
            <span className="text-faint">№ —</span>
          </p>
          <p className="mt-2 text-base text-muted">
            Opened with the recovery key alone. People sign in with their Saba MoBeLa account
          </p>
        </div>
      </div>
    </section>
  );
}

/* ===================================================================== profile */

function ProfileTab({ user, editHere, manageAt }: { user: User; editHere: boolean; manageAt: string | null }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const initial = useMemo(
    () => ({
      full_name: user.full_name,
      username: user.username,
      email: user.email,
      phone: user.phone,
    }),
    [user.full_name, user.username, user.email, user.phone],
  );
  const [form, setForm] = useState(initial);
  useEffect(() => setForm(initial), [initial]);
  const dirty = (Object.keys(initial) as (keyof typeof initial)[]).some(
    (key) => form[key] !== initial[key],
  );

  const save = useMutation({
    mutationFn: () => api.updateMe(form),
    onSuccess: () => {
      toast.success("Details saved");
      queryClient.invalidateQueries({ queryKey: ["me"] });
      queryClient.invalidateQueries({ queryKey: ["session"] });
      queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (error) => toast.error("Not saved", problemOf(error)?.detail),
  });

  return (
    <div className="grid gap-3 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <Panel title="Details" icon={<Icon.Badge size={13} {...ICON} />}>
        {user.must_change_password && (
          <Callout tone="warn" className="mb-3" title="Choose a new password first">
            Nothing else opens until you change it on the Security tab
          </Callout>
        )}
        {!editHere ? (
          <ReadOnlyDetails user={user} manageAt={manageAt} />
        ) : (
          <form
            className="grid gap-3 sm:grid-cols-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (dirty) save.mutate();
            }}
          >
            <Field label="Full name">
              <input
                className={inputClass}
                value={form.full_name}
                autoComplete="name"
                onChange={(event) => setForm({ ...form, full_name: event.target.value })}
              />
            </Field>
            <Field label="Username" hint="Letters, digits, dots, dashes and underscores">
              <input
                className={cx(inputClass, "font-mono")}
                value={form.username}
                autoComplete="username"
                onChange={(event) => setForm({ ...form, username: event.target.value })}
              />
            </Field>
            {/* Read-only (2026-11-25): the address is the Saba MoBeLa account this person signs
                in with, and how the app finds them at every sign-in (users.update_profile). */}
            <Field label="Email" hint="Your Saba MoBeLa account's; it signs you in">
              <input
                className={inputClass}
                type="email"
                value={form.email}
                autoComplete="email"
                readOnly
                aria-readonly="true"
              />
            </Field>
            <Field label="Phone" hint="With the country code, like +44 7911 123456.">
              <input
                className={cx(inputClass, "font-mono")}
                value={form.phone}
                autoComplete="tel"
                onChange={(event) => setForm({ ...form, phone: event.target.value })}
              />
            </Field>
            <div className="flex items-center gap-2 sm:col-span-2">
              <Button variant="primary" type="submit" disabled={!dirty} loading={save.isPending}>
                Save details
              </Button>
              {dirty && (
                <Button variant="ghost" type="button" onClick={() => setForm(initial)}>
                  Discard
                </Button>
              )}
              {!dirty && (
                <span className="text-xs text-faint">Nothing changed.</span>
              )}
            </div>
          </form>
        )}
      </Panel>

      <div className="flex flex-col gap-3">
        <Panel title="Standing" icon={<Icon.Role size={13} {...ICON} />}>
          <Row label="Role">
            <Pill value={ROLE_LABEL[user.role]} kind="plain" tone={ROLE_TONE[user.role]} />
          </Row>
          <Row label="Status">
            {user.active ? (
              <Pill value="Active" kind="plain" tone="good" dot />
            ) : (
              <Pill value="Deactivated" kind="plain" tone="bad" dot />
            )}
          </Row>
          <Row label="Two-factor">
            {user.twofa_enrolled ? (
              <Pill value="On" kind="plain" tone="good" />
            ) : (
              <Pill value="Off" kind="plain" tone="warn" />
            )}
          </Row>
          <Row label="Team">
            {user.team ? user.team : <span className="text-faint">none</span>}
          </Row>
          {/* The person's Saba MoBeLa account id (D254): the owner asked to see it on the profile
              page. Shown whole, with a Copy that can be seen without hovering. */}
          {user.website_account_id && (
            <Row label="Account ID">
              <span className="flex min-w-0 flex-wrap items-center gap-2">
                <span className="break-all font-mono text-xs text-ink">{user.website_account_id}</span>
                <CopyButton value={user.website_account_id}>Copy</CopyButton>
              </span>
            </Row>
          )}
          <Row label="Member since">
            <Tooltip tip={momentLabel(user.created_at)}><span>{dayLabel(user.created_at)}</span></Tooltip>
          </Row>
          <Row label="Last sign-in">
            {user.last_login_at ? (
              <RelativeTime value={user.last_login_at} />
            ) : (
              <span className="text-faint">never</span>
            )}
          </Row>
          <Row label="Password changed">
            {user.password_changed_at ? <RelativeTime value={user.password_changed_at} /> : "—"}
          </Row>
          <p className="mt-2.5 text-xs text-faint">Set by an owner on the Users page</p>
        </Panel>
        <PermissionsPanel user={user} />
      </div>
    </div>
  );
}

/**
 * The details, to read: the desktop app's My account since 2026-11-25 (the owner: "user can't
 * edit anything; keep edit, update, all those actions in center.sabamobela.com"). The same four
 * the form holds on the site, and the one place they are changed.
 */
function ReadOnlyDetails({ user, manageAt }: { user: User; manageAt: string | null }) {
  const site = (() => {
    try {
      return manageAt ? new URL(manageAt).host : "center.sabamobela.com";
    } catch {
      return "center.sabamobela.com";
    }
  })();
  return (
    <div className="space-y-3">
      <dl className="grid gap-3 sm:grid-cols-2">
        {(
          [
            ["Full name", user.full_name || "—", false],
            ["Username", user.username, true],
            ["Email", user.email, false],
            ["Phone", user.phone || "—", true],
          ] as const
        ).map(([label, value, mono]) => (
          <div key={label} className="min-w-0">
            <dt className="text-xs text-muted">{label}</dt>
            <dd className={cx("mt-0.5 break-words text-base text-ink", mono && "font-mono")}>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-sm text-muted">
        <span>Read-only in the desktop app. Change your details at {site}.</span>
        {manageAt && (
          <Button size="sm" onClick={() => window.open(manageAt, "_blank", "noopener,noreferrer")}>
            <Icon.ExternalLink size={12} {...ICON} />
            Manage on {site}
          </Button>
        )}
      </p>
    </div>
  );
}

/**
 * What the person may do, in words rather than keys, and split by where it came from —
 * the role's own bundle, and anything granted on top. An owner's card says so in one line
 * instead of listing fifteen stamps that all mean "everything".
 */
function PermissionsPanel({ user }: { user: User }) {
  const catalogue = useQuery({ queryKey: ["permissions"], queryFn: api.permissions });
  const byKey = new Map((catalogue.data ?? []).map((p) => [p.key, p]));
  const held = new Set(user.permissions);
  const granted = new Set(user.extra_permissions);
  const label = (key: string) => byKey.get(key)?.label ?? key;
  const fromRole = user.permissions.filter((key) => !granted.has(key));
  const extra = user.permissions.filter((key) => granted.has(key));
  const missing = (catalogue.data ?? []).filter((p: PermissionInfo) => !held.has(p.key));

  return (
    <Panel title="What you can do" icon={<Icon.Secure size={13} {...ICON} />}>
      {catalogue.isLoading ? (
        <SkeletonText lines={2} />
      ) : user.role === "owner" ? (
        <p className="text-sm leading-relaxed text-muted">
          Everything, including granting permissions, managing admins and turning a protection off
        </p>
      ) : user.permissions.length === 0 ? (
        <p className="text-sm leading-relaxed text-muted">
          Every screen, read-only; an owner can grant{" "}
          <span className="text-ink">{missing.map((p) => p.label.toLowerCase()).slice(0, 4).join(", ")}</span>
          {missing.length > 4 ? ` and ${missing.length - 4} more` : ""}.
        </p>
      ) : (
        <div className="space-y-2.5">
          {fromRole.length > 0 && (
            <div>
              <p className="mb-1 text-xs text-faint">With the {ROLE_LABEL[user.role].toLowerCase()} role</p>
              <div className="flex flex-wrap gap-1">
                {fromRole.map((key) => (
                  <Pill key={key} value={label(key)} kind="plain" tone="neutral" size="sm" title={byKey.get(key)?.description} />
                ))}
              </div>
            </div>
          )}
          {extra.length > 0 && (
            <div>
              <p className="mb-1 text-xs text-faint">Granted to you</p>
              <div className="flex flex-wrap gap-1">
                {extra.map((key) => (
                  <Pill key={key} value={label(key)} kind="plain" tone="accent" size="sm" title={byKey.get(key)?.description} />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}

/* ==================================================================== security */

function SecurityTab({ user }: { user: User }) {
  // Drawn for an owner only (D127). The route asks again: `safety.override`, a person,
  // and their password in the request.
  const { can, session } = useCan();
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <CenterAccountCard user={user} place={thisPlace(session?.on_a_server)} />
      {/* The screen lock is the desktop app's (`onAServer.ts`): on a website, signing out is
          what a person who steps away does. */}
      {offeredHere("screenLock", session?.on_a_server) && <ScreenLockCard />}
      {can("safety.override") && <VaultKeyCard />}
      <SessionsCard />
    </div>
  );
}

/**
 * The password and the authenticator are the Saba MoBeLa account's (D115): Saba Center checks
 * them at every sign-in, so they are changed there, not here. This app keeps the password only
 * as a hash of the one the gateway last accepted, for the seven days it may be offline.
 */
function CenterAccountCard({ user, place }: { user: User; place: string }) {
  return (
    <Panel title="Password and authenticator" icon={<Icon.Password size={13} {...ICON} />}>
      <p className="text-base leading-relaxed text-muted">
        You sign in with your Saba MoBeLa account,{" "}
        <span className="font-mono text-ink">{user.email}</span>: its password and the code from
        its authenticator. Change either in the Admin Portal at sabamobela.com.
      </p>
      <p className="mt-2 text-sm leading-relaxed text-faint">
        After a password change, {place} asks once for the recovery key or your previous
        password, then the new one opens it.
      </p>
    </Panel>
  );
}

function SessionsCard() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const sessions = useQuery({
    queryKey: ["sessions"],
    queryFn: api.mySessions,
    refetchInterval: 30_000,
  });
  const [confirm, setConfirm] = useState(false);
  const revoke = useMutation({
    mutationFn: () => api.revokeOtherSessions(),
    onSuccess: (result) => {
      setConfirm(false);
      toast.success(
        result.revoked
          ? `Signed out ${result.revoked} other session${result.revoked === 1 ? "" : "s"}`
          : "Nothing else was signed in",
      );
      queryClient.invalidateQueries({ queryKey: ["sessions"] });
      queryClient.invalidateQueries({ queryKey: ["session"] });
    },
    onError: (error) => toast.error("Could not sign them out", problemOf(error)?.detail),
  });
  const rows = sessions.data ?? [];
  const others = rows.filter((row) => !row.current).length;

  return (
    <Panel
      title="Where you are signed in"
      icon={<Icon.Devices size={13} {...ICON} />}
      meta={rows.length ? `${rows.length} live` : undefined}
      className="lg:col-span-2"
      bodyClassName="p-0"
      actions={
        <Button size="sm" disabled={others === 0} onClick={() => setConfirm(true)}>
          <Icon.LogOut size={11} {...ICON} />
          Sign out everywhere else
        </Button>
      }
      footer="Sessions end with the app, or after the idle timeout in Site Settings"
    >
      {sessions.isLoading ? (
        <div className="p-3">
          <SkeletonText lines={2} />
        </div>
      ) : rows.length === 0 ? (
        <p className="p-3 text-sm text-muted">No live sessions on record.</p>
      ) : (
        <ul className="divide-y divide-line">
          {rows.map((row: SessionInfo) => (
            <SessionLine key={row.session_id} row={row} />
          ))}
        </ul>
      )}
      {confirm && (
        <ConfirmDialog
          title="Sign out everywhere else?"
          body="Every other browser signed in as you loses its session now. This one keeps working."
          confirmLabel="Sign them out"
          loading={revoke.isPending}
          onConfirm={() => revoke.mutate()}
          onCancel={() => setConfirm(false)}
        />
      )}
    </Panel>
  );
}

function SessionLine({ row }: { row: SessionInfo }) {
  const Glyph = /iphone|android|mobile/i.test(row.device)
    ? Icon.Mobile
    : /ipad|tablet/i.test(row.device)
      ? Icon.TabletDevice
      : Icon.Desktop;
  return (
    <li
      className={cx(
        "flex items-center gap-3 px-3 py-2.5 text-sm",
        row.current && "bg-sunken",
      )}
    >
      <Glyph size={16} {...ICON} className={cx("shrink-0", row.current ? "text-accent" : "text-faint")} />
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-2 text-ink">
          {row.device || "Unknown device"}
          {row.current && <Pill value="this browser" kind="plain" tone="accent" size="sm" />}
        </span>
        <span className="block truncate text-xs text-faint">
          signed in <RelativeTime value={row.created_at} /> · expires{" "}
          <RelativeTime value={row.expires_at} />
        </span>
      </span>
      <span className="shrink-0 font-mono text-sm text-muted">{row.ip || "—"}</span>
    </li>
  );
}

/* =================================================================== activity */

/** A day's bar: the day of the month as its label, the date and both counts on hover. */
function toPoints(stats: LoginStats): Point[] {
  // Absent until the server that adds it has been restarted; an empty chart, not a crash.
  return (stats.daily ?? []).map((day) => {
    const date = new Date(`${day.day}T00:00:00Z`);
    const dom = date.getUTCDate();
    return {
      label: dom === 1 ? date.toLocaleDateString(undefined, { month: "short", timeZone: "UTC" }) : String(dom),
      value: day.success,
      hint: `${date.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" })} · ${day.success} signed in${day.failed ? ` · ${day.failed} failed` : ""}${day.locked ? ` · ${day.locked} locked out` : ""}`,
    };
  });
}

function ActivityTab() {
  const activity = useQuery({
    queryKey: ["me", "login-activity"],
    queryFn: api.myLoginActivity,
    refetchInterval: 60_000,
  });
  const data: LoginActivity | undefined = activity.data;
  const stats = data?.stats;
  const points = useMemo(() => (stats ? toPoints(stats) : []), [stats]);
  const daily = stats?.daily ?? [];
  const monthSuccess = daily.reduce((sum, day) => sum + day.success, 0);
  const monthFailed = daily.reduce((sum, day) => sum + day.failed, 0);

  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-3 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Panel
          title="Sign-ins, last 30 days"
          icon={<Icon.SignIn size={13} {...ICON} />}
          meta={
            stats
              ? `${monthSuccess} signed in${monthFailed ? ` · ${monthFailed} failed` : ""}`
              : undefined
          }
          loading={activity.isLoading}
          error={activity.error}
          onRetry={() => activity.refetch()}
        >
          <Bars
            data={points}
            height={132}
            format={(value) => `${value} signed in`}
            emptyLabel="Nothing in the last thirty days"
          />
          <p className="mt-2 text-xs leading-relaxed text-faint">
            One bar per day, in UTC. A day with a tick and no bar is a day you did not sign in;
            failed attempts are counted in the tile beside this and named on hover.
          </p>
        </Panel>

        <div className="grid grid-cols-1 min-[480px]:grid-cols-2 gap-3">
          <Stat
            label="Signed in"
            value={stats?.total_success ?? 0}
            tone="good"
            icon={<Icon.SignIn size={13} {...ICON} />}
            loading={activity.isLoading}
            breakdown={[
              { label: "Last 7 days", value: stats?.success_last_7d ?? 0 },
              {
                label: "First time",
                value: stats?.first_login_at ? dayLabel(stats.first_login_at) : "—",
              },
            ]}
          />
          <Stat
            label="Failed attempts"
            value={stats?.total_failed ?? 0}
            tone={stats && stats.failed_last_24h > 0 ? "warn" : "neutral"}
            icon={<Icon.Alert size={13} {...ICON} />}
            loading={activity.isLoading}
            breakdown={[
              {
                label: "Last 24 hours",
                value: stats?.failed_last_24h ?? 0,
                tone: stats && stats.failed_last_24h > 0 ? "warn" : undefined,
              },
              {
                label: "Last reason",
                value: stats?.last_failed_reason
                  ? (REASON_LABEL[stats.last_failed_reason] ?? stats.last_failed_reason)
                  : "—",
              },
            ]}
          />
          <Stat
            label="Last sign-in"
            value={
              stats?.last_success_at ? (
                <span className="text-xl">
                  <RelativeTime value={stats.last_success_at} />
                </span>
              ) : (
                "—"
              )
            }
            icon={<Icon.Clock size={13} {...ICON} />}
            loading={activity.isLoading}
            sub={stats?.last_success_device || undefined}
          />
          <Stat
            label="From"
            value={<span className="text-xl">{stats?.last_success_ip || "—"}</span>}
            icon={<Icon.Globe size={13} {...ICON} />}
            loading={activity.isLoading}
            sub={
              stats?.locked_until ? (
                <span className="text-warn">
                  locked until <RelativeTime value={stats.locked_until} />
                </span>
              ) : stats?.last_success_ip === "127.0.0.1" ? (
                "this machine"
              ) : undefined
            }
          />
        </div>
      </div>

      <div className="grid gap-3 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel
          title="Recent attempts"
          icon={<Icon.History size={13} {...ICON} />}
          hint="your last twenty, newest first"
          bodyClassName="p-0"
        >
          <LoginEventsTable
            id="my-login-activity"
            rows={data?.recent ?? []}
            loading={activity.isLoading}
            error={activity.error}
            onRetry={() => activity.refetch()}
          />
        </Panel>
        <Panel
          title="Devices seen"
          icon={<Icon.Devices size={13} {...ICON} />}
          meta="last 30 days"
          bodyClassName="p-0"
        >
          {activity.isLoading ? (
            <div className="p-3">
              <SkeletonText lines={3} />
            </div>
          ) : !stats || stats.recent_devices.length === 0 ? (
            <p className="p-3 text-sm text-muted">Nothing on record yet.</p>
          ) : (
            <ul className="divide-y divide-line">
              {stats.recent_devices.map((device) => {
                const Glyph =
                  device.device === "mobile"
                    ? Icon.Mobile
                    : device.device === "tablet"
                      ? Icon.TabletDevice
                      : Icon.Desktop;
                return (
                  <li
                    key={`${device.browser}|${device.os}|${device.ip}`}
                    className="flex items-center gap-3 px-3 py-2.5 text-sm"
                  >
                    <Glyph size={16} {...ICON} className="shrink-0 text-faint" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-ink">
                        {deviceOf(device) || "Unknown device"}
                      </span>
                      <span className="block truncate text-xs text-faint">
                        last <RelativeTime value={device.last_seen} /> · {device.count} sign-in
                        {device.count === 1 ? "" : "s"}
                      </span>
                    </span>
                    <span className="shrink-0 font-mono text-sm text-muted">
                      {device.ip ? <CopyValue value={device.ip} /> : "—"}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>
      </div>
    </div>
  );
}
