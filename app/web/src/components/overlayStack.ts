/**
 * Overlays are a stack, and Escape closes the top one.
 *
 * Every drawer, modal, menu and dialog registers here while it is open. One Escape closes the
 * layer on top and nothing under it: a menu over a modal closes the menu, and the next Escape
 * the modal. `push` returns the layer's release; a layer released out of order (a dialog closed
 * by its own button while a tooltip sits above it) leaves the rest of the stack as it was.
 */

type Entry = { close: () => void; release: () => void };

/** What a layer does with an Escape: close, if it may at that moment, and otherwise take the key
 *  and do nothing, so that nothing under it closes in its place. */
export function layerFor(mayDismiss: () => boolean, close: () => void): () => void {
  return () => {
    if (mayDismiss()) close();
  };
}

export class OverlayStack {
  private entries: Entry[] = [];

  push(close: () => void): () => void {
    const entry: Entry = { close, release: () => {} };
    entry.release = () => {
      const at = this.entries.lastIndexOf(entry);
      if (at !== -1) this.entries.splice(at, 1);
    };
    this.entries.push(entry);
    return entry.release;
  }

  /** Is this layer — named by its close function or by the release `push` returned — on top? */
  isTop(layer: () => void): boolean {
    const top = this.entries[this.entries.length - 1];
    return !!top && (top.close === layer || top.release === layer);
  }

  get size(): number {
    return this.entries.length;
  }

  /** Close the top layer. False when nothing is open, so the key can go elsewhere. */
  closeTop(): boolean {
    const top = this.entries[this.entries.length - 1];
    if (!top) return false;
    top.close();
    return true;
  }
}
