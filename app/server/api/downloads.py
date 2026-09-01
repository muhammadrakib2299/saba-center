"""``Content-Disposition`` for a file whose name is not ASCII.

A response header is encoded **latin-1** — that is what the HTTP spec allows and what
Starlette does when it builds ``raw_headers``. So a filename carrying anything above
U+00FF raises ``UnicodeEncodeError`` *while the response is being constructed*, after the
work is done and before a single byte reaches the browser.

That is not a hypothetical. A buyer's chat titled ``𝗕𝗢𝗧 - 𝗦𝗧𝗔𝗥`` — Mathematical
Sans-Serif Bold, U+1D5D5 and friends, which Telegram bot owners use constantly — went into
the filename verbatim, and every 90-day export of it failed with a 500 *after* reading
1,673 messages live from Telegram. 40 of the 97 chats on the first connected account have a
title outside ASCII: Persian, Cyrillic, small-caps, emoji. This is the common case, not the
edge one.

RFC 6266 §4.1 and RFC 5987 answer it exactly, and every browser in use implements it:

    Content-Disposition: attachment; filename="BOT - STAR.txt"; filename*=UTF-8''%F0%9D%97%95…

Two names, deliberately. ``filename`` is a plain-ASCII spelling anything can read;
``filename*`` carries the real one percent-encoded, and a browser that understands it — all
of them since IE9 — prefers it. Sending only the first loses the name; sending only the
second loses nothing in practice but violates the grammar's ordering advice for old agents.

The ASCII half is produced by NFKD normalisation, which is why it is worth doing rather than
replacing everything with underscores: Unicode's compatibility decompositions map those
bold letters back to the ASCII ones they imitate, so ``𝗕𝗢𝗧 - 𝗦𝗧𝗔𝗥`` folds to
``BOT - STAR`` rather than to mush. A script with no ASCII spelling — Persian, Arabic —
folds away to nothing, and what is left is the structure the caller built around it
(``chat--8801351643115-90d-….txt``), which still says whose chat it was and when.
"""

from __future__ import annotations

import unicodedata
from urllib.parse import quote

#: Used when a name folds away to nothing at all — a title that is entirely non-ASCII and
#: carried no surrounding structure. Better a dull name than a header with an empty one.
FALLBACK = "download"


def ascii_name(name: str) -> str:
    """The nearest plain-ASCII spelling of ``name``, safe to sit in a quoted header.

    Also the security half of this module. A filename reaches here from a chat title, which
    is attacker-controlled text — anyone can name a Telegram bot. A carriage return in a
    header value splits the response, so control characters are removed rather than escaped,
    along with the two characters that would end the quoted string early.
    """
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    kept = "".join(ch for ch in folded if ch.isprintable() and ch not in '"\\')
    # Dropped glyphs leave runs of separators behind: `TG-Liон | API` folds to `TG-Li | API`
    # and `𝗪𝗦 𝟬𝗕` to `WS 0B`. Collapse them so the name reads as a name.
    collapsed = " ".join(kept.split())
    while "--" in collapsed:
        collapsed = collapsed.replace("--", "-")
    return collapsed.strip(" .-") or FALLBACK


def attachment(filename: str) -> str:
    """The full ``Content-Disposition`` value for saving ``filename`` as a download.

    Idempotent in the only sense that matters: a name already ASCII gets exactly the header
    it always got, with no ``filename*`` appended, so nothing that worked changes shape.
    """
    plain = ascii_name(filename)
    header = f'attachment; filename="{plain}"'
    if plain != filename:
        header += f"; filename*=UTF-8''{quote(filename, safe='')}"
    return header
