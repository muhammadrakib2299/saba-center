#!/bin/sh
# After Claude Code edits or writes a file: every line of every tracked .bat, .cmd and .ps1
# file still ends in CRLF.
#
# cmd.exe reads a batch file by byte offset while it runs, and one saved with LF alone loses
# its labels: `call :label` jumps into the middle of another line. .gitattributes mends the
# line endings at the next checkout, which is too late for the copy in this folder -- the one
# somebody is about to double-click. So the slip is said here, at the edit that made it.
#
# Exit 0: nothing to say. Exit 2: the names are given to Claude, which writes them back.

cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null || exit 0
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 0

cr=$(printf '\r')
bad=$(
  git ls-files '*.bat' '*.cmd' '*.ps1' | while IFS= read -r file; do
    [ -f "$file" ] || continue
    # -U: read the bytes as they are (the grep of Git for Windows would drop the CR otherwise).
    if grep -qUv "${cr}\$" "$file"; then
      printf ' %s' "$file"
    fi
  done
)

[ -z "$bad" ] && exit 0

echo "Lines that end in LF alone, in:$bad" >&2
echo "cmd.exe needs CRLF on every line of these. Write each back with CRLF (unix2dos <file>)," >&2
echo "and not while a window that start.bat opened is still open." >&2
exit 2
