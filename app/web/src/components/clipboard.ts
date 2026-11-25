/** Writes text somewhere a paste will find it; answers whether it did. */
export type ClipboardWriter = (text: string) => Promise<boolean>;

/**
 * Copy, and answer whether it worked. The browser's clipboard by default — absent over a LAN
 * `http://` origin, and refused without focus — or a writer of the caller's (Account Lab's fell
 * back to the PC's own clipboard until it became the site's page). A refusal is `false`, never
 * silence.
 */
export async function writeClipboard(text: string, write?: ClipboardWriter): Promise<boolean> {
  try {
    if (write) return (await write(text)) === true;
    const clipboard = (globalThis as { navigator?: { clipboard?: { writeText?: (t: string) => Promise<void> } } })
      .navigator?.clipboard;
    if (!clipboard?.writeText) return false;
    await clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
