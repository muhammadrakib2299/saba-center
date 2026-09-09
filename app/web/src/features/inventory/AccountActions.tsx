/**
 * The Actions tab — the four things an operator does to one account, in one place.
 *
 * The same four the registrator's console has per account, in its order and its words:
 *
 *   Change proxy · Sign out other devices        reversible, and neither touches a sale
 *   Clear all data · Sign out                    both destructive, and NOT the same thing
 *
 * The warning between the pairs is that console's own, kept because it is earned: the two bottom
 * buttons sit one click apart and read alike, and only one of them ends this app's hold on the
 * number. *Clear all data* wipes what the account has **at Telegram** and keeps it signed in —
 * inventory maintenance, and the number is as sellable afterwards as before. *Sign out* is the
 * sale.
 *
 * And that is where this deliberately diverges. There, *Sign out* is a bare `log_out` that files
 * the pair under `sold` with no price, no buyer and no record beyond a folder name. Here a
 * credential is destroyed by exactly one thing — settlement, for an account named in a
 * confirmation token, after the sale row is written (**B7**, **I3**, WORKFLOWS §6) — so this
 * button opens the hand-sale, which is this app's version of the same three steps: copy the
 * number, read the login code, record what the buyer paid. The button is where an operator who
 * works in both tools expects it; what it starts is a sale rather than a deletion.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type AccountDetail, type AccountSummary, type ExitKind } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  ConfirmDialog,
  Field,
  RelativeTime,
  cx,
  dayLabel,
  inputClass,
  problemOf,
  selectClass,
  timeLabel,
} from "../../components/ui";

export function ActionsTab({
  account,
  phone,
  onSell,
  Section,
  Row,
}: {
  account: AccountDetail;
  phone: string;
  onSell?: (account: AccountSummary) => void;
  /** The drawer's own two layout atoms, passed in rather than duplicated: every other section
   *  in that panel is drawn with them, and a tab that invented its own spacing would read as a
   *  different screen. */
  Section: (props: {
    title: string;
    icon?: React.ReactNode;
    children: React.ReactNode;
  }) => React.ReactElement;
  Row: (props: { label: string; children: React.ReactNode }) => React.ReactElement;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [exitOpen, setExitOpen] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [clearingExit, setClearingExit] = useState(false);

  const sold = account.availability === "sold";
  const offered = account.availability === "offered";
  const others = account.other_sessions ?? 0;

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["accounts"] });
    ["account", "account-readiness", "account-files"].forEach((key) =>
      queryClient.invalidateQueries({ queryKey: [key, phone] }),
    );
    queryClient.invalidateQueries({ queryKey: ["account-stats"] });
  };

  const endSessions = useMutation({
    mutationFn: () => api.endOtherSessions(phone),
    onSuccess: () => {
      invalidate();
      toast.success("Signing the other devices out", "The list is re-read when it is done.");
    },
    onError: (error) => toast.error("Couldn't queue it", problemOf(error)?.detail),
  });

  const clearExit = useMutation({
    mutationFn: () => api.clearAccountExit(phone),
    onSuccess: (result) => {
      invalidate();
      toast.info("Exit cleared", result.detail);
    },
    onError: (error) => toast.error("Couldn't clear the exit", problemOf(error)?.detail),
  });

  return (
    <div className="space-y-5">
      {/* ---- reversible, and neither touches a sale ------------------------ */}
      <Section title="The exit it dials through" icon={<Icon.Refresh size={13} {...ICON} />}>
        <Row label="Now">
          {account.proxy ? (
            <span>
              <span className="font-mono text-[11.5px]">
                {account.proxy.kind} {account.proxy.host}:{account.proxy.port}
              </span>
              {account.proxy.has_credentials && (
                <span className="ml-2 text-[11px] text-faint">with credentials</span>
              )}
              <span className="ml-2 text-[11px] text-faint">· {account.proxy.health}</span>
            </span>
          ) : (
            <span className="text-warn">
              none — this account would be dialled from this machine&apos;s own address
            </span>
          )}
        </Row>
        <div className="mt-2 flex flex-wrap gap-2">
          <Button size="sm" onClick={() => setExitOpen(true)} disabled={sold}>
            <Icon.Refresh size={12} {...ICON} />
            Change proxy
          </Button>
          {account.proxy && (
            <Button size="sm" onClick={() => setClearingExit(true)} disabled={sold}>
              Clear it
            </Button>
          )}
        </div>
        <p className="mt-1.5 text-[11.5px] text-faint">
          A line the provider published — <span className="font-mono">host:port</span> or{" "}
          <span className="font-mono">host:port:user:pass</span>. Saving it queues a verification,
          because a proved sign-in is the only thing that says an exit works for this account.
        </p>
      </Section>

      <Section title="Other devices" icon={<Icon.Users size={13} {...ICON} />}>
        <Row label="At the last check">
          {account.other_sessions === null ? (
            <span className="text-faint">not checked — verify to find out</span>
          ) : others === 0 ? (
            "none"
          ) : (
            <span className="text-warn">{others} signed in besides ours</span>
          )}
        </Row>
        <div className="mt-2">
          <Button
            size="sm"
            onClick={() => endSessions.mutate()}
            loading={endSessions.isPending}
            disabled={sold || !others || !!account.sessions_endable_at}
            title={
              account.sessions_endable_at
                ? `Telegram lets this session do it from ${dayLabel(account.sessions_endable_at)} ${timeLabel(account.sessions_endable_at)}`
                : "Every other device signed into this account is logged out. Ours keeps working."
            }
          >
            <Icon.LogOut size={12} {...ICON} />
            Sign out other devices
          </Button>
        </div>
        <p className="mt-1.5 text-[11.5px] text-faint">
          It is the session we do <em>not</em> own that stops a buyer paying, and it is done
          before the hand-over rather than after — after a sale the buyer&apos;s own login is one
          of the &ldquo;others&rdquo; (D57). Telegram refuses the reset for a day after signup.
        </p>
      </Section>

      {/* ---- the two that are not the same thing --------------------------- */}
      <Callout tone="warn">
        <span className="font-medium">The two below are not the same thing.</span>{" "}
        <em>Clear all data</em> wipes what the account has at Telegram and{" "}
        <em>keeps it signed in</em>. <em>Sign out</em> ends our hold on the number and is the
        sale.
      </Callout>

      <Section title="Clear all data" icon={<Icon.Alert size={13} {...ICON} />}>
        {account.scrubbed_at && (
          <Row label="Last cleared">
            <RelativeTime value={account.scrubbed_at} />
          </Row>
        )}
        <div className="mt-2">
          <Button
            size="sm"
            variant="danger"
            onClick={() => setClearing(true)}
            disabled={sold || offered}
            title={
              sold
                ? "A sold account is not ours to clear."
                : offered
                  ? "This account is being offered to a buyer right now."
                  : "Make the account look new at Telegram. It stays signed in."
            }
          >
            <Icon.Alert size={12} {...ICON} />
            Clear all data
          </Button>
        </div>
        <p className="mt-1.5 text-[11.5px] text-faint">
          Photos, bio and last name, username, contacts, chats, drafts, the block list and every
          other device. The first name stays (Telegram refuses an empty one) and so does 2FA
          (removing a cloud password needs the password — the Session tab has Telegram&apos;s own
          seven-day reset for that).
        </p>
      </Section>

      <Section title="Sign out" icon={<Icon.SellByHand size={13} {...ICON} />}>
        <Row label="What it means here">
          {sold
            ? "already signed out — the session file is gone"
            : "the sale: record what the buyer paid, then the session is archived and revoked"}
        </Row>
        <div className="mt-2">
          <Button
            size="sm"
            variant="primary"
            disabled={sold || !onSell}
            onClick={() => onSell?.(account)}
          >
            <Icon.SellByHand size={12} {...ICON} />
            Sell by hand
          </Button>
        </div>
        <p className="mt-1.5 text-[11.5px] text-faint">
          Nothing in this app signs an account out on its own. The hand-sale copies the number,
          reads the login code and records the price; the sign-out then runs through settlement —
          archived and hash-verified first, and only for the account the confirmation names.
        </p>
      </Section>

      {exitOpen && (
        <ChangeExitDialog
          phone={phone}
          current={account.proxy}
          onClose={() => setExitOpen(false)}
          onSaved={invalidate}
        />
      )}

      {clearingExit && (
        <ConfirmDialog
          tone="danger"
          title="Dial this account from this machine?"
          confirmLabel="Clear the exit"
          loading={clearExit.isPending}
          onCancel={() => setClearingExit(false)}
          onConfirm={() => {
            setClearingExit(false);
            clearExit.mutate();
          }}
          body={
            <div className="space-y-2">
              <p>
                <span className="font-mono text-ink">+{phone}</span> would be reached from this
                machine&apos;s own address, which is not the address Telegram registered it from.
              </p>
              <p className="text-muted">
                Nothing is verified afterwards on purpose — a sign-in from here is the very thing
                an exit exists to avoid.
              </p>
            </div>
          }
        />
      )}

      {clearing && (
        <ClearAllDialog phone={phone} onClose={() => setClearing(false)} onDone={invalidate} />
      )}
    </div>
  );
}

/**
 * *Change proxy* — the line an operator was handed, typed in.
 *
 * Every other exit in this app is chosen for them: the sidecar's on import, a fresh kookeey
 * session in the same country on *Try a fresh exit*, and nothing at all when a country's pool is
 * down. That last case is the one this exists for.
 *
 * Empty is not a clear. The other console treats a blank box as *remove the proxy*, one keystroke
 * away from *save this line*, and those two deserve different confirmations — clearing has its
 * own button and its own dialog beside this one.
 */
export function ChangeExitDialog({
  phone,
  current,
  onClose,
  onSaved,
}: {
  phone: string;
  /** What it dials through now, when the caller knows. The row menu opens this from a table
   *  whose rows carry only the exit's *health*, not its host — so the hint says what it is
   *  about to do rather than naming an exit it cannot see. */
  current?: AccountDetail["proxy"];
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const [line, setLine] = useState("");
  const [kind, setKind] = useState<ExitKind>((current?.kind as ExitKind) ?? "socks5");
  /* Pressing *Save and verify* on an empty box used to do nothing at all — the confirm button
     of a `ConfirmDialog` is always live, and an empty line is not a request the server should be
     asked to refuse. So the dialog answers for itself, once the operator has actually pressed. */
  const [pressedEmpty, setPressedEmpty] = useState(false);

  const save = useMutation({
    mutationFn: () => api.setAccountExit(phone, line.trim(), kind),
    onSuccess: (result) => {
      onSaved();
      toast.success("Exit set", result.detail);
      onClose();
    },
    onError: (error) => toast.error("Couldn't set the exit", problemOf(error)?.detail),
  });

  return (
    <ConfirmDialog
      title={`Exit for +${phone}`}
      confirmLabel="Save and verify"
      loading={save.isPending}
      onCancel={onClose}
      onConfirm={() => (line.trim() ? save.mutate() : setPressedEmpty(true))}
      body={
        <div className="space-y-3">
          <Field
            label="The line"
            hint={
              current
                ? `Replaces ${current.kind} ${current.host}:${current.port}.`
                : "Replaces whatever this account dials through now."
            }
          >
            <input
              autoFocus
              className={cx(inputClass, "font-mono")}
              placeholder="gate.example.net:1080:user:pass"
              value={line}
              spellCheck={false}
              autoComplete="off"
              onChange={(event) => {
                setPressedEmpty(false);
                setLine(event.target.value);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && line.trim() && !save.isPending) save.mutate();
              }}
            />
          </Field>
          {pressedEmpty && (
            <p className="text-[11.5px] text-bad">
              Type a line first. To stop dialling through anything, use <em>Clear it</em> beside
              this — an empty box is not a request to remove the exit.
            </p>
          )}
          <Field label="Transport">
            <select
              className={selectClass}
              value={kind}
              onChange={(event) => setKind(event.target.value as ExitKind)}
            >
              <option value="socks5">socks5</option>
              <option value="http">http</option>
              <option value="socks4">socks4</option>
            </select>
          </Field>
          <p className="text-[11.5px] text-faint">
            <span className="font-mono">host:port</span> or{" "}
            <span className="font-mono">host:port:username:password</span>. Saving queues a
            verification through it — a proved sign-in is the only thing that says an exit works
            for this account, and the row&apos;s <em>Ready</em> column will say so either way.
          </p>
        </div>
      }
    />
  );
}


/**
 * *Clear all data*, with the one gate it needs: the word typed out.
 *
 * A separate component because the row's `…` menu opens it too — the operator asked for the four
 * actions there as well as in the drawer, and a confirmation this consequential should be the
 * same words in both places rather than two dialogs that drift.
 *
 * The typed phrase is the same gate a live run's buyer name is (**D48**, UI-UX §9), and for the
 * same reason: this is irreversible **at Telegram**, for the account's real owner as much as for
 * us. Where a hand-sale asks a plain yes/no — one account, in front of you, its number in the
 * dialog — this list is long enough that a reflex click is the likely mistake.
 */
export function ClearAllDialog({
  phone,
  onClose,
  onDone,
}: {
  phone: string;
  onClose: () => void;
  onDone?: () => void;
}) {
  const toast = useToast();
  const scrub = useMutation({
    mutationFn: () => api.scrubAccount(phone),
    onSuccess: () => {
      onDone?.();
      toast.success(
        "Clearing the account",
        "Photos, name, username, contacts, chats and the block list — at Telegram. It stays signed in.",
      );
      onClose();
    },
    onError: (error) => {
      toast.error("Couldn't queue the clear", problemOf(error)?.detail);
      onClose();
    },
  });

  return (
    <ConfirmDialog
      tone="danger"
      icon={<Icon.Alert size={16} {...ICON} />}
      title="Clear everything on this account?"
      confirmLabel="Clear all data"
      phrase="CLEAR"
      loading={scrub.isPending}
      onCancel={onClose}
      onConfirm={() => scrub.mutate()}
      body={
        <div className="space-y-2">
          <p>
            This makes <span className="font-mono text-ink">+{phone}</span> look brand new, and it{" "}
            <span className="font-medium">stays signed in</span>:
          </p>
          <ul className="ml-4 list-disc space-y-0.5 text-muted">
            <li>profile photos deleted</li>
            <li>bio and last name cleared, username released</li>
            <li>all contacts removed</li>
            <li>every chat cleared; every group and channel left</li>
            <li>drafts and block list cleared</li>
            <li>every other device signed out</li>
          </ul>
          <p>
            <span className="font-medium">Kept:</span> the first name (Telegram refuses an empty
            one) and 2FA (removing a cloud password needs the password).
          </p>
          <p className="text-bad">
            Irreversible, and not only here — the data is deleted at Telegram, not in this app.
            The credential is not touched: this is not a sign-out.
          </p>
        </div>
      }
    />
  );
}
