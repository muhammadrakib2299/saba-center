/**
 * The frame every first-run screen stands in: the brand at the top, then a title and the step in
 * hand (journey.ts).
 *
 * One frame, so sign-in, the vault, the recovery key, the PIN and the two connections read as one
 * road rather than five unrelated pages. The five-step strip and the "STEP n OF 5" eyebrow were
 * taken off on 2026-11-13 (the operator: remove them) — the screens say enough on their own.
 * The brand plays its welcome the first time it is drawn (`BrandIntro`).
 *
 * It is laid out like sabamobela.com's sign-in and register pages (2026-11-13): no card adrift
 * on the page, but a 620px column on the paper itself — the brand and a hairline above, an
 * eyebrow in accent capitals, a heavy display-face title, the form, a hairline below. Rules it
 * keeps, from the operator: no gradients; icons for actions wherever an icon is clear, each with
 * its name on hover and focus; a title of a word or three and at most one short line under it.
 * The step rises in when it changes and not otherwise, and not at all for a person who has asked
 * their system for less motion (`.rise` honours that).
 */

import type { ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BrandIntro } from "../../components/motion";
import { IconButton } from "../../components/ui";
import type { JourneyKey } from "./journey";

export function JourneyFrame({
  step,
  icon,
  title,
  lead,
  actions,
  children,
}: {
  step: JourneyKey;
  /** Beside the title; left off where the step draws its own (Ready's check). */
  icon?: ReactNode;
  title: string;
  /** One short line, if any. */
  lead?: ReactNode;
  /** Icon buttons for the top bar — help, sign out. */
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="scroll-area flex h-full select-none flex-col overflow-y-auto bg-app">
      <div className="mx-auto flex w-full max-w-[620px] flex-1 flex-col px-5 sm:px-0">
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-ink">
          <BrandIntro className="text-lg text-ink" />
          <div className="flex items-center gap-1">{actions}</div>
        </header>

        <main key={step} className="rise mt-12 pb-10">
          <div className="flex items-center gap-3">
            <h1 className="font-display text-4xl font-extrabold tracking-tight text-ink">{title}</h1>
            {icon && (
              <span className="text-muted [&_svg]:size-5" aria-hidden="true">
                {icon}
              </span>
            )}
          </div>
          {lead && <p className="mt-2 text-md text-muted">{lead}</p>}
          <div className="mt-6 border-t border-line pt-6">{children}</div>
        </main>
      </div>
    </div>
  );
}

/** The step's one line of help, on hover and focus — kept off the page so the page stays short. */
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
