/**
 * The frame every first-run screen stands in: a top bar, the step in hand in the middle of the
 * window, and an optional line at the foot (journey.ts).
 *
 * One frame, so sign-in, the vault, the recovery key, the PIN and the two connections read as one
 * road rather than five unrelated pages. The five-step strip and the "STEP n OF 5" eyebrow were
 * taken off on 2026-11-13 (the operator: remove them) — the screens say enough on their own.
 * The brand plays its welcome the first time it is drawn (`BrandIntro`).
 *
 * **Laid out as sabamobela.com's sign-in is** (2026-11-23, the owner: "need fix the UI layout
 * positions"). It was a 620px column pinned to the top of the window: on a desktop window the
 * form filled the top third, every field ran 620px wide, and the rest of the window stood empty.
 * Now, as on the website: the brand and a hairline across the top, the step **centred in the
 * window** in a column as wide as a form wants (400px; 560px for the setup steps, whose choices
 * sit side by side), and a hairline and one quiet line at the foot when the screen has one.
 * Rules it keeps, from the operator: no gradients; icons for actions wherever an icon is clear,
 * each with its name on hover and focus; a title of a word or three and at most one short line
 * under it. The step rises in when it changes and not otherwise, and not at all for a person
 * who has asked their system for less motion (`.rise` honours that).
 */

import type { ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { BrandIntro } from "../../components/motion";
import { Dropdown, IconButton, cx } from "../../components/ui";
import type { JourneyKey } from "./journey";

export function JourneyFrame({
  step,
  view,
  title,
  lead,
  actions,
  width = "form",
  footer,
  children,
}: {
  step: JourneyKey;
  /** A finer name for what is drawn, within one step — the sign-in's two screens. The step
   *  rises in again when it changes. */
  view?: string;
  title: string;
  /** One short line, if any. */
  lead?: ReactNode;
  /** Icon buttons for the top bar — help, sign out. */
  actions?: ReactNode;
  /** `form` for a sign-in's fields, `wide` for the setup steps' side-by-side choices. */
  width?: "form" | "wide";
  /** One quiet line at the foot of the window. */
  footer?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="scroll-area flex h-full select-none flex-col overflow-y-auto bg-app">
      <div className="mx-auto flex min-h-full w-full max-w-[1120px] flex-col px-5 sm:px-10">
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-line-strong">
          <BrandIntro className="text-lg text-ink" />
          <div className="flex items-center gap-1">{actions}</div>
        </header>

        <main className="flex flex-1 flex-col justify-center py-10">
          <div
            key={view ?? step}
            className={cx("rise mx-auto w-full", width === "wide" ? "max-w-[560px]" : "max-w-[400px]")}
          >
            <h1 className="font-display text-4xl font-extrabold leading-tight tracking-tight text-ink">
              {title}
            </h1>
            {lead && <p className="mt-1.5 text-md text-muted">{lead}</p>}
            <div className="mt-7">{children}</div>
          </div>
        </main>

        {footer && (
          <footer className="flex min-h-14 shrink-0 items-center border-t border-line py-3 text-sm text-muted">
            {footer}
          </footer>
        )}
      </div>
    </div>
  );
}

/**
 * The step's help, kept off the page so the page stays short — and opened by a click (the
 * sign-in review's SI6). It was a hover tip on a button with no click of its own: a press hid the
 * tip and nothing else happened, on the one piece of help on the first screen. Now the `?` opens
 * a small panel of its own, and Escape, a press elsewhere or the `?` again closes it. Hovering
 * names the button, as every icon button's tip does.
 */
export function JourneyHelp({ tip }: { tip: ReactNode }) {
  return (
    <Dropdown
      menu={false}
      label="Help"
      width={300}
      trigger={({ open, toggle }) => (
        <IconButton label="Help" active={open} onClick={toggle}>
          <Icon.Help {...ICON} />
        </IconButton>
      )}
    >
      {() => <p className="px-3.5 py-3 text-sm leading-relaxed text-ink">{tip}</p>}
    </Dropdown>
  );
}

/** Leave the journey: sign out, and the first step draws again. */
export function JourneySignOut({
  label = "Sign out",
  onSignOut,
}: {
  label?: string;
  /** Told first, so a screen that goes can tell leaving on purpose from being taken away. */
  onSignOut?: () => void;
}) {
  const queryClient = useQueryClient();
  const signOut = useMutation({
    mutationFn: api.logout,
    onSettled: () => queryClient.invalidateQueries(),
  });
  return (
    <IconButton
      label={label}
      disabled={signOut.isPending}
      onClick={() => {
        onSignOut?.();
        signOut.mutate();
      }}
    >
      <Icon.LogOut {...ICON} />
    </IconButton>
  );
}
