/**
 * Sign-in attempts as a table: the person's own on their account page, everyone's on the
 * Users page. One component, so the two cannot describe the same row differently.
 */

import type { ReactNode } from "react";

import type { LoginEvent, LoginStatus } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { DataTable, type Column } from "../../components/table";
import { EmptyState, Pill, RelativeTime, type Tone } from "../../components/ui";
import { momentLabel } from "../../components/format";
import { Tooltip } from "../../components/tooltip";

export const STATUS_TONE: Record<LoginStatus, Tone> = {
  success: "good",
  failed: "bad",
  locked: "warn",
};

export const STATUS_LABEL: Record<LoginStatus, string> = {
  success: "Signed in",
  failed: "Failed",
  locked: "Locked out",
};

/** Why an attempt failed, in words. Coarse on purpose — the person typing was told less. */
export const REASON_LABEL: Record<string, string> = {
  bad_password: "wrong password",
  unknown_user: "no such person",
  inactive: "account deactivated",
  twofa_failed: "wrong code",
  rate_limited: "too many attempts",
  vault_locked: "vault was locked",
  bad_passphrase: "wrong recovery key or previous password",
};

export const LOGOUT_LABEL: Record<string, string> = {
  logout: "signed out",
  expired: "expired",
  revoked: "revoked",
  vault_locked: "vault locked",
  password_changed: "password changed",
  screen_pin_exhausted: "five wrong PINs",
  password_tries_exhausted: "too many wrong passwords",
};

export function deviceOf(row: { browser: string; os: string; device: string }): string {
  const parts = [row.browser, row.os].filter(Boolean);
  if (parts.length === 2) return `${parts[0]} on ${parts[1]}`;
  return parts[0] || (row.device === "bot" ? "automated client" : "");
}

export function LoginEventsTable({
  id,
  rows,
  loading,
  error,
  onRetry,
  showPerson = false,
  footer,
  slStart,
  empty,
}: {
  id: string;
  rows: LoginEvent[];
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  /** Draw the person column — the Users page wants it, the account page does not. */
  showPerson?: boolean;
  footer?: ReactNode;
  slStart?: number;
  empty?: string;
}) {
  const columns: Column<LoginEvent>[] = [
    {
      key: "at",
      header: "When",
      width: "112px",
      value: (row) => row.at,
      render: (row) => (
        <Tooltip tip={momentLabel(row.at)}>
          <span className="text-muted">
            <RelativeTime value={row.at} />
          </span>
        </Tooltip>
      ),
    },
    ...(showPerson
      ? [
          {
            key: "person",
            header: "Person",
            width: "150px",
            filter: "text",
            value: (row: LoginEvent) => row.username || row.identifier,
            render: (row: LoginEvent) =>
              row.username ? (
                <span className="text-ink">{row.username}</span>
              ) : (
                <Tooltip tip="matched nobody">
                  <span className="font-mono text-sm text-faint">
                    {row.identifier}
                  </span>
                </Tooltip>
              ),
          } satisfies Column<LoginEvent>,
        ]
      : []),
    {
      key: "status",
      header: "Result",
      width: "112px",
      filter: "select",
      value: (row) => row.status,
      render: (row) => (
        <Pill value={STATUS_LABEL[row.status] ?? row.status} kind="plain" tone={STATUS_TONE[row.status]} dot />
      ),
    },
    {
      key: "reason",
      header: "Reason",
      width: "150px",
      value: (row) => row.reason ?? "",
      render: (row) =>
        row.reason ? (
          <span className="text-muted">{REASON_LABEL[row.reason] ?? row.reason}</span>
        ) : (
          <span className="text-faint">—</span>
        ),
    },
    {
      key: "ip",
      header: "IP address",
      width: "130px",
      filter: "text",
      value: (row) => row.ip,
      render: (row) => <span className="font-mono text-sm">{row.ip || "—"}</span>,
    },
    {
      key: "device",
      header: "Device",
      width: "180px",
      grow: true,
      value: (row) => deviceOf(row),
      render: (row) => {
        const label = deviceOf(row);
        const Glyph =
          row.device === "mobile"
            ? Icon.Mobile
            : row.device === "tablet"
              ? Icon.TabletDevice
              : row.device === "desktop"
                ? Icon.Desktop
                : Icon.Devices;
        return (
          <Tooltip tip={row.user_agent || undefined}>
            <span className="flex items-center gap-1.5 text-muted">
              <Glyph size={13} {...ICON} className="shrink-0 text-faint" />
              <span className="truncate">{label || <span className="text-faint">unknown</span>}</span>
            </span>
          </Tooltip>
        );
      },
    },
    {
      key: "logout",
      header: "Ended",
      width: "130px",
      value: (row) => row.logout_at ?? "",
      render: (row) =>
        row.status !== "success" ? (
          <span className="text-faint">—</span>
        ) : row.logout_at ? (
          <span className="text-muted">
            <RelativeTime value={row.logout_at} />
            {row.logout_reason && (
              <span className="ml-1 text-faint">· {LOGOUT_LABEL[row.logout_reason] ?? row.logout_reason}</span>
            )}
          </span>
        ) : (
          <Pill value="live" kind="plain" tone="accent" size="sm" />
        ),
    },
  ];

  return (
    <DataTable
      id={id}
      rows={rows}
      columns={columns}
      getKey={(row) => row.id}
      loading={loading}
      error={error}
      onRetry={onRetry}
      searchable={false}
      dense
      slStart={slStart}
      rowTone={(row) => (row.status === "failed" ? "bad" : row.status === "locked" ? "warn" : undefined)}
      empty={
        <EmptyState
          title={empty ?? "No sign-ins yet"}
          hint="Every attempt lands here the moment it happens, whatever comes of it."
          icon={<Icon.SignIn size={16} {...ICON} />}
          compact
        />
      }
      footer={footer}
    />
  );
}
