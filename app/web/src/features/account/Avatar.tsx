/**
 * A person's picture, or their initials when there is none.
 *
 * The image is fetched by the browser from a URL that carries `avatar_at` as a cache-buster,
 * so a new upload shows at once and an unchanged one is served from cache. A 404 — no
 * picture — falls back to initials rather than a broken image glyph.
 */

import { useEffect, useState } from "react";

import { cx } from "../../components/ui";
import { initialsOf } from "./session";

export function Avatar({
  user,
  src,
  size = 26,
  className,
}: {
  user: { username: string; full_name?: string; avatar_at?: string | null };
  /** The image URL. Omit to draw initials only. */
  src?: string | null;
  size?: number;
  className?: string;
}) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);
  const showImage = !!src && !!user.avatar_at && !failed;
  return (
    <span
      aria-hidden="true"
      className={cx(
        "flex shrink-0 select-none items-center justify-center overflow-hidden rounded-full bg-accent-soft font-mono font-semibold uppercase text-accent ring-1 ring-line",
        className,
      )}
      style={{ width: size, height: size, fontSize: Math.max(9, Math.round(size * 0.38)) }}
      title={user.full_name || user.username}
    >
      {showImage ? (
        <img
          src={src ?? undefined}
          alt=""
          width={size}
          height={size}
          className="h-full w-full object-cover"
          onError={() => setFailed(true)}
        />
      ) : (
        initialsOf(user)
      )}
    </span>
  );
}
