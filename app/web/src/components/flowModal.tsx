import type { ReactNode } from "react";

import * as Icon from "./icons";
import { ICON } from "./icons";
import { Stepper } from "./stepper";
import { Modal } from "./ui";

/**
 * A connect flow, drawn one way — *Connect a Telegram account* and *Connect a proxy account*
 * both (2026-11-09): the dialog, a step strip that never changes length, the error said above
 * the step it belongs to, then the step. The footer is the step's own buttons.
 */
export function FlowModal({
  title,
  subtitle,
  icon,
  steps,
  current,
  error,
  footer,
  onClose,
  width = "md",
  dismissible = true,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  icon?: ReactNode;
  /** The labels, in order; the strip keeps its length whatever the flow skips. */
  steps: string[];
  /** Zero-based index of the step in progress; `steps.length` means every step is done. */
  current: number;
  error?: string | null;
  footer: ReactNode;
  onClose: () => void;
  width?: "sm" | "md" | "lg";
  /** As the `Modal`'s: `false` while a stray click or Escape would lose the step in hand. */
  dismissible?: boolean;
  children: ReactNode;
}) {
  return (
    <Modal
      title={title}
      subtitle={subtitle}
      icon={icon}
      onClose={onClose}
      width={width}
      footer={footer}
      dismissible={dismissible}
    >
      <Stepper className="mb-5" steps={steps.map((label) => ({ label }))} current={current} />
      {error && (
        <p role="alert" className="mb-4 flex items-start gap-2 rounded-control bg-bad-soft px-3 py-2 text-base text-bad">
          <Icon.Alert size={14} {...ICON} className="mt-px shrink-0" />
          <span>{error}</span>
        </p>
      )}
      {children}
    </Modal>
  );
}
