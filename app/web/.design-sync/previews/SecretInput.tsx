import { useState } from "react";
import { Field, SecretInput } from "tgsell-ui";

export const Masked = () => {
  const [key, setKey] = useState("marble-otter-lantern-42");
  return (
    <div className="max-w-xs">
      <Field label="Vault key" hint="Five wrong attempts lock the vault for an hour.">
        <SecretInput value={key} onChange={setKey} capsHint autoComplete="off" />
      </Field>
    </div>
  );
};

/** Revealed from the start: a password the owner types in order to hand it over. */
export const Revealed = () => {
  const [password, setPassword] = useState("hand-over-7731");
  return (
    <div className="max-w-xs">
      <Field label="Cloud password for the buyer">
        <SecretInput value={password} onChange={setPassword} defaultShown />
      </Field>
    </div>
  );
};
