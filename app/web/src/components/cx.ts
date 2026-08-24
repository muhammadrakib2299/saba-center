/** Class-name join. Lives alone so leaf components (flags, cells) can use it without
 *  importing the whole vocabulary and creating a cycle. */
export const cx = (...parts: (string | false | null | undefined)[]) =>
  parts.filter(Boolean).join(" ");
