"""The ID a batch goes by (**D270**): five digits, and never another batch's.

One rule and no column. An import's row number is given once and never again, because no import
is ever deleted, so a number counted from :data:`FIRST_BATCH` is unique without anything having to
keep it so, and every import taken before the rule has its ID too. ``app/web/src/components/
batchId.ts`` is the same rule for the page, and a test holds the two together.
"""

from __future__ import annotations

#: The first import is 10001. Five digits last for 89,999 imports.
FIRST_BATCH = 10_000


def batch_id(import_id: int) -> int:
    return FIRST_BATCH + import_id
