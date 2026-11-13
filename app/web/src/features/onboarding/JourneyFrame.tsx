/**
 * The frame every first-run screen stands in: the name at the top, the whole journey under it,
 * and one card with the step in hand (journey.ts).
 *
 * One frame, so sign-in, the vault, the recovery key, the PIN and the two connections read as one
 * road rather than five unrelated pages. The strip always shows all five steps — where you are,
 * what is behind you (ticked), what is left — because a person who can see the end of a setup
 * finishes it.
 *
 * Rules it keeps, from the operator (2026-11-13): no gradients; icons for actions wherever an
 * icon is clear, each with its name on hover and focus; a title of a word or three and at most one
 * short line under it. The card rises in when the step changes and not otherwise, and not at all
 * for a person who has asked their system for less motion (`.rise` honours that).
 */

import type { ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import { BrandWord } from "../../components/brand";
import { cx } from "../../components/cx";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { Stepper } from "../../components/stepper";
import { IconButton } from "../../components/ui";
import { JOURNEY, journeyIndex, type JourneyKey } from "./journey";

export function JourneyFrame({
  step,
  icon,
  title,
  lead,
  actions,
  wide = false,
  children,
}: {
  step: JourneyKey;
  icon: ReactNode;
  title: string;
  /** One short line, if any. */
  lead?: ReactNode;
  /** Icon buttons for the top bar — help, sign out. */
  actions?: ReactNode;
  /** The setup steps carry a little more than a form; they get a wider card. */
  wide?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="flex h-full select-none flex-col bg-app">
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-line bg-surface px-5 sm:px-8">
        <BrandWord className="text-lg text-ink" />
        <div className="flex items-center gap-1">{actions}</div>
      </header>

      <div className="scroll-area flex flex-1 flex-col items-center overflow-y-auto px-4 py-8 sm:px-6">
        <nav aria-label="Setup progress" className="w-full max-w-[640px]">
          <Stepper steps={[...JOURNEY]} current={journeyIndex(step)} />
        </nav>

        <main
          key={step}
          className={cx(
            "rise mt-8 w-full rounded-float border border-line bg-surface p-6 shadow-pop sm:p-8",
            wide ? "max-w-[560px]" : "max-w-[440px]",
          )}
        >
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-control bg-accent-soft text-accent">
              {icon}
            </span>
            <div className="min-w-0">
              <h1 className="text-lg font-semibold leading-tight text-ink">{title}</h1>
              {lead && <p className="mt-0.5 text-sm text-muted">{lead}</p>}
            </div>
          </div>
          <div className="mt-6">{children}</div>
        </main>
      </div>
    </div>
  );
}

/** The step's one line of help, on hover and focus — kept off the card so the card stays short. */
export function JourneyHelp({ tip }: { tip: string }) {
  return (
    <IconButton label="Help" title={tip}>
      <Icon.Help {...ICON} />
    </IconButton>
  );
}

/** Leave the journey: sign out, and the first step draws again. */
export function JourneySignOut({ label = "Sign out" }: { label?: string }) {
  const queryClient = useQueryClient();
  const signOut = useMutation({
    mutationFn: api.logout,
    onSettled: () => queryClient.invalidateQueries(),
  });
  return (
    <IconButton label={label} disabled={signOut.isPending} onClick={() => signOut.mutate()}>
      <Icon.LogOut {...ICON} />
    </IconButton>
  );
}
