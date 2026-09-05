"""The documents are checked against the things they describe.

**N26**: nothing in this project compared a document to the artefact, so drift was invisible
until someone read both by hand. It went unnoticed long enough to accumulate 27 endpoints,
15 columns, a WebSocket, eight frontend libraries and two security controls that were
described and absent — and a column two services wrote to that had never been migrated.

Only exact checks live here. A heuristic that cries wolf gets muted, and a muted check is
worse than none, so this deliberately does *not* try to parse prose: it compares lists that
can be compared exactly, and nothing else.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.server.infra.models import Base
from app.server.main import create_app

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"


def _normalise(method: str, path: str) -> tuple[str, str]:
    """`GET /accounts/{phone}` and `GET /accounts/{id}` are the same endpoint."""
    return method, re.sub(r"\{[^}]+\}", "{}", path).rstrip("/")


def test_every_endpoint_api_md_lists_as_real_exists() -> None:
    """API.md's fenced blocks are the "these exist" list.

    Endpoints that are specified and *not* built live in a table in §7b instead, so the
    blocks can be checked strictly. This is the check that would have caught 27 phantom
    endpoints — including a `stop` the incident playbook opens by telling you to use.
    """
    app = create_app()
    real = {
        _normalise(method, route.path[len("/api/v1") :])
        for route in app.routes
        for method in getattr(route, "methods", ()) or ()
        if method not in ("HEAD", "OPTIONS") and route.path.startswith("/api/v1")
    }

    listed = {
        _normalise(m.group(1), m.group(2))
        # A fence may carry a language (```json). Pairing only bare fences let a tagged
        # block's *closing* fence open a phantom block, which shifted every pair after it —
        # and hid the old §7's `GET /api/v1/events` from this very check for weeks.
        for block in re.findall(
            r"```[a-z]*\n(.*?)```", (DOCS / "API.md").read_text(encoding="utf-8"), re.S
        )
        for m in re.finditer(r"^(GET|POST|PATCH|PUT|DELETE)\s+(/[\w{}\-./:]+)", block, re.M)
    }

    phantom = sorted(listed - real)
    assert not phantom, (
        f"API.md lists {len(phantom)} endpoint(s) that do not exist: {phantom}. "
        "Either build them, or move them to the 'Specified elsewhere, not built' table in §7b."
    )

    #: The other direction, which this check was blind to until 2026-08-27. It had gone
    #: green over 17 real endpoints — every route of two whole features — because it only
    #: ever asked "is what we wrote down real?" and never "is what is real written down?".
    #: The table check below has always asked both, which is why DATABASE.md was the one
    #: document that stayed current on its own.
    undocumented = sorted(real - listed)
    assert not undocumented, (
        f"{len(undocumented)} endpoint(s) exist and API.md does not list them: {undocumented}. "
        "An endpoint nobody wrote down is one nobody can review — document it in §4."
    )


def test_every_table_database_md_documents_exists() -> None:
    """DATABASE.md's `### 3.x \\`table\\`` headings against the real schema.

    Table names only. Column lists are written as prose — enum values, cross-references and
    types all appear in backticks too — so checking them exactly is not possible here, and
    checking them approximately is worse than not checking them.
    """
    tables = {t.name for t in Base.metadata.sorted_tables}
    documented = set(
        re.findall(
            r"^### 3\.\d+[a-z]? `(\w+)`", (DOCS / "DATABASE.md").read_text(encoding="utf-8"), re.M
        )
    )

    phantom = sorted(documented - tables)
    assert not phantom, f"DATABASE.md documents tables that do not exist: {phantom}"

    missing = sorted(tables - documented - {"alembic_version"})
    assert not missing, (
        f"These tables exist and DATABASE.md does not document them: {missing}. "
        "A schema nobody wrote down is one nobody can review."
    )


#: Libraries TECHNOLOGY.md has named as "the choice" at some point. The value is the package
#: that would have to be installed for the claim to be true. Eight of these were named and
#: never installed, in a file whose entire purpose is "every choice justified".
WATCHED = {
    "zustand": "zustand",
    "shadcn": "shadcn-ui",
    "sonner": "sonner",
    "nuqs": "nuqs",
    "recharts": "recharts",
    "react-hook-form": "react-hook-form",
    "apscheduler": "apscheduler",
    "hypothesis": "hypothesis",
    "celery": "celery",
}


def test_technology_md_does_not_name_a_library_that_is_not_installed() -> None:
    """A **bolded choice** in a TECHNOLOGY.md table row has to be something we actually use.

    Prose may discuss any of these freely — as an alternative, as something deliberately not
    used, or as a gap. Only the "this is what we chose" column is checked.
    """
    package_json = json.loads((REPO / "app" / "web" / "package.json").read_text(encoding="utf-8"))
    installed = {
        *(n.lower() for n in package_json["dependencies"]),
        *(n.lower() for n in package_json["devDependencies"]),
    }
    requirements = (REPO / "requirements.txt").read_text(encoding="utf-8").lower()
    technology = (DOCS / "TECHNOLOGY.md").read_text(encoding="utf-8")

    claimed: list[str] = []
    for row in re.findall(r"^\|[^|\n]*\|([^|\n]*)\|", technology, re.M):
        for bold in re.findall(r"\*\*([^*]+)\*\*", row):
            for phrase, package in WATCHED.items():
                if (
                    phrase in bold.lower()
                    and package not in installed
                    and package not in requirements
                ):
                    claimed.append(f"{bold.strip()!r} (needs {package})")

    assert not claimed, (
        f"TECHNOLOGY.md names these as the choice and they are not installed: {claimed}. "
        "Say what is actually used, and put the library in the alternatives column."
    )


def test_the_documents_do_not_cite_files_that_do_not_exist() -> None:
    """A path in backticks is a promise that the file is there."""
    missing: list[str] = []
    for doc in [*DOCS.glob("*.md"), REPO / "README.md"]:
        for m in re.finditer(
            r"`(app/server/[\w/]+\.py|app/web/src/[\w/.]+\.tsx?|tests/[\w/]+\.py)`",
            doc.read_text(encoding="utf-8"),
        ):
            if not (REPO / m.group(1)).exists():
                missing.append(f"{doc.name} cites {m.group(1)}")
    assert not missing, missing


def test_every_markdown_link_resolves() -> None:
    """A broken link in a document set this size is how a reader stops trusting it."""
    broken: list[str] = []
    for doc in [*REPO.glob("*.md"), *REPO.glob("docs/**/*.md")]:
        for m in re.finditer(r"\[[^\]]*\]\(([^)#]+)(#[^)]*)?\)", doc.read_text(encoding="utf-8")):
            target = m.group(1).strip()
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if not (doc.parent / target).exists():
                broken.append(f"{doc.name} -> {target}")
    assert not broken, broken
