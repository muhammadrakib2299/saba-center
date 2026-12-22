/**
 * What the member connected on center.sabamobela.com, brought to this PC (D259).
 *
 * The owner, 2026-12-09: "when user install exe then after login ... also need syncs the users
 * connceted the telegram and proxy data also so that user don't need connecte their accounts".
 * The PC asks center at the first sign-in and every ten minutes (`bring_connections`): a proxy
 * account arrives with its credentials; a Telegram account is signed in here through center's
 * approval, no code. An account with a cloud password asks for it once, here.
 *
 * Drawn on the setup's Telegram and proxy steps and on Connects. Nothing on the server copy,
 * which has them already.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type FromCenter as FromCenterState } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Button, Callout, SecretInput, problemOf } from "../../components/ui";
import { useLocalMode, useOnAServer } from "../account/session";
import { fromCenterLead } from "./fromCenterLead";

/** What one entry of the last pass says, in words. */
export function fromCenterWords(said: string): { text: string; tone: "good" | "info" | "bad" } {
  if (said === "connected") return { text: "connected from center", tone: "good" };
  if (said === "password_needed") return { text: "waiting for its cloud password", tone: "info" };
  if (said === "not_yet" || said === "later") return { text: "tried again shortly", tone: "info" };
  return { text: said.replace(/^failed: /, "not connected: "), tone: "bad" };
}

function PasswordRow({
  phone,
  loginId,
  hint,
  onDone,
}: {
  phone: string;
  loginId: string;
  hint: string;
  onDone: () => void;
}) {
  const [password, setPassword] = useState("");
  const submit = useMutation({
    mutationFn: () => api.sellerPassword(loginId, password),
    onSuccess: (signedIn) => {
      // What the connect dialog queues for an account it connects: its chats, buyer record,
      // prices and books, now.
      void api.startFirstSync(signedIn.phone ?? phone).catch(() => undefined);
      onDone();
    },
  });
  return (
    <form
      className="mt-3 space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (password) submit.mutate();
      }}
    >
      <p className="text-sm text-ink">
        +{phone} has a cloud password{hint ? ` (hint: ${hint})` : ""}. Enter it once to finish.
      </p>
      <div className="flex gap-2">
        <SecretInput
          value={password}
          onChange={setPassword}
          placeholder="Cloud password"
          autoComplete="off"
          aria-label={`Cloud password for +${phone}`}
        />
        <Button variant="primary" type="submit" loading={submit.isPending} disabled={!password}>
          Finish
        </Button>
      </div>
      {submit.isError ? (
        <p className="text-sm text-bad">{problemOf(submit.error)?.detail ?? "That did not work."}</p>
      ) : null}
    </form>
  );
}

export function FromCenter({ className }: { className?: string }) {
  const onAServer = useOnAServer();
  const localMode = useLocalMode();
  const queryClient = useQueryClient();
  const state = useQuery<FromCenterState>({
    queryKey: ["sellers-from-center"],
    queryFn: api.sellersFromCenter,
    enabled: !onAServer,
    refetchInterval: 3_000,
    retry: false,
  });
  const now = useMutation({
    mutationFn: api.sellersFromCenterNow,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["sellers-from-center"] }),
  });
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["sellers-from-center"] });
    void queryClient.invalidateQueries({ queryKey: ["sellers"] });
    void queryClient.invalidateQueries({ queryKey: ["onboarding"] });
    void queryClient.invalidateQueries({ queryKey: ["proxy-provider"] });
  };
  // A pass that brought something: the setup and Connects read it at once, not in 30 s.
  const passAt = state.data?.last_pass.at;
  useEffect(() => {
    if (passAt !== undefined) refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [passAt]);
  if (onAServer || !state.data) return null;

  const pass = state.data.last_pass;
  const entries = [
    ...Object.entries(pass.sellers ?? {}).map(([phone, said]) => ({ name: `+${phone}`, said })),
    ...Object.entries(pass.proxies ?? {}).map(([provider, said]) => ({ name: provider, said })),
  ];
  const asked = typeof pass.at === "number";
  const lead = fromCenterLead({ asked, brought: entries.length, localMode });

  return (
    <Callout tone="neutral" compact icon={<Icon.Refresh size={13} {...ICON} />} className={className}>
      <div className="space-y-1">
        <p className="font-medium text-ink">From center.sabamobela.com</p>
        {lead !== null ? (
          <p>{lead}</p>
        ) : (
          <ul className="space-y-0.5">
            {entries.map(({ name, said }) => {
              const words = fromCenterWords(said);
              return (
                <li key={name}>
                  <span className="text-ink">{name}</span>{" "}
                  <span className={words.tone === "bad" ? "text-bad" : words.tone === "good" ? "text-good" : ""}>
                    {words.text}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        {state.data.awaiting_password.map((waiting) => (
          <PasswordRow
            key={waiting.login_id}
            phone={waiting.phone}
            loginId={waiting.login_id}
            hint={waiting.hint}
            onDone={refresh}
          />
        ))}
        {/* Not in local mode (D261): center is the server that is not answering. */}
        {localMode ? null : (
          <Button variant="link" size="sm" loading={now.isPending} onClick={() => now.mutate()}>
            Check center again
          </Button>
        )}
      </div>
    </Callout>
  );
}
