/**
 * What is being typed over an account's note, and what becomes of it (`todo.md` §53, 2).
 *
 * The table's *Note* cell and the panel's *Note* tab are two editors of one text, and each had
 * rules of its own. In the cell, Escape saved the half-typed words it was pressed to throw away.
 * In the panel, a note typed and not saved was gone without a word when another tab was opened or
 * the panel was closed. The rules are here now, once, and the two are two layouts over them:
 *
 * * **Escape and *Cancel* throw away what was typed. Nothing else does.** Enter, *Save*, a click
 *   elsewhere, another tab, the panel closed, the row gone from the list: each saves it, once.
 * * **A save never deletes a line the box did not show.** The app writes into the same note, at any
 *   moment: a buyer answers an hour after the hand-over, and the answer is a line there (**D73**).
 *   A save says which note it was typed over, and the server keeps what was added since
 *   (`domain/notes.py`). The page cannot: a check that comes back dead writes its line and takes
 *   the row away in one step, so the box is saved before the page has read the line.
 * * **A save that is refused keeps the words**, in the box while it is open, and for the number's
 *   next editor when it is not. They are in one box at a time: the editor that opens them takes
 *   them out of the other.
 *
 * The request and the message are the caller's: `node --test` runs this file with the real React,
 * and it cannot load the API client or a component.
 */

import { useEffect, useRef, useState } from "react";
import { useMutation, type QueryClient } from "@tanstack/react-query";

/** An open box: the words in it, the note as it read when it was opened, and whether the words
 *  are on their way to the server. */
type Draft = Readonly<{ text: string; opened: string; sent: boolean }>;

/** Words that could not be saved, by number, for as long as the page is open. What is kept is the
 *  way to take them from the editor that has them, whether or not it is still on the screen. */
const refusedDrafts = new Map<string, () => Draft | null>();

export function useNoteDraft<Answer>(
  phone: string,
  note: string | null,
  {
    write,
    saved,
    refused,
  }: {
    /** `seen` is the note as it was when the box was opened. */
    write: (text: string | null, seen: string | null) => Promise<Answer>;
    saved: (answer: Answer) => void;
    refused: (error: Error) => void;
  },
) {
  const [text, show] = useState<string | null>(null);
  /* Beside the state, because one press can be two things to the page: Escape, and the blur of the
     box it closes. Both run before anything is drawn again, and the second has to see what the
     first one did. From the state alone the blur still read the typed words, and saved them. */
  const draft = useRef<Draft | null>(null);
  const hold = (next: Draft | null) => {
    draft.current = next;
    show(next && next.text);
  };

  const giveAway = useRef(() => {
    const kept = draft.current;
    hold(null);
    return kept;
  }).current;
  const forget = () => {
    if (refusedDrafts.get(phone) === giveAway) refusedDrafts.delete(phone);
  };

  const save = useMutation({
    mutationFn: ({ words, seen }: { words: string | null; seen: string | null }) => write(words, seen),
    onSuccess: (answer) => {
      forget();
      // Before the box closes, or it shows the old words for a moment, as if nothing was saved.
      saved(answer);
      hold(null);
    },
    onError: (error) => {
      if (draft.current) {
        draft.current = { ...draft.current, sent: false };
        refusedDrafts.set(phone, giveAway);
      }
      refused(error);
    },
  });

  const open = () => {
    if (draft.current) return;
    const kept = refusedDrafts.get(phone)?.();
    refusedDrafts.delete(phone);
    hold(kept ?? { text: note ?? "", opened: note ?? "", sent: false });
  };

  const type = (words: string) => {
    if (draft.current && !draft.current.sent) hold({ ...draft.current, text: words });
  };

  /** Escape and *Cancel*. Not once the words are on their way: they cannot be called back. */
  const discard = () => {
    if (draft.current?.sent) return;
    forget();
    hold(null);
  };

  /** Every other way out of the box. */
  const leave = () => {
    const now = draft.current;
    if (!now || now.sent) return;
    const words = now.text.trim();
    if (words === now.opened.trim()) return discard();
    draft.current = { ...now, sent: true };
    save.mutate({ words: words || null, seen: now.opened || null });
  };

  // The editor itself goes away: another tab, the panel closed, the row gone from the list.
  const latest = useRef(leave);
  latest.current = leave;
  useEffect(() => () => latest.current(), []);

  return {
    /** The words in the box; `null` while no box is open. */
    text,
    /** Words that could not be saved wait for this number, and `open` shows them. */
    kept: text === null && refusedDrafts.has(phone),
    saving: save.isPending,
    open,
    type,
    discard,
    leave,
  };
}

/** The saved note, in every list and in the panel at once. Waiting for the list to be read again
 *  left the box grey for as long as that took, and during an import it is read again and again. */
export function showNote(client: QueryClient, phone: string, note: string | null) {
  type Noted = { phone: string; notes: string | null };
  client.setQueriesData<{ items: Noted[] }>({ queryKey: ["accounts"] }, (list) =>
    list && { ...list, items: list.items.map((row) => (row.phone === phone ? { ...row, notes: note } : row)) },
  );
  client.setQueryData<Noted>(["account", phone], (account) => account && { ...account, notes: note });
  void client.invalidateQueries({ queryKey: ["accounts"] });
  void client.invalidateQueries({ queryKey: ["account", phone] });
}

/** The cursor of a box that has just been opened, after its last word: a note is added to. A browser
 *  puts it before the first one, and what was typed ran into the words already there.
 *
 *  A box that has the focus is left alone: the double click that opened it chose a word in it. */
export function cursorAtTheEnd(box: HTMLTextAreaElement | null) {
  if (!box || document.activeElement === box) return;
  box.focus();
  box.setSelectionRange(box.value.length, box.value.length);
}

/** What is said under *Couldn't save the note*. The box may be gone by then, and this is the only
 *  place left to say that the words in it are not. */
export function notSaved(why?: string | null): string {
  const kept = "What you typed is kept until the page is reloaded: open the note to save it again.";
  return why ? `${kept} ${why}` : kept;
}
