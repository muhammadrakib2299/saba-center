import { Flag } from "tgsell-ui";

/** Real SVG flags, loaded as one lazy chunk the first time any flag is drawn. `size` is the
 *  width; the height follows 3:2. */
export const Sizes = () => (
  <div className="flex items-end gap-3">
    <Flag iso="DE" size={16} />
    <Flag iso="DE" size={20} />
    <Flag iso="DE" size={28} />
    <Flag iso="DE" size={40} />
  </div>
);

export const Countries = () => (
  <div className="flex flex-wrap items-center gap-2">
    {["UZ", "VE", "BR", "GB", "FJ", "SZ", "IN", "US", "NG", "ID", "PH", "KZ"].map((iso) => (
      <Flag key={iso} iso={iso} size={24} title={iso} />
    ))}
  </div>
);

/** An unknown or missing code draws a two-letter tile instead of pretending to be a flag. */
export const Fallback = () => (
  <div className="flex items-center gap-2">
    <Flag iso="XX" size={24} />
    <Flag iso={null} size={24} />
  </div>
);
