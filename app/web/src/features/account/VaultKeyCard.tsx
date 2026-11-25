/**
 * The vault's recovery key, for an owner: make a new one (**D127**).
 *
 * The recovery key is the vault's passphrase. It is shown once, to whoever makes the vault, and
 * nothing keeps it — so it is lost like anything shown once, and on the server the person it
 * was shown to had not written it down. An owner, with their password again (the rule the PIN
 * has: a screen found unattended must not be able to mint the key to everything), is given a
 * new one, and the one before stops opening this vault.
 *
 * It is wrapped from memory, so it needs the vault open — which it is, for anybody looking at
 * this card. And it is not a new vault: every password that opened it still does, and a backup
 * made before today still opens with the key it was made under. The card says both.
 *
 * **Saved is the server's fact** (D239). *I have saved it* tells it. A dialog closed before that,
 * or a window that crashed, leaves the server waiting to be told: the card says so while it waits,
 * and the gate asks at the next sign-in.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Session } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import {
  Button,
  Callout,
  Checkbox,
  CopyButton,
  Field,
  Modal,
  Panel,
  SecretInput,
  problemOf,
} from "../../components/ui";
import { unsavedKeyLead } from "./recoveryKey";
import { useCan } from "./session";

export function VaultKeyCard() {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const unsaved = useCan().session?.recovery_key_unsaved ?? null;
  const saidSaved = useMutation({
    mutationFn: api.recoveryKeySaved,
    onSuccess: (next: Session) => queryClient.setQueryData(["session"], next),
  });

  return (
    // Across both columns, like the sessions under it: a third card would leave a hole beside it.
    <Panel title="Vault key" icon={<Icon.Vault size={13} {...ICON} />} className="lg:col-span-2">
      <p className="text-base text-muted">
        The recovery key opens the vault when no password can. It is shown once and kept nowhere
      </p>
      <p className="mt-2 text-sm text-faint">
        Lost, or seen by somebody else? Make a new one: the old one stops opening this vault
      </p>
      {unsaved && !open ? (
        <div role="status" className="mt-3">
          <Callout tone="warn" compact icon={<Icon.Alert size={14} {...ICON} />}>
            {unsavedKeyLead(unsaved)} Make a new one, or say you saved it.
          </Callout>
        </div>
      ) : null}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button onClick={() => setOpen(true)}>Make a new vault key</Button>
        {unsaved ? (
          <Button variant="ghost" loading={saidSaved.isPending} onClick={() => saidSaved.mutate()}>
            I saved it somewhere safe
          </Button>
        ) : null}
      </div>
      {saidSaved.error ? (
        <p className="mt-2 text-sm text-bad">
          {problemOf(saidSaved.error)?.detail ?? "That did not go through. Try again."}
        </p>
      ) : null}
      {open && <NewVaultKeyDialog onClose={() => setOpen(false)} />}
    </Panel>
  );
}

function NewVaultKeyDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  // *I have saved it* is told to the server before the dialog goes (D239): a new key is
  // unsaved there until somebody says otherwise.
  const done = useMutation({
    mutationFn: api.recoveryKeySaved,
    onSuccess: (next: Session) => {
      queryClient.setQueryData(["session"], next);
      onClose();
    },
    onError: (err) => setError(problemOf(err)?.detail ?? "That did not go through. Try again"),
  });

  const make = useMutation({
    mutationFn: () => api.newRecoveryKey(password),
    onSuccess: (answer) => {
      setPassword("");
      setError(null);
      setMade(answer.recovery_key);
    },
    onError: (err) => {
      setPassword("");
      setError(problemOf(err)?.detail ?? "That did not work");
    },
  });

  if (made !== null) {
    return (
      <Modal
        width="sm"
        title="Your new vault key"
        icon={<Icon.Vault size={16} {...ICON} />}
        onClose={onClose}
        footer={
          <Button
            variant="primary"
            disabled={!saved}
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
          <div className="flex items-center gap-1 rounded-control border border-line bg-sunken py-2 pl-3 pr-1.5">
            {/* Wraps between the groups, never inside one, as on the first run's screen. */}
            <p
              className="min-w-0 flex-1 select-all font-mono text-md tracking-wider text-ink"
              aria-label="Recovery key"
            >
              {made.split("-").map((group, index, groups) => (
                <span key={index} className="inline-block whitespace-nowrap">
                  {group}
                  {index < groups.length - 1 ? "-" : ""}
                </span>
              ))}
            </p>
            <CopyButton value={made} label="Copy" size="md" />
          </div>
          <Callout tone="warn" compact icon={<Icon.Alert size={14} {...ICON} />}>
            Shown once. The old key no longer opens this vault; a backup made before now still
            opens with the old one, or with an owner's password
          </Callout>
          <Checkbox checked={saved} onChange={setSaved} label="I saved it somewhere safe" />
          {error && (
            <p className="flex items-start gap-2 rounded-control bg-bad-soft px-2.5 py-2 text-sm text-bad">
              <Icon.Alert size={13} {...ICON} className="mt-px shrink-0" />
              {error}
            </p>
          )}
        </div>
      </Modal>
    );
  }

  const ready = password.length > 0;
  return (
    <Modal
      width="sm"
      title="Make a new vault key"
      icon={<Icon.Vault size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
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
        A new recovery key is made and shown once. The one you have now stops opening this vault;
        every password that opens it still does
      </p>
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) make.mutate();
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
