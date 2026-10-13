/**
 * The acts an operator does to one account, and the two facts they act on.
 *
 * They were a tab — *Actions*, the registrator console's own name — and §238 folded it into
 * Overview at the operator's request: the important buttons belong on the tab the drawer opens
 * to, not two clicks away under a card every tab repeated. What the console's *Actions* held is
 * still here, one home each: `ActionRow` is the row of buttons, `ExitRow` and `DevicesRow` are
 * the two facts with their own small controls, and the dialogs below are shared with the row
 * menu and the selection bar so the same act is confirmed with the same words everywhere.
 *
 * One divergence from that console is not cosmetic and is kept: its *Sign out* is a bare
 * `log_out` that files the pair under `sold`. Here a credential is destroyed by settlement alone,
 * for an account named in a confirmation token, after the sale row is written (**B7**, **I3**)
 * — so the drawer's footer offers *Sell by hand*, and nothing here signs anything out.
 */

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import {
  api,
  type AccountDetail,
  type AccountExit,
  type BulkResult,
  type ExitKind,
  type ExitTarget,
  type ProxyRow,
  type Task,
} from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  ConfirmDialog,
  Field,
  RelativeTime,
  Segmented,
  cx,
  dayLabel,
  inputClass,
  problemOf,
  selectClass,
  timeLabel,
} from "../../components/ui";
import type { useLoginCode } from "./useLoginCode";
import { Tooltip } from "../../components/tooltip";
import { runIfInventoryActionable } from "./inventorySnapshot.js";

type Reader = ReturnType<typeof useLoginCode>;
type RowComponent = (props: { label: string; children: React.ReactNode }) => React.ReactElement;

export function ActionRow({
  account,
  phone,
  reader,
  onEndSessions,
  endingSessions,
  onResetPassword,
  resettingPassword,
  onSaved,
}: {
  account: AccountDetail;
  phone: string;
  reader: Reader;
  onEndSessions: () => void;
  endingSessions: boolean;
  onResetPassword: () => void;
  resettingPassword: boolean;
  onSaved: () => void;
}) {
  const [exitOpen, setExitOpen] = useState(false);
  const [clearing, setClearing] = useState(false);

  const sold = account.availability === "sold";
  const offered = account.availability === "offered";
  const others = account.other_sessions ?? 0;
  /* A password nobody here holds — and one that can actually be asked to go.
     A session the registrator saved at the cloud-password wall was never signed in, so there
     is no session to make the request with: the button enqueued a reset that came back
     `AuthKeyUnregistered` and left a dead task, 23 per import (§240). It says so instead. */
  const walled = account.twofa_wall && !account.twofa_password_stored;
  const gap = account.twofa_present && !account.twofa_password_stored && !walled;
  const resetQueued = account.waiting_kind === "twofa_reset";
  /* What Telegram will not do for this account, said on the button instead of learned from a
     dead task (§258). A frozen account refuses the sign-out, the reset and every clearing step;
     a row with no API credentials cannot be dialled for anything. The server refuses both at
     the door; the buttons stay, greyed, so the reason can be read. */
  const noCredentials = !account.dialable;
  const refused =
    account.disposition === "frozen"
      ? "Filed as frozen — Telegram refuses this on a frozen account. Put it back to sellable first if the freeze has lifted."
      : noCredentials
        ? "No API credentials in its sidecar — nothing can dial this account."
        : null;

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {!sold && (
        <Button
          size="sm"
          variant={reader.phase === "idle" ? "primary" : undefined}
          onClick={reader.request}
          loading={reader.requesting}
          disabled={reader.phase === "waiting" || noCredentials}
          title={
            noCredentials
              ? "No API credentials in its sidecar — nothing can dial this account to read a code."
              : "Telegram sends a code once the buyer starts the sign-in. Reading early finds nothing."
          }
        >
          <Icon.Otp size={12} {...ICON} />
          {reader.phase === "idle"
            ? "Read the login code"
            : reader.phase === "waiting"
              ? "Listening…"
              : reader.phase === "found"
                ? "Read a new code"
                : "Try again"}
        </Button>
      )}
      <Button
        size="sm"
        onClick={() => setExitOpen(true)}
        disabled={sold || offered || noCredentials}
        title={
          noCredentials
            ? "No API credentials in its sidecar — no exit makes this account dialable."
            : offered
              ? "This account is being offered to a buyer right now; its exit stays until the offer ends."
              : "Point this account at a different exit line. It is verified through it afterwards."
        }
      >
        <Icon.Refresh size={12} {...ICON} />
        Change exit
      </Button>
      {others > 0 && !sold && (
        <Button
          size="sm"
          onClick={onEndSessions}
          loading={endingSessions}
          disabled={!!account.sessions_endable_at || !!refused}
          title={
            refused ??
            (account.sessions_endable_at
              ? `Telegram allows it from ${dayLabel(account.sessions_endable_at)} ${timeLabel(account.sessions_endable_at)} — the hourly sweep does it then, on its own.`
              : "Sign every other device out, from this account's own connection. The sweep does this on its next pass; this is sooner.")
          }
        >
          <Icon.LogOut size={12} {...ICON} />
          Sign others out
        </Button>
      )}
      {(gap || walled) && !resetQueued && !sold && (
        <Button
          size="sm"
          onClick={onResetPassword}
          loading={resettingPassword}
          disabled={!!refused}
          title={
            refused ??
            "Telegram initiates a 7-day cooldown before clearing the cloud password. The hourly sweep verifies and clears it upon completion."
          }
        >
          <Icon.Refresh size={12} {...ICON} />
          7-Day 2FA Reset
        </Button>
      )}
      {resetQueued && !sold && (
        <span
          className="inline-flex items-center gap-1 rounded-[6px] border border-warn-line bg-warn-soft px-2 py-1 text-xs font-medium text-warn"
          title="7-day Telegram cloud password cooldown is in progress"
        >
          <Icon.Clock size={12} {...ICON} />
          7-Day Reset In Progress
        </span>
      )}
      <Button
        size="sm"
        variant="danger"
        onClick={() => setClearing(true)}
        disabled={sold || offered || !!account.clearing || !!refused}
        title={
          sold
            ? "A sold account is not ours to clear."
            : offered
              ? "This account is being offered to a buyer right now."
              : account.clearing
                ? "A clear is already queued for this account."
                : (refused ??
                  "Photos, name, username, contacts, chats, drafts, block list and every other device — at Telegram. It stays signed in; this is not a sign-out.")
        }
      >
        <Icon.Alert size={12} {...ICON} />
        {account.clearing
          ? account.clearing === "running"
            ? "Clearing…"
            : "Clear queued"
          : "Clear all data"}
      </Button>

      {exitOpen && (
        <ChangeExitDialog
          phones={[phone]}
          current={account.proxy}
          onClose={() => setExitOpen(false)}
          onSaved={onSaved}
        />
      )}
      {clearing && (
        <ClearAllDialog phones={[phone]} onClose={() => setClearing(false)} onDone={onSaved} />
      )}
    </div>
  );
}

/** The exit it dials through, as one fact line with its one small act. */
export function ExitRow({
  account,
  phone,
  Row,
  onSaved,
}: {
  account: AccountDetail;
  phone: string;
  Row: RowComponent;
  onSaved: () => void;
}) {
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);
  const clearExit = useMutation({
    mutationFn: () => api.clearAccountExit(phone),
    onSuccess: (result) => {
      onSaved();
      toast.info("Exit cleared", result.detail);
    },
    onError: (error) => toast.error("Couldn't clear the exit", problemOf(error)?.detail),
  });

  const provider =
    account.proxy?.provider ||
    (account.proxy?.host?.includes("nodemaven")
      ? "nodemaven"
      : account.proxy?.host?.includes("kookeey")
        ? "kookeey"
        : account.proxy?.host?.includes("oxylabs")
          ? "oxylabs"
          : undefined);

  return (
    <>
      <Row label="Exit">
        {account.proxy ? (
          <span className="flex flex-wrap items-center gap-x-2">
            <span className="font-mono text-sm">
              {account.proxy.kind} {account.proxy.host}:{account.proxy.port}
            </span>
            {provider && provider !== "none" && (
              <span
                className={cx(
                  "rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider",
                  provider === "nodemaven"
                    ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20"
                    : provider === "kookeey"
                      ? "bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20"
                      : "bg-sunken text-muted border border-line",
                )}
              >
                {provider}
              </span>
            )}
            <span
              className={cx("text-xs", account.proxy.health === "ok" ? "text-good" : "text-warn")}
            >
              · {account.proxy.health}
            </span>
            {account.availability !== "sold" && (
              <Tooltip tip="Stop dialling through anything — from this machine's own address.">
                <button
                  type="button"
                  className="text-xs text-faint hover:text-ink hover:underline"
                  onClick={() => setConfirming(true)}
                >
                  clear it
                </button>
              </Tooltip>
            )}
          </span>
        ) : (
          <span className="text-warn">none — it would dial from this machine</span>
        )}
      </Row>
      {confirming && (
        <ConfirmDialog
          tone="danger"
          title="Dial this account from this machine?"
          confirmLabel="Clear the exit"
          loading={clearExit.isPending}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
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
    </>
  );
}

/** Who else is signed in, and when that stops mattering. The act is in the row above. */
export function DevicesRow({ account, Row }: { account: AccountDetail; Row: RowComponent }) {
  const others = account.other_sessions;
  const sold = account.availability === "sold";
  return (
    <Row label="Other devices">
      {others === null ? (
        <span className="text-faint">not checked — verify to find out</span>
      ) : others === 0 ? (
        <span>
          none at the last check
          {account.waiting_kind === "sessions" && account.waiting_until && (
            <span className="ml-2 text-faint">
              · waiting until {dayLabel(account.waiting_until)} {timeLabel(account.waiting_until)}
            </span>
          )}
        </span>
      ) : (
        <span className="flex flex-col gap-0.5">
          <span className="text-warn">
            {others} signed in
            {account.session_created_at && (
              <span className="text-faint">
                {" "}
                · ours since <RelativeTime value={account.session_created_at} />
              </span>
            )}
          </span>
          {account.other_sessions_detail.map((device, index) => (
            <span key={index} className="font-mono text-xs text-muted">
              {[device.device, device.app, device.ip, device.country].filter(Boolean).join(" · ")}
              {device.created_at && (
                <span className="font-sans text-faint">
                  {" "}
                  · since <RelativeTime value={device.created_at} />
                </span>
              )}
            </span>
          ))}
          {!sold && (
            <span className="text-xs text-faint">
              {account.sessions_endable_at
                ? `the hourly sweep signs them out from ${dayLabel(account.sessions_endable_at)} ${timeLabel(account.sessions_endable_at)} — Telegram's one-day rule`
                : "the hourly sweep signs them out on its next pass; the button above is sooner"}
            </span>
          )}
        </span>
      )}
    </Row>
  );
}

/**
 * *Change proxy* — the line an operator was handed, typed in, or one of the saved proxies.
 *
 * **The saved ones come first when there are any** (todo.md §5): an exit the operator already
 * typed, tested and kept for exactly this, picked by name instead of pasted again. Only saved
 * ones are offered — the list of every exit in service is not a menu of things to hand an
 * account, most of them are other accounts' own. The panel that saved them came off
 * *Connects → Proxy* on 2026-10-08 (todo.md §8); one saved before then is still offered here.
 *
 * Every other exit in this app is chosen for them: the sidecar's on import, a fresh kookeey
 * session in the same country on *Try a fresh exit*, and nothing at all when a country's pool is
 * down. That last case is the one this exists for.
 *
 * Empty is not a clear. The other console treats a blank box as *remove the proxy*, one keystroke
 * away from *save this line*, and those two deserve different confirmations — clearing has its
 * own button and its own dialog beside this one.
 *
 * **One account or a ticked set, one dialog.** The selection bar opens this as well, and a line
 * saved over twelve numbers is the same act with one extra fact worth saying out loud: they would
 * then all dial through *one address*. So the many-account form says so above the box rather than
 * leaving it to be noticed afterwards. One phone goes through the single-account route, which
 * answers with what it did; a set goes through the bulk one, which can refuse a sold number and
 * still do the rest.
 */
export function ChangeExitDialog({
  phones,
  current,
  onClose,
  onSaved,
  canSubmit = true,
}: {
  /** The accounts to point at this line — one from the drawer or a row menu, or every number
   *  the selection bar had ticked. */
  phones: string[];
  /** What it dials through now, when the caller knows. The row menu opens this from a table
   *  whose rows carry only the exit's *health*, not its host — so the hint says what it is
   *  about to do rather than naming an exit it cannot see. */
  current?: AccountDetail["proxy"];
  onClose: () => void;
  onSaved: () => void;
  canSubmit?: boolean;
}) {
  const toast = useToast();
  const [line, setLine] = useState("");
  const [kind, setKind] = useState<ExitKind>((current?.kind as ExitKind) ?? "socks5");
  /* Pressing *Save and verify* on an empty box used to do nothing at all — the confirm button
     of a `ConfirmDialog` is always live, and an empty line is not a request the server should be
     asked to refuse. So the dialog answers for itself, once the operator has actually pressed. */
  const [pressedEmpty, setPressedEmpty] = useState(false);
  const many = phones.length > 1;

  const proxies = useQuery({ queryKey: ["proxies"], queryFn: api.proxies });
  const saved = (proxies.data ?? []).filter((row) => row.saved);
  // The operator's choice once they make one; until then the saved list leads when it exists.
  const [chosen, setChosen] = useState<"saved" | "line" | null>(null);
  const mode = chosen ?? (saved.length ? "saved" : "line");
  const [picked, setPicked] = useState<number | null>(null);
  const replaces = many
    ? `Replaces whatever each of the ${phones.length} dials through now.`
    : current
      ? `Replaces ${current.kind} ${current.host}:${current.port}.`
      : "Replaces whatever this account dials through now.";
  const target: ExitTarget | null =
    mode === "saved"
      ? picked !== null
        ? { proxy_id: picked }
        : null
      : line.trim()
        ? { line: line.trim(), kind }
        : null;

  const save = useMutation<AccountExit | BulkResult>({
    mutationFn: () =>
      runIfInventoryActionable({ canBulkAct: canSubmit }, () =>
        many
          ? api.bulk("set_exit", phones, undefined, null, target ?? undefined)
          : api.setAccountExit(phones[0], target as ExitTarget),
      ),
    onSuccess: (result) => {
      onSaved();
      if ("detail" in result) toast.success("Exit set", result.detail);
      else
        toast.success(
          `${result.changed} account${result.changed === 1 ? "" : "s"} now dial through it`,
          result.skipped.length
            ? `${result.skipped.length} skipped: ${result.skipped[0].reason}`
            : "Each is being verified through it — a proved sign-in is the only thing that says an exit works.",
        );
      onClose();
    },
    onError: (error) => toast.error("Couldn't set the exit", problemOf(error)?.detail),
  });

  return (
    <ConfirmDialog
      title={many ? `Exit for ${phones.length} accounts` : `Exit for +${phones[0]}`}
      confirmLabel="Save and verify"
      loading={save.isPending}
      disabled={!canSubmit}
      onCancel={onClose}
      onConfirm={() => {
        if (!canSubmit) return;
        if (target) save.mutate();
        else setPressedEmpty(true);
      }}
      body={
        <div className="space-y-3">
          {!canSubmit && (
            <Callout tone="warn">
              Inventory data is loading, stale, or inconsistent. Refresh and wait for the current
              rows and counts before applying this change.
            </Callout>
          )}
          {many && (
            <Callout tone="warn">
              All {phones.length} would then dial through{" "}
              <span className="font-medium">one address</span>. Telegram sees them arrive
              together, which is the thing a per-account exit exists to avoid — right for a
              gateway a provider has just handed over, wrong as a way round a pool that is down.
            </Callout>
          )}
          {saved.length > 0 && (
            <Segmented
              ariaLabel="Where the exit comes from"
              value={mode}
              onChange={(next) => {
                setChosen(next);
                setPressedEmpty(false);
              }}
              options={[
                { value: "saved", label: "A saved proxy", count: saved.length },
                { value: "line", label: "Type a line" },
              ]}
            />
          )}
          {mode === "saved" ? (
            <SavedExitPicker
              saved={saved}
              picked={picked}
              onPick={(id) => {
                setPressedEmpty(false);
                setPicked(id);
              }}
              hint={replaces}
              pressedEmpty={pressedEmpty}
            />
          ) : (
            <>
              <Field
                label="The line"
                hint={replaces}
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
                    // Typing is a choice: the saved list arriving a moment later must not
                    // switch the box away from under the operator's fingers.
                    setChosen((was) => was ?? "line");
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && line.trim() && !save.isPending && canSubmit)
                      save.mutate();
                  }}
                />
              </Field>
              {pressedEmpty && (
                <p className="text-sm text-bad">
                  Type a line first. To stop dialling through anything, use <em>Clear it</em> in the
                  account&apos;s own Actions tab — an empty box is not a request to remove the exit.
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
              <p className="text-sm text-faint">
                <span className="font-mono">host:port</span> or{" "}
                <span className="font-mono">host:port:username:password</span>. Saving queues a
                verification through it — a proved sign-in is the only thing that says an exit works
                for this account, and the row&apos;s <em>Ready</em> column will say so either way.
              </p>
            </>
          )}
        </div>
      }
    />
  );
}

/** The saved proxies, by name, with what each answered last and how many it already carries. */
function SavedExitPicker({
  saved,
  picked,
  onPick,
  hint,
  pressedEmpty,
}: {
  saved: ProxyRow[];
  picked: number | null;
  onPick: (id: number | null) => void;
  hint: string;
  pressedEmpty: boolean;
}) {
  return (
    <>
      <Field label="Saved proxy" hint={hint}>
        <select
          autoFocus
          className={cx(selectClass, "font-mono")}
          value={picked ?? ""}
          onChange={(event) => onPick(event.target.value ? Number(event.target.value) : null)}
        >
          <option value="">Pick one…</option>
          {saved.map((row) => {
            const providerTag = row.provider
              ? ` [${row.provider.toUpperCase()}]`
              : row.host.includes("nodemaven")
                ? " [NODEMAVEN]"
                : row.host.includes("kookeey")
                  ? " [KOOKEEY]"
                  : "";
            return (
              <option key={row.id} value={row.id}>
                {`${row.kind}://${row.host}:${row.port}${row.has_credentials ? " (auth)" : ""}${providerTag} · ${row.health}`}
                {row.accounts ? ` · ${row.accounts} account${row.accounts === 1 ? "" : "s"}` : ""}
              </option>
            );
          })}
        </select>
      </Field>
      {pressedEmpty && <p className="text-sm text-bad">Pick one of the saved proxies first.</p>}
      <p className="text-sm text-faint">
        Each was tested when it was saved. Saving queues a verification through it all the same —
        a proved sign-in is the only thing that says an exit works for this account.
      </p>
    </>
  );
}


/**
 * *Clear all data*, with the one gate it needs: the word typed out.
 *
 * A separate component because the row's `…` menu opens it too, and the selection bar's — the
 * operator asked for the four actions in all three places, and a confirmation this consequential
 * should be the same words everywhere rather than three dialogs that drift.
 *
 * The typed phrase is the same gate a live run's buyer name is (**D48**, UI-UX §9), and for the
 * same reason: this is irreversible **at Telegram**, for the account's real owner as much as for
 * us. Where a hand-sale asks a plain yes/no — one account, in front of you, its number in the
 * dialog — this list is long enough that a reflex click is the likely mistake. Over a ticked set
 * it is that mistake multiplied, so the phrase is asked for there too and the count is what the
 * dialog names.
 */
export function ClearAllDialog({
  phones,
  onClose,
  onDone,
  canSubmit = true,
}: {
  /** The accounts to clear — one from the drawer or a row menu, or every number the selection
   *  bar had ticked. */
  phones: string[];
  onClose: () => void;
  onDone?: () => void;
  canSubmit?: boolean;
}) {
  const toast = useToast();
  const many = phones.length > 1;
  const scrub = useMutation<Task | BulkResult>({
    mutationFn: () =>
      runIfInventoryActionable({ canBulkAct: canSubmit }, () =>
        many ? api.bulk("scrub", phones) : api.scrubAccount(phones[0]),
      ),
    onSuccess: (result) => {
      onDone?.();
      const skipped = "skipped" in result ? result.skipped : [];
      toast.success(
        many
          ? `Clearing ${"changed" in result ? result.changed : phones.length} accounts`
          : "Clearing the account",
        skipped.length
          ? `${skipped.length} skipped: ${skipped[0].reason}`
          : many
            ? "Two at a time, a few minutes each. Watch the Status column: clear queued → clearing…; when a row is done its note says what went, and its chats are read back."
            : "Photos, name, username, contacts, chats and the block list — at Telegram; it stays signed in. The Status cell reads clearing… until it is done, then the note says what went and the chats are read back.",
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
      title={many ? `Clear everything on ${phones.length} accounts?` : "Clear everything on this account?"}
      confirmLabel="Clear all data"
      phrase="CLEAR"
      loading={scrub.isPending}
      disabled={!canSubmit}
      onCancel={onClose}
      onConfirm={() => {
        if (canSubmit) scrub.mutate();
      }}
      body={
        <div className="space-y-2">
          {!canSubmit && (
            <Callout tone="warn">
              Inventory data is loading, stale, or inconsistent. Refresh and wait for the current
              rows and counts before clearing these accounts.
            </Callout>
          )}
          <p>
            This makes{" "}
            {many ? (
              <span className="font-medium text-ink">all {phones.length} selected accounts</span>
            ) : (
              <span className="font-mono text-ink">+{phones[0]}</span>
            )}{" "}
            look brand new, and {many ? "they" : "it"}{" "}
            <span className="font-medium">stay{many ? "" : "s"} signed in</span>:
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
          {many && (
            <p className="text-muted">
              A sold account, or one being offered to a buyer right now, is refused by name and
              the rest still go.
            </p>
          )}
        </div>
      }
    />
  );
}
