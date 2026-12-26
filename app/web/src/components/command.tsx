/**
 * The command palette. Ctrl+K from anywhere.
 *
 * Two kinds of entry: places (every screen, every settings tab) and actions (start the
 * tour, lock, switch the theme). Type a phone number and the first result becomes
 * "search inventory for it". It is the keyboard's answer to the sidebar, and the fastest
 * way an operator who knows the app moves around it.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";

import { cx } from "./cx";
import * as Icon from "./icons";
import { ICON } from "./icons";
import { Kbd, isTypingTarget, useOutsidePress, useOverlayLayer } from "./ui";

export type Command = {
  id: string;
  label: string;
  hint?: string;
  icon?: ReactNode;
  group: "Go to" | "Actions" | "Search";
  keywords?: string;
  run: () => void;
};

export function CommandPalette({
  open,
  onClose,
  commands,
}: {
  open: boolean;
  onClose: () => void;
  commands: Command[];
}) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setQuery("");
      setCursor(0);
      setTimeout(() => input.current?.focus(), 10);
    }
  }, [open]);

  const results = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const digits = needle.replace(/[\s+\-().]/g, "");
    const list: Command[] = [];
    if (digits.length >= 4 && /^\d+$/.test(digits)) {
      list.push({
        id: "search-phone",
        label: `Find “${query.trim()}” in inventory`,
        hint: "Number or username",
        icon: <Icon.Search size={14} {...ICON} />,
        group: "Search",
        run: () => navigate(`/inventory?q=${encodeURIComponent(digits)}`),
      });
    } else if (needle && !commands.some((c) => c.label.toLowerCase().includes(needle))) {
      list.push({
        id: "search-any",
        label: `Search inventory for “${query.trim()}”`,
        icon: <Icon.Search size={14} {...ICON} />,
        group: "Search",
        run: () => navigate(`/inventory?q=${encodeURIComponent(query.trim())}`),
      });
    }
    const matched = needle
      ? commands.filter(
          (command) =>
            command.label.toLowerCase().includes(needle) ||
            (command.keywords ?? "").toLowerCase().includes(needle) ||
            (command.hint ?? "").toLowerCase().includes(needle),
        )
      : commands;
    return [...list, ...matched];
  }, [query, commands, navigate]);

  useEffect(() => setCursor(0), [query]);

  // On the overlay stack, so Escape closes the palette and not the drawer under it.
  useOverlayLayer(open, onClose);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setCursor((value) => Math.min(results.length - 1, value + 1));
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        setCursor((value) => Math.max(0, value - 1));
      } else if (event.key === "Enter") {
        const chosen = results[cursor];
        if (chosen) {
          event.preventDefault();
          onClose();
          chosen.run();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, results, cursor, onClose]);

  const outside = useOutsidePress(onClose);

  if (!open) return null;

  const groups = ["Search", "Go to", "Actions"] as const;

  return (
    <div
      className="scrim-in fixed inset-0 z-[80] flex items-start justify-center px-4 pt-[12vh]"
      style={{ background: "var(--scrim)" }}
      {...outside}
    >
      <div
        role="dialog"
        aria-label="Command palette"
        onClick={(event) => event.stopPropagation()}
        className="float dialog-in w-full max-w-[560px] overflow-hidden"
      >
        <div className="flex items-center gap-2.5 border-b border-line px-3.5">
          <Icon.Search size={16} {...ICON} className="shrink-0 text-faint" />
          <input
            ref={input}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Go to a screen, run an action, or type a number…"
            aria-label="Go to a screen, run an action, or find a number"
            className="h-[46px] w-full bg-transparent text-md text-ink outline-none placeholder:text-faint"
          />
          <Kbd>Esc</Kbd>
        </div>
        <div className="scroll-area max-h-[54vh] py-1.5">
          {results.length === 0 && (
            <p className="px-4 py-6 text-center text-base text-muted">Nothing matches.</p>
          )}
          {groups.map((group) => {
            const items = results.filter((command) => command.group === group);
            if (!items.length) return null;
            return (
              <div key={group} className="pb-1">
                <p className="px-3.5 pb-1 pt-2 text-xs font-medium text-faint">
                  {group}
                </p>
                {items.map((command) => {
                  const position = results.indexOf(command);
                  const active = position === cursor;
                  return (
                    <button
                      key={command.id}
                      type="button"
                      onMouseEnter={() => setCursor(position)}
                      onClick={() => {
                        onClose();
                        command.run();
                      }}
                      className={cx(
                        "flex w-full items-center gap-3 px-3.5 py-2 text-left",
                        active ? "bg-accent-soft" : "hover:bg-sunken",
                      )}
                    >
                      <span
                        className={cx(
                          "flex h-7 w-7 shrink-0 items-center justify-center rounded-control",
                          active ? "bg-accent text-accent-ink" : "bg-sunken text-muted",
                        )}
                      >
                        {command.icon ?? <Icon.ArrowRight size={14} {...ICON} />}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className={cx("block truncate text-base", active ? "text-accent" : "text-ink")}>
                          {command.label}
                        </span>
                        {command.hint && (
                          <span className="block truncate text-xs text-faint">{command.hint}</span>
                        )}
                      </span>
                      {active && <Kbd>↵</Kbd>}
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>
        <div className="flex items-center gap-3 border-t border-line bg-sunken px-3.5 py-1.5 text-xs text-faint">
          <span className="flex items-center gap-1">
            <Kbd>↑</Kbd>
            <Kbd>↓</Kbd> move
          </span>
          <span className="flex items-center gap-1">
            <Kbd>↵</Kbd> open
          </span>
          <span className="ml-auto">Ctrl+K opens this anywhere</span>
        </div>
      </div>
    </div>
  );
}

/** Ctrl+K / Cmd+K, ignoring the keystroke when typed into a field that wants it. */
export function useCommandHotkey(onOpen: () => void) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        onOpen();
      } else if (event.key === "/" && !isTypingTarget(event.target) && !event.ctrlKey) {
        const field = document.querySelector<HTMLInputElement>('input[placeholder][class*="pl-[28px]"]');
        if (field) {
          event.preventDefault();
          field.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onOpen]);
}
