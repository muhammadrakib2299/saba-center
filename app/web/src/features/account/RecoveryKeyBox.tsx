/**
 * The recovery key, and the three ways to keep it: copy, download, print (D112, D127).
 *
 * One box for the two places a key is shown — the first run's *Save your recovery key* and an
 * owner's *Your new recovery key* — so both offer the same three. The dialog offered *Copy* alone,
 * to the person most likely to be there: one whose key had been seen, and whose old key stopped
 * working the moment the new one was made (A4).
 *
 * **Each says what it did** (A11). *Copy* by its own icon. *Download* and *Print* in a line under
 * the key: a downloaded file sits in plain text on a PC, very likely the one it opens, so the
 * line says to move it; and a print window that never opened used to look exactly like one that
 * did.
 */

import { useState } from "react";

import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { CopyButton, IconButton, cx } from "../../components/ui";
import { AFTER_DOWNLOAD, afterPrint, downloadRecoveryKey, printRecoveryKey } from "./recoveryKey";

export function RecoveryKeyBox({
  recoveryKey,
  madeAt,
}: {
  recoveryKey: string;
  /** When the server made it: what the file and the printout say, to the minute. */
  madeAt: string | null;
}) {
  const [said, setSaid] = useState<string | null>(null);

  return (
    <div>
      <div className="flex items-center gap-1 rounded-control border border-line bg-sunken py-2 pl-3 pr-1.5">
        {/* Wraps between the groups, never inside one: a group split over two lines is a group
            copied wrong by hand. */}
        <p
          className="min-w-0 flex-1 select-all font-mono text-md tracking-wider text-ink"
          aria-label="Recovery key"
        >
          {recoveryKey.split("-").map((group, index, groups) => (
            <span key={index} className="inline-block whitespace-nowrap">
              {group}
              {index < groups.length - 1 ? "-" : ""}
            </span>
          ))}
        </p>
        <CopyButton value={recoveryKey} label="Copy" size="md" />
        <IconButton
          label="Download"
          onClick={() => {
            downloadRecoveryKey(recoveryKey, madeAt);
            setSaid(AFTER_DOWNLOAD);
          }}
        >
          <Icon.Download {...ICON} />
        </IconButton>
        <IconButton
          label="Print"
          onClick={() => {
            setSaid(null);
            void printRecoveryKey(recoveryKey, madeAt).then((opened) => setSaid(afterPrint(opened)));
          }}
        >
          <Icon.Printer {...ICON} />
        </IconButton>
      </div>
      {/* In the page from the start, so what it says is read out when it changes. */}
      <p role="status" className={cx("text-sm leading-snug text-muted", said && "mt-1.5")}>
        {said}
      </p>
    </div>
  );
}
