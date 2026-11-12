"""Refuse to commit a secret.

`3de426f` committed `.env` — carrying the live kookeey security pass — to a branch that is an
ancestor of both `main` and `dev`, and into the Actions log of every push that followed.
Untracking it later does not remove it; only rotation at the provider does. Nothing in this
repository noticed, because nothing was looking.

This is the thing that looks. Two rules, deliberately few, because a scanner nobody trusts gets
disabled:

* **Forbidden paths** — files that are never safe to track, whatever is in them. `.env` and a
  `.session` are the whole point: one is a credential, the other *is* a Telegram account.
* **Forbidden content** — a handful of unambiguous patterns. An assignment whose value is a
  placeholder (`<...>`, `your-…`, empty) is fine; documentation is supposed to show the shape.

Standard library only, so it runs in a pre-commit hook on a machine with no virtualenv.

    python scripts/scan_secrets.py --staged     # pre-commit: what is about to be committed
    python scripts/scan_secrets.py --tracked    # CI: everything tracked at HEAD
    python scripts/scan_secrets.py --rev <sha>  # audit any commit's tree

Exits non-zero on a finding. **Never prints the matched value** — only where it is.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

#: Files that must never be tracked, matched against the repo-relative path.
FORBIDDEN_PATHS: list[tuple[str, re.Pattern[str]]] = [
    ("a dotenv file (secrets live here)", re.compile(r"(^|/)\.env($|\.(?!example).*)")),
    ("a Telegram session — the auth key *is* the account", re.compile(r"\.session$")),
    ("a database (accounts, prices, audit trail)", re.compile(r"\.db($|-wal$|-shm$)")),
    ("a sealed credential", re.compile(r"\.enc$")),
    ("a private key", re.compile(r"\.(pem|key|p12|pfx)$")),
    ("the vault directory", re.compile(r"(^|/)vault/")),
    # A recorded browser session. A mini-app capture holds Telegram's `initData` — a bearer
    # credential for that session — and the numbers being sold (OPERATIONS §8). The document
    # `read_miniapp_capture.py` writes is the thing to commit; the capture never is.
    ("a recorded browser session (initData is a credential)", re.compile(r"\.har(\.gz)?$")),
]

#: Content that is a secret wherever it appears.
FORBIDDEN_CONTENT: list[tuple[str, re.Pattern[str]]] = [
    ("a private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    ("an AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    # The one credential this app makes itself: `tgs_<12 hex>_<secret>`
    # (`services/api_keys.py`). Since 2026-11-12 there is a reason to write one into a file
    # — an MCP client's settings, `docs/MCP.md` — and a file in this folder is what gets
    # committed. `tgs_<prefix>_<secret>` and `tgs_abc_def` are the shape, not a key.
    ("an API key of this app", re.compile(r"\btgs_[0-9a-f]{12}_[A-Za-z0-9_-]{20,}")),
    (
        "a populated secret assignment",
        # `(?<![A-Z0-9_])(?!TEST_|FAKE_|DUMMY_|EXAMPLE_|SAMPLE_|AWAITING_)` — a fixture
        # announces itself in its name, and `tests/conftest.py`'s TEST_PASSPHRASE is exactly
        # that. `AWAITING_` is the mini-app port's vocabulary for the buyer's state machine
        # (`AWAITING_PASSWORD = "password"` is the buyer's *step name*, not a credential).
        # Exempting the *name* is narrow; exempting all of `tests/` would not be, because a
        # real credential pasted into a test is a real credential.
        re.compile(
            r"(?<![A-Z0-9_])(?!TEST_|FAKE_|DUMMY_|EXAMPLE_|SAMPLE_|AWAITING_)"
            r"[A-Z][A-Z0-9_]*(PASSWORD|PASSPHRASE|SECRET|TOKEN|APIKEY|API_KEY)\s*=\s*(\S+)"
        ),
    ),
]

#: A value that is obviously not a secret: a placeholder, an example, or nothing at all.
PLACEHOLDER = re.compile(
    r"""^(
        [<{$"']            # <your-token>, ${VAR}, "", ''
      | (your|my|the)[-_]  # your-developer-id
      | (changeme|placeholder|example|redacted|xxx+|\.\.\.|none|null|true|false)\b
      | \s*$
    )""",
    re.IGNORECASE | re.VERBOSE,
)

#: Prose wraps a variable *name* in markdown: ``(`TGSELL_KOOKEEY_MASTER_PASSWORD=`)``, and the
#: regex dutifully captures ``` `) ``` as the "value". This is punctuation that can only be
#: markup — deliberately **not** including ``<``, ``{`` or ``$``, which are how a placeholder
#: announces itself and must survive to be recognised below.
PROSE = "`*~()[],;:!?|\\ "

#: Quotes delimit a value; they say nothing about whether it is real. Stripped separately from
#: PROSE so that ``"hunter2hunter2"`` is still seen as a credential.
QUOTES = "\"'"

MIN_SECRET_LENGTH = 6


def _looks_like_a_value(raw: str) -> bool:
    """Is this the right-hand side of a real assignment, or prose about one?"""
    value = raw.strip().strip(PROSE).strip(QUOTES).strip()
    if not value or PLACEHOLDER.match(value):
        return False
    return len(value) >= MIN_SECRET_LENGTH


#: Paths whose *content* is not scanned, because they necessarily quote what is being hunted:
#: this file names the patterns, its test file gives synthetic examples of each, and the
#: kookeey documents quote formats and error strings. `.env.example` was a fourth until
#: 2026-11-12; the project has no `.env` any more (**D101**) and the template is gone, so a
#: file of that name that came back would be read like any other.
#: Each is named exactly — `tests/` as a whole is **not** exempt, because a real credential
#: pasted into a test is a real credential.
CONTENT_EXEMPT = re.compile(
    r"(^|/)(scripts/scan_secrets\.py|tests/test_secret_scan\.py|docs/kookeey/)"
)

TEXT_SUFFIXES = (
    ".py",
    ".md",
    ".txt",
    ".json",
    ".yml",
    ".yaml",
    ".toml",
    ".ini",
    ".cfg",
    ".cmd",
    ".sh",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".html",
    ".css",
    ".env",
    ".example",
)


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    ).stdout


def _paths(mode: str, rev: str | None) -> list[str]:
    if mode == "staged":
        out = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR")
    elif mode == "tracked":
        out = _git("ls-files")
    else:
        out = _git("ls-tree", "-r", "--name-only", rev or "HEAD")
    return [line.strip() for line in out.splitlines() if line.strip()]


def _content(path: str, mode: str, rev: str | None) -> str | None:
    ref = ":" + path if mode == "staged" else f"{rev or 'HEAD'}:{path}"
    try:
        return _git("show", ref)
    except subprocess.CalledProcessError:
        return None


def scan(mode: str, rev: str | None = None) -> list[str]:
    findings: list[str] = []

    for path in _paths(mode, rev):
        normalised = path.replace("\\", "/")

        for why, pattern in FORBIDDEN_PATHS:
            if pattern.search(normalised):
                findings.append(f"{path}: {why}")
                break

        if CONTENT_EXEMPT.search(normalised):
            continue
        if not normalised.endswith(TEXT_SUFFIXES):
            continue

        body = _content(path, mode, rev)
        if body is None:
            continue

        for number, line in enumerate(body.splitlines(), start=1):
            for why, pattern in FORBIDDEN_CONTENT:
                match = pattern.search(line)
                if not match:
                    continue
                # A secret-shaped assignment with a placeholder value is documentation.
                if (
                    match.lastindex
                    and match.lastindex >= 2
                    and not _looks_like_a_value(match.group(2))
                ):
                    continue
                findings.append(f"{path}:{number}: {why}")

    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="scan what is staged (pre-commit)")
    group.add_argument("--tracked", action="store_true", help="scan every tracked file (CI)")
    group.add_argument("--rev", metavar="SHA", help="scan the tree of one commit")
    args = parser.parse_args(argv)

    mode = "staged" if args.staged else "rev" if args.rev else "tracked"
    findings = scan(mode, args.rev)

    if not findings:
        print(f"secret scan ({mode}): clean")
        return 0

    print(f"secret scan ({mode}): {len(findings)} finding(s)\n", file=sys.stderr)
    for finding in findings:
        print(f"  {finding}", file=sys.stderr)
    print(
        "\nNothing here is printed with its value. If one is a false positive, narrow the rule "
        "in scripts/scan_secrets.py rather than skipping the hook.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
