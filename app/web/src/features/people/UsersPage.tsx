/**
 * Users — the people who can sign in, and the record of every time anyone tried.
 *
 * Two tabs. **People** is the table: who, what role, whether they are active, when they last
 * signed in, which team (a label, D60). A row opens the person in a drawer where an owner or admin edits
 * their details, moves their role, grants a permission, stands them down, resets their
 * password or removes them — every one of those refused on the server for anyone without
 * the key, whatever this page draws. **Sign-in log** is everyone's attempts, newest first,
 * with the failed ones one click away.
 *
 * There is no invitation email: this is a loopback desktop tool with no mail transport. An
 * owner creates the person with a temporary password and hands it over; the person is made
 * to choose their own the first time they sign in.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { api } from "../../api/client";
import type { PermissionInfo, User, UserRole } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, Pagination, type Column } from "../../components/table";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  Checkbox,
  ConfirmDialog,
  CopyValue,
  Drawer,
  EmptyState,
  Field,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  Row,
  SearchInput,
  SecretInput,
  Segmented,
  SkeletonText,
  Stat,
  Tabs,
  cx,
  inputClass,
  problemOf,
  selectClass,
  useTicker,
} from "../../components/ui";
import { Avatar } from "../account/Avatar";
import { LoginEventsTable, REASON_LABEL } from "../account/LoginEventsTable";
import { ROLE_LABEL, ROLE_TONE, useCan } from "../account/session";
import { Tooltip } from "../../components/tooltip";

type Tab = "people" | "log";
const PAGE_SIZE = 50;

const ROLES: UserRole[] = ["owner", "admin", "member"];

export function UsersPage() {
  useTicker(30_000);
  const [params, setParams] = useSearchParams();
  const tab: Tab = params.get("tab") === "log" ? "log" : "people";
  const setTab = (next: Tab) => {
    const search = new URLSearchParams(params);
    search.set("tab", next);
    setParams(search, { replace: true });
  };
  const { can } = useCan();
  const [creating, setCreating] = useState(false);

  return (
    <Page>
      <PageHeader
        title="Users"
        actions={
          can("users.manage") && tab === "people" ? (
            <Button variant="primary" onClick={() => setCreating(true)}>
              <Icon.AddPerson size={12} {...ICON} />
              Add person
            </Button>
          ) : undefined
        }
      />
      <PageFill>
        <Panel fill bodyClassName="p-0">
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { value: "people", label: "People", icon: <Icon.People size={12} {...ICON} /> },
              ...(can("audit.read")
                ? [{ value: "log" as Tab, label: "Sign-in log", icon: <Icon.SignIn size={12} {...ICON} /> }]
                : []),
            ]}
          />
          <div className="scroll-area min-h-0 flex-1 p-3">
            {tab === "people" ? <PeopleTab /> : <SignInLogTab />}
          </div>
        </Panel>
      </PageFill>
      {creating && <CreateUserDialog onClose={() => setCreating(false)} />}
    </Page>
  );
}

/* ====================================================================== people */

function PeopleTab() {
  const { can, user: me } = useCan();
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState<number | null>(null);

  const query = { q: q.trim() || undefined, role: role || undefined, status: status || undefined, page, page_size: PAGE_SIZE };
  const users = useQuery({
    queryKey: ["users", query],
    queryFn: () => api.users(query),
    placeholderData: (previous) => previous,
  });
  const rows = users.data?.items ?? [];
  const total = users.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const columns: Column<User>[] = [
    {
      key: "person",
      header: "Person",
      width: "220px",
      grow: true,
      value: (row) => `${row.username} ${row.full_name}`,
      render: (row) => (
        <span className="flex items-center gap-2.5">
          <Avatar user={row} src={api.userAvatarUrl(row.id, row.avatar_at)} size={26} />
          <span className="min-w-0">
            <span className="block truncate leading-tight text-ink">
              {row.username}
              {me?.id === row.id && <span className="ml-1.5 text-xs text-faint">(you)</span>}
            </span>
            <span className="block truncate text-xs leading-tight text-faint">{row.full_name || row.email}</span>
          </span>
        </span>
      ),
    },
    {
      key: "email",
      header: "Email",
      width: "200px",
      value: (row) => row.email,
      render: (row) => <span className="truncate text-muted">{row.email}</span>,
      hideBelow: "lg",
    },
    {
      key: "role",
      header: "Role",
      width: "96px",
      value: (row) => row.role,
      render: (row) => <Pill value={ROLE_LABEL[row.role]} kind="plain" tone={ROLE_TONE[row.role]} />,
    },
    {
      key: "status",
      header: "Status",
      width: "120px",
      value: (row) => (!row.active ? "inactive" : row.locked_until ? "locked" : "active"),
      render: (row) =>
        !row.active ? (
          <Pill value="Deactivated" kind="plain" tone="bad" dot />
        ) : row.locked_until ? (
          <Pill value="Locked out" kind="plain" tone="warn" dot title={`until ${new Date(row.locked_until).toLocaleTimeString()}`} />
        ) : row.must_change_password ? (
          <Pill value="Temp password" kind="plain" tone="warn" dot />
        ) : (
          <Pill value="Active" kind="plain" tone="good" dot />
        ),
    },
    {
      key: "twofa",
      header: "2FA",
      width: "60px",
      align: "center",
      value: (row) => (row.twofa_enrolled ? "on" : "off"),
      render: (row) =>
        row.twofa_enrolled ? (
          <Icon.Secure size={14} {...ICON} className="inline text-good" aria-label="Two-factor on" />
        ) : (
          <span className="text-faint">—</span>
        ),
      hideBelow: "md",
    },
    {
      key: "last",
      header: "Last sign-in",
      width: "120px",
      sortable: true,
      value: (row) => row.last_login_at ?? "",
      render: (row) =>
        row.last_login_at ? (
          <span className="text-muted">
            <RelativeTime value={row.last_login_at} />
          </span>
        ) : (
          <span className="text-faint">never</span>
        ),
    },
    {
      key: "logins",
      header: "Sign-ins",
      width: "80px",
      align: "right",
      sortable: true,
      value: (row) => row.login_count,
      render: (row) => (
        <span className="font-mono tabular-nums text-muted">
          {row.login_count}
          {row.failed_login_count > 0 && (
            <Tooltip tip="failed attempts">
              <span className="ml-1 text-bad">
                / {row.failed_login_count}
              </span>
            </Tooltip>
          )}
        </span>
      ),
      hideBelow: "xl",
    },
    {
      key: "team",
      header: "Team",
      title: "A label and nothing more — it carries no permission (D60).",
      width: "150px",
      value: (row) => row.team,
      render: (row) =>
        row.team ? (
          <span className="truncate text-muted">{row.team}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
      hideBelow: "xl",
    },
  ];

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <SearchInput
          className="w-60"
          value={q}
          onChange={(value) => {
            setQ(value);
            setPage(1);
          }}
          placeholder="Name, username, email or phone"
        />
        <Segmented
          ariaLabel="Role"
          value={role}
          onChange={(value) => {
            setRole(value);
            setPage(1);
          }}
          options={[
            { value: "", label: "Every role" },
            ...ROLES.map((value) => ({ value, label: ROLE_LABEL[value] })),
          ]}
        />
        <Segmented
          ariaLabel="Status"
          value={status}
          onChange={(value) => {
            setStatus(value);
            setPage(1);
          }}
          options={[
            { value: "", label: "Any status" },
            { value: "active", label: "Active" },
            { value: "inactive", label: "Deactivated" },
          ]}
        />
        <span className="ml-auto text-xs text-faint">
          {total} {total === 1 ? "person" : "people"}
        </span>
      </div>
      <Panel fill bodyClassName="p-0">
        <DataTable
          id="users"
          rows={rows}
          columns={columns}
          getKey={(row) => row.id}
          loading={users.isLoading}
          error={users.error}
          onRetry={() => users.refetch()}
          searchable={false}
          onRowClick={(row) => setOpenId(row.id)}
          activeKey={openId}
          rowTone={(row) => (!row.active ? "bad" : row.locked_until ? "warn" : undefined)}
          dense
          empty={
            <EmptyState
              title={q ? "Nobody matches that" : "No people yet"}
              hint={q ? "Try a shorter term." : "Add a person and they can sign in as themselves."}
              icon={<Icon.People size={16} {...ICON} />}
            />
          }
          footer={
            <Pagination page={page} pages={pages} total={total} pageSize={PAGE_SIZE} onPage={setPage} unit="person" units="people" />
          }
        />
      </Panel>
      {openId !== null && (
        <UserDrawer userId={openId} canManage={can} onClose={() => setOpenId(null)} />
      )}
    </div>
  );
}

/* ================================================================= the drawer */

function UserDrawer({
  userId,
  canManage,
  onClose,
}: {
  userId: number;
  canManage: (key: string) => boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { user: me } = useCan();
  const user = useQuery({ queryKey: ["users", "one", userId], queryFn: () => api.user(userId) });
  const permissions = useQuery({ queryKey: ["permissions"], queryFn: api.permissions });
  const [confirm, setConfirm] = useState<null | "deactivate" | "delete" | "reset">(null);
  const [temporary, setTemporary] = useState<string | null>(null);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["users"] });
  };
  const fail = (title: string) => (error: unknown) => toast.error(title, problemOf(error)?.detail);

  const save = useMutation({
    mutationFn: (patch: Parameters<typeof api.updateUser>[1]) => api.updateUser(userId, patch),
    onSuccess: () => {
      toast.success("Saved");
      refresh();
    },
    onError: fail("That did not save"),
  });
  const deactivate = useMutation({
    mutationFn: () => api.deactivateUser(userId),
    onSuccess: () => {
      setConfirm(null);
      toast.success("Deactivated", "Their sessions ended now, not at their next sign-in.");
      refresh();
    },
    onError: fail("Could not deactivate"),
  });
  const activate = useMutation({
    mutationFn: () => api.activateUser(userId),
    onSuccess: () => {
      toast.success("Reactivated");
      refresh();
    },
    onError: fail("Could not reactivate"),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteUser(userId),
    onSuccess: () => {
      setConfirm(null);
      toast.success("Removed", "The record stays in the log; the name and address are free again.");
      refresh();
      onClose();
    },
    onError: fail("Could not remove them"),
  });
  const reset = useMutation({
    mutationFn: () => api.resetUserPassword(userId),
    onSuccess: (result) => {
      setConfirm(null);
      setTemporary(result.temporary_password);
      refresh();
    },
    onError: fail("Could not reset the password"),
  });

  const row = user.data;
  const isSelf = me?.id === userId;
  const targetRank = row?.role ?? "member";
  const mayTouch =
    !!row &&
    !isSelf &&
    (targetRank === "owner"
      ? me?.role === "owner" || me === null
      : targetRank === "admin"
        ? canManage("users.manage_admins")
        : canManage("users.manage"));

  return (
    <Drawer
      title={row ? row.username : "Person"}
      subtitle={row ? row.full_name || row.email : undefined}
      icon={<Icon.Account size={16} {...ICON} />}
      onClose={onClose}
      width="max-w-2xl"
    >
      {user.isLoading || !row ? (
        <SkeletonText lines={8} />
      ) : (
        <div className="space-y-4">
          {isSelf && (
            <Callout tone="info" compact>
              This is you. Your own details and password are changed on <strong>My account</strong>; your
              role and standing are only ever changed by another owner.
            </Callout>
          )}
          {!mayTouch && !isSelf && (
            <Callout tone="neutral" compact>
              You can read this person but not change them:{" "}
              {targetRank === "owner" ? "only an owner may edit an owner." : "only an owner may edit an admin."}
            </Callout>
          )}

          <div className="flex items-center gap-3">
            <Avatar user={row} src={api.userAvatarUrl(row.id, row.avatar_at)} size={48} />
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-base font-semibold text-ink">
                {row.full_name || row.username}
                <Pill value={ROLE_LABEL[row.role]} kind="plain" tone={ROLE_TONE[row.role]} />
                {!row.active ? (
                  <Pill value="Deactivated" kind="plain" tone="bad" dot />
                ) : row.locked_until ? (
                  <Pill value="Locked out" kind="plain" tone="warn" dot />
                ) : (
                  <Pill value="Active" kind="plain" tone="good" dot />
                )}
                {row.must_change_password && <Pill value="temporary password" kind="plain" tone="warn" size="sm" />}
              </p>
              <p className="text-sm text-muted">
                {row.email} {row.phone && <span className="font-mono">· {row.phone}</span>}
              </p>
            </div>
          </div>

          <DetailsForm user={row} disabled={!mayTouch} saving={save.isPending} onSave={(patch) => save.mutate(patch)} />

          <RoleAndGrants
            user={row}
            permissions={permissions.data ?? []}
            canManage={canManage}
            disabled={!mayTouch}
            saving={save.isPending}
            onSave={(patch) => save.mutate(patch)}
            actorIsOwner={me?.role === "owner" || me === null}
          />

          <Panel title="Sign-ins" icon={<Icon.SignIn size={13} {...ICON} />}>
            <Row label="Successful">
              <span className="font-mono tabular-nums">{row.login_count}</span>
            </Row>
            <Row label="Failed attempts">
              <span className={cx("font-mono tabular-nums", row.failed_login_count > 0 && "text-warn")}>
                {row.failed_login_count}
              </span>
            </Row>
            <Row label="First sign-in">{row.first_login_at ? <RelativeTime value={row.first_login_at} /> : "never"}</Row>
            <Row label="Last sign-in">
              {row.last_login_at ? (
                <>
                  <RelativeTime value={row.last_login_at} />
                  {row.last_login_ip && <span className="ml-1 font-mono text-xs text-faint">from {row.last_login_ip}</span>}
                </>
              ) : (
                "never"
              )}
            </Row>
            <Row label="Last failed">{row.last_failed_at ? <RelativeTime value={row.last_failed_at} /> : "—"}</Row>
            <Row label="Account created">
              <RelativeTime value={row.created_at} />
            </Row>
            <Row label="Two-factor">{row.twofa_enrolled ? "on" : "off"}</Row>
            {canManage("audit.read") && <PersonHistory userId={row.id} />}
          </Panel>

          {mayTouch && (
            <Panel title="Standing" icon={<Icon.Role size={13} {...ICON} />}>
              <div className="flex flex-wrap gap-2">
                {row.active ? (
                  <Button onClick={() => setConfirm("deactivate")}>
                    <Icon.RemovePerson size={12} {...ICON} />
                    Deactivate
                  </Button>
                ) : (
                  <Button onClick={() => activate.mutate()} loading={activate.isPending}>
                    <Icon.ActivatePerson size={12} {...ICON} />
                    Reactivate
                  </Button>
                )}
                <Button onClick={() => setConfirm("reset")}>
                  <Icon.Password size={12} {...ICON} />
                  Reset password
                </Button>
                <Button variant="danger" onClick={() => setConfirm("delete")}>
                  <Icon.Trash size={12} {...ICON} />
                  Remove
                </Button>
              </div>
              <p className="mt-2.5 text-xs leading-relaxed text-muted">
                Deactivating ends their sessions at once and keeps everything. A reset issues a
                temporary password, shown to you once, that they must change on their first sign-in.
                Removing frees their name and address; the record of what they did stays.
              </p>
            </Panel>
          )}
        </div>
      )}

      {confirm === "deactivate" && row && (
        <ConfirmDialog
          title={`Deactivate ${row.username}?`}
          body="They are signed out now and cannot sign in until reactivated. Nothing is deleted."
          confirmLabel="Deactivate"
          loading={deactivate.isPending}
          onConfirm={() => deactivate.mutate()}
          onCancel={() => setConfirm(null)}
        />
      )}
      {confirm === "reset" && row && (
        <ConfirmDialog
          title={`Reset ${row.username}'s password?`}
          body="A temporary password is shown to you once. Their current sessions end, and they must choose their own password when they next sign in."
          confirmLabel="Reset"
          loading={reset.isPending}
          onConfirm={() => reset.mutate()}
          onCancel={() => setConfirm(null)}
        />
      )}
      {confirm === "delete" && row && (
        <ConfirmDialog
          title={`Remove ${row.username}?`}
          tone="danger"
          phrase={row.username}
          body="They are signed out and can no longer sign in. Their name and email are freed for someone else; the audit trail and sign-in history keep their record."
          confirmLabel="Remove"
          loading={remove.isPending}
          onConfirm={() => remove.mutate()}
          onCancel={() => setConfirm(null)}
        />
      )}
      {temporary && row && (
        <Modal
          width="sm"
          title="Temporary password"
          icon={<Icon.Password size={16} {...ICON} />}
          onClose={() => setTemporary(null)}
          footer={<Button variant="primary" onClick={() => setTemporary(null)}>Done</Button>}
        >
          <p className="text-base leading-relaxed text-ink">
            Hand this to <strong>{row.username}</strong>. It is shown once and written nowhere; they
            will be asked to choose their own password the moment they sign in with it.
          </p>
          <div className="mt-3 rounded-[7px] border border-line bg-sunken px-3 py-2.5 font-mono text-lg tracking-[0.08em] text-ink">
            <CopyValue value={temporary} />
          </div>
        </Modal>
      )}
    </Drawer>
  );
}

function DetailsForm({
  user,
  disabled,
  saving,
  onSave,
}: {
  user: User;
  disabled: boolean;
  saving: boolean;
  onSave: (patch: { username?: string; email?: string; phone?: string; full_name?: string }) => void;
}) {
  const [form, setForm] = useState({
    full_name: user.full_name,
    username: user.username,
    email: user.email,
    phone: user.phone,
    team: user.team,
  });
  const dirty =
    form.full_name !== user.full_name ||
    form.username !== user.username ||
    form.email !== user.email ||
    form.phone !== user.phone ||
    form.team !== user.team;
  return (
    <Panel title="Details" icon={<Icon.Badge size={13} {...ICON} />}>
      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (dirty && !disabled) onSave(form);
        }}
      >
        <Field label="Full name">
          <input className={inputClass} disabled={disabled} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
        </Field>
        <Field label="Username">
          <input className={cx(inputClass, "font-mono")} disabled={disabled} value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
        </Field>
        <Field label="Email">
          <input className={inputClass} type="email" disabled={disabled} value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
        </Field>
        <Field label="Phone">
          <input className={cx(inputClass, "font-mono")} disabled={disabled} value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
        </Field>
        <Field label="Team" hint="A label — night shift, Dhaka office. It carries no permission.">
          <input className={inputClass} disabled={disabled} value={form.team} maxLength={60} onChange={(e) => setForm({ ...form, team: e.target.value })} />
        </Field>
        {!disabled && (
          <div className="sm:col-span-2">
            <Button variant="primary" type="submit" disabled={!dirty} loading={saving}>
              Save details
            </Button>
          </div>
        )}
      </form>
    </Panel>
  );
}

function RoleAndGrants({
  user,
  permissions,
  canManage,
  disabled,
  saving,
  onSave,
  actorIsOwner,
}: {
  user: User;
  permissions: PermissionInfo[];
  canManage: (key: string) => boolean;
  disabled: boolean;
  saving: boolean;
  onSave: (patch: { role?: UserRole; extra_permissions?: string[] }) => void;
  actorIsOwner: boolean;
}) {
  const [role, setRole] = useState<UserRole>(user.role);
  const [grants, setGrants] = useState<string[]>(user.extra_permissions);
  const canGrant = canManage("permissions.manage") && !disabled;
  const roleOptions = ROLES.filter((value) =>
    value === "owner" ? actorIsOwner : value === "admin" ? canManage("users.manage_admins") : canManage("users.manage"),
  );
  const roleDirty = role !== user.role;
  const grantsDirty = grants.slice().sort().join() !== user.extra_permissions.slice().sort().join();
  const grantable = permissions.filter((p) => !p.owner_only);

  return (
    <Panel title="Role and permissions" icon={<Icon.Role size={13} {...ICON} />}>
      <div className="grid gap-3 sm:grid-cols-[180px_minmax(0,1fr)]">
        <Field label="Role" hint="What the role carries is fixed; grants add to it.">
          <select
            className={selectClass}
            disabled={disabled || roleOptions.length === 0}
            value={role}
            onChange={(event) => setRole(event.target.value as UserRole)}
          >
            {ROLES.map((value) => (
              <option key={value} value={value} disabled={!roleOptions.includes(value) && value !== user.role}>
                {ROLE_LABEL[value]}
              </option>
            ))}
          </select>
        </Field>
        <div>
          <p className="mb-1 text-sm font-medium text-muted">Extra permissions</p>
          {role === "owner" ? (
            <p className="text-sm text-muted">An owner holds every permission; there is nothing to add.</p>
          ) : (
            <div className="grid gap-1.5 sm:grid-cols-2">
              {grantable.map((permission) => {
                const byRole = permission.roles.includes(role);
                const checked = byRole || grants.includes(permission.key);
                return (
                  <Checkbox
                    key={permission.key}
                    checked={checked}
                    onChange={(next) =>
                      setGrants(next ? [...grants, permission.key] : grants.filter((key) => key !== permission.key))
                    }
                    label={
                      <Tooltip tip={permission.description}>
                        <span className={byRole ? "text-faint" : undefined}>
                          {permission.label}
                          {byRole && <span className="ml-1 text-2xs">· by role</span>}
                        </span>
                      </Tooltip>
                    }
                  />
                );
              })}
            </div>
          )}
          {!canGrant && !disabled && (
            <p className="mt-1.5 text-xs text-faint">Only an owner grants permissions beyond a role.</p>
          )}
        </div>
      </div>
      {!disabled && (roleDirty || (grantsDirty && canGrant)) && (
        <div className="mt-3 flex gap-2">
          <Button
            variant="primary"
            loading={saving}
            onClick={() =>
              onSave({
                ...(roleDirty ? { role } : {}),
                ...(grantsDirty && canGrant ? { extra_permissions: grants.filter((key) => grantable.some((p) => p.key === key)) } : {}),
              })
            }
          >
            Apply
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              setRole(user.role);
              setGrants(user.extra_permissions);
            }}
          >
            Discard
          </Button>
        </div>
      )}
    </Panel>
  );
}

function PersonHistory({ userId }: { userId: number }) {
  const [open, setOpen] = useState(false);
  const history = useQuery({
    queryKey: ["users", "history", userId],
    queryFn: () => api.userLoginHistory(userId, { page: 1, page_size: 10 }),
    enabled: open,
  });
  return (
    <div className="mt-2.5">
      <Button size="sm" variant="ghost" onClick={() => setOpen((value) => !value)}>
        <Icon.History size={11} {...ICON} />
        {open ? "Hide recent attempts" : "Show recent attempts"}
      </Button>
      {open && (
        <div className="mt-2 overflow-hidden rounded-[7px] border border-line">
          <LoginEventsTable
            id={`user-${userId}-history`}
            rows={history.data?.items ?? []}
            loading={history.isLoading}
            error={history.error}
            onRetry={() => history.refetch()}
            empty="No attempts on record"
          />
        </div>
      )}
    </div>
  );
}

/* ================================================================== creating */

function CreateUserDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { can, user: me } = useCan();
  const [form, setForm] = useState({
    username: "",
    full_name: "",
    email: "",
    phone: "",
    team: "",
    password: "",
    role: "member" as UserRole,
    must_change_password: true,
  });
  const roleOptions = ROLES.filter((value) =>
    value === "owner" ? me?.role === "owner" || me === null : value === "admin" ? can("users.manage_admins") : true,
  );
  const create = useMutation({
    mutationFn: () => api.createUser(form),
    onSuccess: (created) => {
      toast.success(`${created.username} can sign in`, form.must_change_password ? "They will be asked to choose their own password first." : undefined);
      queryClient.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
    onError: (error) => toast.error("Not created", problemOf(error)?.detail),
  });
  const ready = form.username.length >= 3 && form.email.includes("@") && form.password.length >= 10;

  return (
    <Modal
      title="Add a person"
      icon={<Icon.AddPerson size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={create.isPending} disabled={!ready} onClick={() => create.mutate()}>
            Create
          </Button>
        </>
      }
    >
      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) create.mutate();
        }}
      >
        <Field label="Username" hint="3–32 characters; they sign in with it.">
          <input autoFocus className={cx(inputClass, "font-mono")} value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
        </Field>
        <Field label="Full name">
          <input className={inputClass} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
        </Field>
        <Field label="Email" hint="Also signs them in.">
          <input className={inputClass} type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
        </Field>
        <Field label="Phone" hint="Optional. With the country code.">
          <input className={cx(inputClass, "font-mono")} value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
        </Field>
        <Field label="Team" hint="Optional. A label, not a permission.">
          <input className={inputClass} value={form.team} maxLength={60} onChange={(e) => setForm({ ...form, team: e.target.value })} />
        </Field>
        <Field label="Role">
          <select className={selectClass} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as UserRole })}>
            {roleOptions.map((value) => (
              <option key={value} value={value}>
                {ROLE_LABEL[value]}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Password" hint="At least 10 characters with a letter and a digit. Hand it to them.">
          <SecretInput
            defaultShown
            autoComplete="off"
            value={form.password}
            onChange={(password) => setForm({ ...form, password })}
          />
        </Field>
        <div className="sm:col-span-2">
          <Checkbox
            checked={form.must_change_password}
            onChange={(next) => setForm({ ...form, must_change_password: next })}
            label="Ask them to choose their own password at their first sign-in"
            description="On by default: a password somebody else typed is a temporary one."
          />
        </div>
      </form>
      <p className="mt-3 text-xs leading-relaxed text-muted">
        There is no invitation email — this app has no mail transport. Tell them their username
        and this password yourself.
      </p>
    </Modal>
  );
}

/* =================================================================== the log */

function SignInLogTab() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const params = { status: status || undefined, q: q.trim() || undefined, page, page_size: PAGE_SIZE };
  const events = useQuery({
    queryKey: ["login-history", params],
    queryFn: () => api.loginHistory(params),
    placeholderData: (previous) => previous,
    refetchInterval: 30_000,
  });
  const overview = useQuery({ queryKey: ["login-overview"], queryFn: api.loginOverview, refetchInterval: 60_000 });
  const rows = events.data?.items ?? [];
  const total = events.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const o = overview.data;

  const tiles = useMemo(
    () => [
      { label: "Signed in · 24h", value: o?.success_24h ?? 0, tone: "good" as const, sub: `${o?.success_7d ?? 0} in 7 days` },
      { label: "Failed · 24h", value: o?.failed_24h ?? 0, tone: (o?.failed_24h ?? 0) > 0 ? ("warn" as const) : ("neutral" as const), sub: `${o?.failed_7d ?? 0} in 7 days` },
      { label: "Locked out · 24h", value: o?.locked_24h ?? 0, tone: (o?.locked_24h ?? 0) > 0 ? ("bad" as const) : ("neutral" as const), sub: `${o?.locked_7d ?? 0} in 7 days` },
      { label: "Unknown names · 7d", value: o?.unknown_names_7d ?? 0, tone: (o?.unknown_names_7d ?? 0) > 0 ? ("warn" as const) : ("neutral" as const), sub: `${o?.people_signed_in_7d ?? 0} people signed in` },
    ],
    [o],
  );

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {tiles.map((tile) => (
          <Stat key={tile.label} label={tile.label} value={tile.value} tone={tile.tone} sub={tile.sub} loading={overview.isLoading} />
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <SearchInput
          className="w-60"
          value={q}
          onChange={(value) => {
            setQ(value);
            setPage(1);
          }}
          placeholder="Name, email, IP or browser"
        />
        <Segmented
          ariaLabel="Result"
          value={status}
          onChange={(value) => {
            setStatus(value);
            setPage(1);
          }}
          options={[
            { value: "", label: "Everything" },
            { value: "success", label: "Signed in" },
            { value: "failed", label: "Failed" },
            { value: "locked", label: "Locked out" },
          ]}
        />
        <span className="ml-auto text-xs text-faint">
          {Object.keys(REASON_LABEL).length} kinds of failure are told apart · nothing typed into a password box is ever kept
        </span>
      </div>
      <Panel fill bodyClassName="p-0">
        <LoginEventsTable
          id="login-history"
          rows={rows}
          loading={events.isLoading}
          error={events.error}
          onRetry={() => events.refetch()}
          showPerson
          slStart={(page - 1) * PAGE_SIZE}
          empty={q || status ? "Nothing matches that" : "No sign-ins yet"}
          footer={<Pagination page={page} pages={pages} total={total} pageSize={PAGE_SIZE} onPage={setPage} unit="attempt" />}
        />
      </Panel>
    </div>
  );
}
