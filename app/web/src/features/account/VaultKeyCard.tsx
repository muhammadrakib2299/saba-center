/**
 * The vault's recovery key, for an owner: make a new one (**D127**).
 *
 * The recovery key is the vault's passphrase. It is shown once, to whoever makes the vault, and
 * nothing keeps it — so it is lost like anything shown once, and on the server the person it
 * was shown to had not written it down. An owner, with their password again (the rule the PIN
 * has: a screen found unattended must not be able to mint the key to everything), is given a
 * new one, and the one before stops opening this vault.
 *
 * **Called the recovery key, as the first run calls it** (the vault review's A7). The card said
 * *Vault key* and *Make a new vault key*, so a person replacing the key they saved on *Save your
 * recovery key* had to recognise it under another name.
 *
 * It is wrapped from memory, so it needs the vault open — which it is, for anybody looking at
 * this card. And it is not a new vault: every password that opened it still does.
 *
 * **The old key stops opening the backups here too** (the vault review's A3, D245). The data key
 * never changes, so a backup's key file from before opened with the old key, and what it gave
 * opened today's data too. The server brings every key file it can reach under the new key as
 * the key is saved; the dialog says how many, names any it could not reach, and says plainly
 * what nothing here can reach: a copy taken off before.
 *
 * **Saved is the server's fact** (D244). *I have saved it* tells it. A dialog closed before that,
 * or a window that crashed, leaves the server waiting to be told: the card says so while it waits,
 * and the gate asks at the next sign-in.
 *
 * **The dialog does not lose the key by accident** (A4). The server has wrapped the vault under the
 * new key before the dialog shows it, so the old one is already dead. A click on the dimmed page
 * or Escape used to close it, and the only copy of the new key went with it. Now neither does
 * anything until the box is ticked; the ✕ asks first; and nothing closes it while the key is
 * being made. It offers *Download* and *Print* as the first run does (`RecoveryKeyBox`).
 */

import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  Callout,
  Checkbox,
  ConfirmDialog,
  Field,
  Modal,
  Panel,
  SecretInput,
  problemOf,
} from "../../components/ui";
import { thisPlace } from "./onAServer";
import { RecoveryKeyBox } from "./RecoveryKeyBox";
import {
  ASKED_KEY_REPLACED,
  SAVED_LABEL,
  TICK_FIRST,
  closingTheKeyDialog,
  holdTheKeyOnScreen,
  keyDialogDismissible,
  savedRefusal,
  unsavedKeyLead,
  whatTheOldKeyStillOpens,
  type ShownKey,
} from "./recoveryKey";
import { useCan, useOnAServer } from "./session";

export function VaultKeyCard() {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const unsaved = useCan().session?.recovery_key_unsaved ?? null;
  // Said of the key the card names (`unsaved`), never of one made since (D244).
  const saidSaved = useMutation({
    mutationFn: () => api.recoveryKeySaved(unsaved ?? ""),
    onSuccess: (next: Session) => queryClient.setQueryData(["session"], next),
    onError: () => void queryClient.invalidateQueries({ queryKey: ["session"] }),
  });

  return (
    // Across both columns, like the sessions under it: a third card would leave a hole beside it.
    <Panel title="Recovery key" icon={<Icon.Vault size={13} {...ICON} />} className="lg:col-span-2">
      <p className="text-base text-muted">
        The recovery key opens the vault when no password can. It is shown once and kept nowhere
      </p>
      <p className="mt-2 text-sm text-faint">
        Lost, or seen by somebody else? Make a new one: the old one stops opening this vault and
        its backups here
      </p>
      {unsaved && !open ? (
        <div role="status" className="mt-3">
          <Callout tone="warn" compact icon={<Icon.Alert size={14} {...ICON} />}>
            {unsavedKeyLead(unsaved)} Make a new one, or say you saved it.
          </Callout>
        </div>
      ) : null}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button onClick={() => setOpen(true)}>Make a new recovery key</Button>
        {unsaved ? (
          <Button variant="ghost" loading={saidSaved.isPending} onClick={() => saidSaved.mutate()}>
            {SAVED_LABEL}
          </Button>
        ) : null}
      </div>
      {saidSaved.error ? (
        <p className="mt-2 text-sm text-bad">
          {savedRefusal(problemOf(saidSaved.error)).kind === "replaced"
            ? ASKED_KEY_REPLACED
            : (problemOf(saidSaved.error)?.detail ?? "That did not go through. Try again.")}
        </p>
      ) : null}
      {open && <NewVaultKeyDialog onClose={() => setOpen(false)} />}
    </Panel>
  );
}

function NewVaultKeyDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const onAServer = useOnAServer();
  const place = thisPlace(onAServer);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<ShownKey | null>(null);
  // What the key before it still opens, from the answer that made this one (A3).
  const [oldKey, setOldKey] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);
  const [confirming, setConfirming] = useState(false);

  // *I have saved it* is told to the server before the dialog goes (D244): a new key is
  // unsaved there until somebody says otherwise.
  // Said of this dialog's key (`made.madeAt`): one made since in another tab is not marked saved
  // by it (D244).
  const done = useMutation({
    mutationFn: () => api.recoveryKeySaved(made?.madeAt ?? ""),
    onSuccess: (next: Session) => {
      queryClient.setQueryData(["session"], next);
      onClose();
    },
    onError: (err) => {
      const refusal = savedRefusal(problemOf(err));
      setError(refusal.kind === "signed-out" ? "Signed out meanwhile. Sign in again." : refusal.text);
      void queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  // While a new key is on screen it is its only copy, and the one before opens nothing: the page
  // says so to the installed window's *Exit*, and on a server a closed tab asks first.
  const showing = made !== null;
  useEffect(
    () => (showing ? holdTheKeyOnScreen(document, window, onAServer) : undefined),
    [showing, onAServer],
  );

  const make = useMutation({
    mutationFn: () => api.newRecoveryKey(password),
    onSuccess: (answer) => {
      setPassword("");
      setError(null);
      setMade({ key: answer.recovery_key, madeAt: answer.made_at });
      setOldKey(whatTheOldKeyStillOpens(answer, place));
      // The server holds this key unsaved from now (D244). Read now, so that a dialog closed
      // without saving leaves the card saying so at once, not at the session's next read. The
      // gate does not take the app away for it: it asks only as somebody comes in.
      void queryClient.invalidateQueries({ queryKey: ["session"] });
    },
    onError: (err) => {
      setPassword("");
      setError(problemOf(err)?.detail ?? "That did not work");
      // Too many wrong passwords lock this screen or end this session (A10): drawn at once.
      void queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  const where = { made: made !== null, saved, making: make.isPending };
  /** The ✕, *Cancel*, and a click outside or Escape where those are allowed (`recoveryKey.ts`). */
  const close = () => {
    switch (closingTheKeyDialog(where)) {
      case "close":
        onClose();
        return;
      case "confirm":
        setConfirming(true);
        return;
      case "say-saved":
        if (!done.isPending) {
          setError(null);
          done.mutate();
        }
        return;
      case "nothing":
        return;
    }
  };

  if (made !== null) {
    return (
      <>
        <Modal
          width="sm"
          title="Your new recovery key"
          icon={<Icon.Vault size={16} {...ICON} />}
          onClose={close}
          dismissible={keyDialogDismissible(where)}
          footer={
            <Button
              variant="primary"
              disabled={!saved}
              // Why, on hover and to the keyboard: the tooltip keeps a disabled button reachable.
              title={saved ? undefined : TICK_FIRST}
              loading={done.isPending}
              onClick={() => {
                setError(null);
                done.mutate();
              }}
            >
              I have saved it
            </Button>
          }
        >
          <div className="space-y-3">
            <RecoveryKeyBox recoveryKey={made.key} madeAt={made.madeAt} />
            <Callout tone="warn" compact icon={<Icon.Alert size={14} {...ICON} />}>
              {oldKey.map((line) => (
                <span key={line} className="block">
                  {line}
                </span>
              ))}
            </Callout>
            <Checkbox checked={saved} onChange={setSaved} label={SAVED_LABEL} />
            {error && (
              <p className="flex items-start gap-2 rounded-control bg-bad-soft px-2.5 py-2 text-sm text-bad">
                <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
                {error}
              </p>
            )}
          </div>
        </Modal>
        {confirming && (
          <ConfirmDialog
            title="Close without saving it?"
            body="This key is not shown again, and the one before it no longer opens this vault. Until a key is saved, this card and your next sign-in ask about it."
            confirmLabel="Close without saving"
            cancelLabel="Keep it open"
            tone="danger"
            onConfirm={() => {
              setConfirming(false);
              onClose();
            }}
            onCancel={() => setConfirming(false)}
          />
        )}
      </>
    );
  }

  const ready = password.length > 0;
  return (
    <Modal
      width="sm"
      title="Make a new recovery key"
      icon={<Icon.Vault size={16} {...ICON} />}
      onClose={close}
      dismissible={keyDialogDismissible(where)}
      footer={
        <>
          <Button onClick={close} disabled={make.isPending}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={make.isPending}
            disabled={!ready}
            onClick={() => make.mutate()}
          >
            Make it
          </Button>
        </>
      }
    >
      <p className="mb-4 text-base text-muted">
        A new recovery key is made and shown once. The one you have now stops opening this vault
        and its backups here; every password that opens it still does
      </p>
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          // A second press while the first is answering would make a second key, and the first
          // would arrive dead.
          if (ready && !make.isPending) make.mutate();
        }}
      >
        <Field label="Your password" hint="Proves it is you, not whoever found the screen">
          <SecretInput
            autoFocus
            capsHint
            autoComplete="current-password"
            value={password}
            onChange={(next) => {
              setError(null);
              setPassword(next);
            }}
          />
        </Field>
        {error && (
          <p className="flex items-start gap-2 rounded-control bg-bad-soft px-2.5 py-2 text-sm text-bad">
            <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
            {error}
          </p>
        )}
      </form>
    </Modal>
  );
}
