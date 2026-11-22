/**
 * A short secret typed one digit at a time: the authenticator code (six) and the PIN (five).
 *
 * Drawn as boxes, one per digit, so a person sees how many are wanted and how many are in —
 * the sign-in's second step and the welcome-back PIN (D207, D208). Under the boxes is one real
 * input, transparent and as large as they are: the keyboard, paste ("123 456" from an
 * authenticator), Backspace and the browser's one-time-code fill all work on it as on any field,
 * and the boxes only draw what it holds. The same arrangement the locked screen's PIN uses.
 *
 * A code is shown as it is typed: it is read off a phone, and a wrong digit should be seen. A PIN
 * is drawn as dots. Full, it calls `onComplete` once, so the form needs no button press.
 */

import { useState } from "react";

import { cx } from "../../components/ui";

export function DigitCells({
  length,
  value,
  onChange,
  onComplete,
  masked = false,
  label,
  autoFocus = false,
  disabled = false,
  invalid = false,
  autoComplete = "off",
  id,
  "aria-describedby": describedBy,
  "aria-invalid": ariaInvalid,
}: {
  length: number;
  value: string;
  onChange: (next: string) => void;
  /** Called once, when the last box is filled. */
  onComplete?: (full: string) => void;
  /** Dots instead of digits: a PIN. */
  masked?: boolean;
  /** The input's name for a screen reader, where no `<label>` names it. */
  label?: string;
  autoFocus?: boolean;
  disabled?: boolean;
  invalid?: boolean;
  autoComplete?: string;
  /** Set by `Field`, which points its `<label>` here. */
  id?: string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean;
}) {
  const bad = invalid || ariaInvalid === true;
  const [focused, setFocused] = useState(autoFocus);
  // A six-digit code reads as two threes, the way authenticators print it.
  const split = length === 6 ? 3 : -1;

  return (
    <div className="relative inline-flex w-full max-w-full">
      <div aria-hidden="true" className="flex w-full items-center gap-2">
        {Array.from({ length }).map((_, index) => {
          const digit = value[index];
          const active = focused && !disabled && index === Math.min(value.length, length - 1);
          return (
            <span
              key={index}
              className={cx(
                "motion-fast flex h-[52px] min-w-0 flex-1 items-center justify-center rounded-control border bg-sunken font-mono text-xl font-semibold text-ink transition-colors",
                index === split && "ml-3",
                bad
                  ? "border-bad"
                  : active
                    ? "border-accent shadow-[0_0_0_1px_var(--c-accent)]"
                    : digit
                      ? "border-line-strong"
                      : "border-line",
              )}
            >
              {digit ? (
                masked ? (
                  <span className="h-2.5 w-2.5 rounded-full bg-ink" />
                ) : (
                  digit
                )
              ) : active ? (
                <span className="caret h-5 w-px bg-accent" />
              ) : null}
            </span>
          );
        })}
      </div>
      <input
        id={id}
        type="text"
        inputMode="numeric"
        pattern="[0-9]*"
        autoComplete={autoComplete}
        autoFocus={autoFocus}
        spellCheck={false}
        disabled={disabled}
        aria-label={label}
        aria-describedby={describedBy}
        aria-invalid={bad || undefined}
        maxLength={length + 8 /* room for the spaces a pasted code carries */}
        value={value}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        onChange={(event) => {
          const next = event.target.value.replace(/\D/g, "").slice(0, length);
          onChange(next);
          if (next.length === length && value.length !== length) onComplete?.(next);
        }}
        className="absolute inset-0 h-full w-full cursor-text opacity-0 disabled:cursor-not-allowed"
      />
    </div>
  );
}
