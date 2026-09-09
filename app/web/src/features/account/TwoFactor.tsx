/**
 * Two-factor authentication — the signed-in person's own second factor.
 *
 * Moved here from Site Settings on 2026-09-05, when a session started naming a person. A
 * second factor was installation-wide because the sign-in was; now that each person signs in
 * as themselves, the factor is theirs, sealed on their own row, and set up from their own
 * account page. The flow itself is unchanged: a secret, its QR, ten recovery codes shown once,
 * and nothing sealed until the authenticator proves a code.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { TwoFactorSetup } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Checkbox,
  ConfirmDialog,
  Panel,
  Pill,
  SecretInput,
  SkeletonText,
  cx,
  inputClass,
  problemOf,
} from "../../components/ui";
import { useCan } from "./session";

export function TwoFactorCard() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const status = useQuery({ queryKey: ["twofa"], queryFn: api.twofaStatus });
  const [setup, setSetup] = useState<TwoFactorSetup | null>(null);
  const [code, setCode] = useState("");
  const [confirmDisable, setConfirmDisable] = useState(false);
  // A person's factor is set up and turned off with their password in hand — a session alone
  // could otherwise enrol a phone they do not hold, or strip the protection silently. The
  // passphrase-only session of an unclaimed installation has no password to give.
  const { user } = useCan();
  const needsPassword = user !== null;
  const [password, setPassword] = useState("");
  const [askPassword, setAskPassword] = useState(false);

  const begin = useMutation({
    mutationFn: () => api.twofaSetup(needsPassword ? password : undefined),
    onSuccess: (result) => {
      setCode("");
      setPassword("");
      setAskPassword(false);
      setSetup(result);
    },
    onError: (error) => toast.error("Could not start setup", problemOf(error)?.detail),
  });
  const confirm = useMutation({
    mutationFn: () => api.twofaConfirm(setup!.pending_id, code.trim()),
    onSuccess: () => {
      toast.success("Two-factor is on", "You will be asked for a code the next time you sign in.");
      setSetup(null);
      setCode("");
      queryClient.invalidateQueries({ queryKey: ["twofa"] });
      queryClient.invalidateQueries({ queryKey: ["session"] });
      queryClient.invalidateQueries({ queryKey: ["me"] });
    },
    onError: (error) => toast.error("That code did not match", problemOf(error)?.detail),
  });
  const disable = useMutation({
    mutationFn: () => api.twofaDisable(needsPassword ? password : undefined),
    onSuccess: () => {
      toast.success("Two-factor is off", "Signing in is back to your password alone.");
      setConfirmDisable(false);
      setPassword("");
      queryClient.invalidateQueries({ queryKey: ["twofa"] });
      queryClient.invalidateQueries({ queryKey: ["session"] });
      queryClient.invalidateQueries({ queryKey: ["me"] });
    },
    onError: (error) => toast.error("Could not turn it off", problemOf(error)?.detail),
  });

  const enrolled = status.data?.enrolled;

  return (
    <Panel title="Two-factor authentication" icon={<Icon.Lock size={13} {...ICON} />} rise={1}>
      <p className="text-[12px] leading-relaxed text-muted">
        A second step after your password: a 6-digit code from an authenticator app (Google
        Authenticator, Authy, 1Password). Someone who learns your password still cannot sign in
        as you without your phone.
      </p>

      {status.isLoading ? (
        <SkeletonText lines={3} />
      ) : enrolled && !setup ? (
        <div className="mt-3 flex items-center gap-2.5 rounded-[7px] bg-good-soft px-3.5 py-3">
          <Icon.Check size={16} {...ICON} className="shrink-0 text-good" />
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-2 text-[13px] font-semibold text-good">
              On <Pill kind="plain" tone="good" value="Active" />
            </p>
            <p className="text-[11.5px] text-muted">
              {status.data?.recovery_codes_left ?? "—"} recovery code
              {status.data?.recovery_codes_left === 1 ? "" : "s"} left.
            </p>
          </div>
          <Button variant="ghost" onClick={() => setConfirmDisable(true)}>
            Turn off
          </Button>
        </div>
      ) : setup ? (
        <Enrolling
          setup={setup}
          code={code}
          onCode={setCode}
          confirming={confirm.isPending}
          onConfirm={() => confirm.mutate()}
          onCancel={() => setSetup(null)}
        />
      ) : (
        <div className="mt-3 flex items-center gap-2.5 rounded-[7px] bg-warn-soft px-3.5 py-3">
          <Icon.Alert size={16} {...ICON} className="shrink-0 text-warn" />
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-2 text-[13px] font-semibold text-warn">
              Off <Pill kind="plain" tone="warn" value="Inactive" />
            </p>
            <p className="text-[11.5px] text-muted">Your password alone signs you in.</p>
          </div>
          {needsPassword && askPassword ? (
            <form
              className="flex flex-wrap items-center gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                if (password) begin.mutate();
              }}
            >
              <SecretInput
                autoComplete="current-password"
                className="h-[32px] w-[180px]"
                value={password}
                onChange={setPassword}
              />
              <Button
                variant="primary"
                type="submit"
                loading={begin.isPending}
                disabled={!password}
              >
                Continue
              </Button>
              <Button
                variant="ghost"
                type="button"
                onClick={() => {
                  setAskPassword(false);
                  setPassword("");
                }}
              >
                Cancel
              </Button>
            </form>
          ) : (
            <Button
              variant="primary"
              loading={begin.isPending}
              onClick={() => (needsPassword ? setAskPassword(true) : begin.mutate())}
            >
              <Icon.Lock size={12} {...ICON} />
              Set up
            </Button>
          )}
        </div>
      )}

      {confirmDisable && (
        <ConfirmDialog
          title="Turn off two-factor?"
          tone="danger"
          icon={<Icon.Lock size={16} {...ICON} />}
          body={
            <>
              Signing in will go back to your password alone. You can set it up again at any
              time.
              {needsPassword && (
                <label className="mt-3 block text-[11.5px] text-muted">
                  Your password, to confirm it is you
                  <SecretInput
                    autoComplete="current-password"
                    className="mt-1"
                    value={password}
                    onChange={setPassword}
                  />
                </label>
              )}
            </>
          }
          confirmLabel="Turn off"
          cancelLabel="Keep it on"
          loading={disable.isPending}
          onConfirm={() => disable.mutate()}
          onCancel={() => {
            setConfirmDisable(false);
            setPassword("");
          }}
        />
      )}
    </Panel>
  );
}

function Enrolling({
  setup,
  code,
  onCode,
  confirming,
  onConfirm,
  onCancel,
}: {
  setup: TwoFactorSetup;
  code: string;
  onCode: (next: string) => void;
  confirming: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const [savedCodes, setSavedCodes] = useState(false);
  return (
    <div className="mt-4 space-y-4">
      <ol className="space-y-4">
        <li>
          <p className="text-[12.5px] font-semibold text-ink">
            1 &middot; Scan this in your authenticator app
          </p>
          <div className="mt-2 flex flex-wrap items-start gap-4">
            <div
              className="shrink-0 rounded-[8px] border border-line bg-white p-2"
              // The QR is a self-contained SVG string from the server — no external fetch.
              dangerouslySetInnerHTML={{ __html: setup.qr_svg }}
            />
            <div className="min-w-0 flex-1">
              <p className="text-[11.5px] text-muted">Can't scan? Enter this key by hand:</p>
              <code className="mt-1 block break-all rounded bg-sunken px-2 py-1.5 font-mono text-[12px] text-ink">
                {setup.secret}
              </code>
            </div>
          </div>
        </li>

        <li>
          <p className="text-[12.5px] font-semibold text-ink">2 &middot; Save your recovery codes</p>
          <p className="text-[11.5px] text-muted">
            Use one of these to get in if you lose your phone. Each works once. This is the only
            time they are shown.
          </p>
          <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 rounded-[7px] border border-line bg-sunken px-3 py-2.5 font-mono text-[12.5px] text-ink">
            {setup.recovery_codes.map((rc: string) => (
              <span key={rc} className="font-mono tabular-nums">
                {rc}
              </span>
            ))}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                void navigator.clipboard
                  ?.writeText(setup.recovery_codes.join("\n"))
                  .catch(() => undefined)
              }
            >
              <Icon.Copy size={11} {...ICON} />
              Copy
            </Button>
            <Checkbox
              checked={savedCodes}
              onChange={setSavedCodes}
              label="I have saved these codes"
            />
          </div>
        </li>

        <li>
          <p className="text-[12.5px] font-semibold text-ink">3 &middot; Enter the code to confirm</p>
          <form
            className="mt-2 flex flex-wrap items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (savedCodes && code.trim().length >= 6) onConfirm();
            }}
          >
            <input
              inputMode="numeric"
              autoComplete="one-time-code"
              placeholder="123456"
              className={cx(
                inputClass,
                "h-[38px] w-[140px] text-center font-mono text-[15px] tracking-[0.3em]",
              )}
              value={code}
              onChange={(event) => onCode(event.target.value)}
            />
            <Button
              variant="primary"
              type="submit"
              loading={confirming}
              disabled={!savedCodes || code.trim().length < 6}
            >
              Turn on
            </Button>
            <Button variant="ghost" type="button" onClick={onCancel}>
              Cancel
            </Button>
          </form>
          {!savedCodes && (
            <p className="mt-1.5 text-[11px] text-warn">Save your recovery codes first.</p>
          )}
        </li>
      </ol>
    </div>
  );
}
