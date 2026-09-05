/**
 * Becoming the owner: the fields, the readiness rule, and the dialog.
 *
 * Shared by three places that must agree on what an owner is made of — the first-run screen,
 * the banner across the shell, and the account page of a passphrase-only session, which is
 * where a person most naturally goes looking for "my account" and finds there is none yet.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import { Button, Callout, Field, Modal, cx, inputClass, problemOf } from "../../components/ui";

/** What the owner forms hold: the owner payload plus the repeated password. */
export type OwnerForm = {
  username: string;
  full_name: string;
  email: string;
  phone: string;
  password: string;
  confirm: string;
};

export const EMPTY_OWNER: OwnerForm = {
  username: "",
  full_name: "",
  email: "",
  phone: "",
  password: "",
  confirm: "",
};

export function ownerReady(value: OwnerForm): boolean {
  return (
    value.username.trim().length >= 3 &&
    value.email.includes("@") &&
    value.phone.trim().length >= 3 &&
    value.password.length >= 10 &&
    value.confirm === value.password
  );
}

/** The owner's own details: the same six fields on first run and on a claim. */
export function OwnerFields({
  value,
  onChange,
}: {
  value: OwnerForm;
  onChange: (next: OwnerForm) => void;
}) {
  const mismatch = value.confirm.length > 0 && value.confirm !== value.password;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Username" hint="3–32 characters. You sign in with it.">
        <input
          className={cx(inputClass, "font-mono")}
          autoComplete="username"
          value={value.username}
          onChange={(event) => onChange({ ...value, username: event.target.value })}
        />
      </Field>
      <Field label="Full name">
        <input
          className={inputClass}
          autoComplete="name"
          value={value.full_name}
          onChange={(event) => onChange({ ...value, full_name: event.target.value })}
        />
      </Field>
      <Field label="Email" hint="Also signs you in.">
        <input
          className={inputClass}
          type="email"
          autoComplete="email"
          value={value.email}
          onChange={(event) => onChange({ ...value, email: event.target.value })}
        />
      </Field>
      <Field label="Phone" hint="With the country code, like +44 7911 123456.">
        <input
          className={cx(inputClass, "font-mono")}
          autoComplete="tel"
          value={value.phone}
          onChange={(event) => onChange({ ...value, phone: event.target.value })}
        />
      </Field>
      <Field label="Password" hint="At least 10 characters with a letter and a digit.">
        <input
          className={inputClass}
          type="password"
          autoComplete="new-password"
          value={value.password}
          onChange={(event) => onChange({ ...value, password: event.target.value })}
        />
      </Field>
      <Field label="Password, again" error={mismatch ? "These do not match." : null}>
        <input
          className={cx(inputClass, mismatch && "border-bad")}
          type="password"
          autoComplete="new-password"
          value={value.confirm}
          onChange={(event) => onChange({ ...value, confirm: event.target.value })}
        />
      </Field>
    </div>
  );
}

/** Become the owner of an installation that has a vault and nobody. */
export function ClaimDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [owner, setOwner] = useState(EMPTY_OWNER);
  const claim = useMutation({
    mutationFn: () =>
      api.claim({
        username: owner.username,
        email: owner.email,
        phone: owner.phone,
        password: owner.password,
        full_name: owner.full_name,
      }),
    onSuccess: () => {
      toast.success(
        "You are the owner",
        "From now on, sign in with your username or email and password.",
      );
      onClose();
      queryClient.invalidateQueries();
    },
    onError: (error) => toast.error("Not created", problemOf(error)?.detail),
  });
  const ready = ownerReady(owner);
  return (
    <Modal
      title="Create the owner account"
      icon={<Icon.Account size={16} {...ICON} />}
      onClose={onClose}
      width="lg"
      footer={
        <>
          <Button onClick={onClose}>Not now</Button>
          <Button
            variant="primary"
            loading={claim.isPending}
            disabled={!ready}
            onClick={() => claim.mutate()}
          >
            Become the owner
          </Button>
        </>
      }
    >
      <Callout tone="info" compact className="mb-4">
        The passphrase keeps its job: it unlocks the vault. What changes is that every sign-in
        names a person, every action is written down under that name, and you can add others
        with less than full access. Any second factor you set up moves onto this account.
      </Callout>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) claim.mutate();
        }}
      >
        <OwnerFields value={owner} onChange={setOwner} />
      </form>
    </Modal>
  );
}
