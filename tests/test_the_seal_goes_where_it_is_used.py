"""The hub's seal is in every program that seals with it (D234, D235; review of 25 Nov 2026).

Center's server and a team member's desktop both seal account files to the hub's intake key,
with the hub's own code (`app/hub/sealing.py`), so that there is one seal and not three. Neither
of them is the hub: center's image copied `app/server` and nothing else, and the desktop's
bundle collects `app.server`. From the repository's checkout every test passed, because the
checkout has `app/hub` -- and on the deployed server the first hand-off would have stopped at
`No module named 'app.hub'`, every minute, with nothing said on any screen.

So what the two builds carry is held here, as text, beside what the code imports:

- the server image copies the hub's package marker and its seal, and nothing else of the hub;
- the desktop's bundle names the seal, in the build script and in the workflow alike;
- the seal needs nothing those two do not have: the standard library and `cryptography`;
- and nothing under `app/server` reaches for any other part of the hub, which would be
  missing in both.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEAL = "app.hub.sealing"


def _imports(path: Path) -> set[str]:
    """Every module a file imports, anywhere in it -- inside a function too."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
    return found


def test_the_server_image_carries_the_seal_and_nothing_else_of_the_hub() -> None:
    copied = [
        line.split()[1:]
        for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if line.startswith("COPY ") and "app/hub" in line
    ]

    assert copied == [
        ["app/hub/__init__.py", "app/hub/sealing.py", "./app/hub/"],
        # D259: the hub's token check, for center's door to a member's desktop.
        ["app/hub/auth", "./app/hub/auth"],
    ]


def test_the_desktop_bundle_names_the_seal_in_both_builds() -> None:
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "windows-desktop.yml").read_text(encoding="utf-8")

    assert re.search(r'"--hidden-import",\s+"app\.hub\.sealing"', script)
    assert "--hidden-import app.hub.sealing" in workflow
    # D259: and the token check `app.server.main` imports.
    assert re.search(r'"--collect-submodules",\s+"app\.hub\.auth"', script)
    assert "--collect-submodules app.hub.auth" in workflow


def test_the_seal_needs_only_what_both_programs_have() -> None:
    """Were it to import the hub's database or its settings, the two files copied would not
    be enough -- and the failure would again be one no test here could see."""
    needed = _imports(ROOT / "app" / "hub" / "sealing.py") | _imports(
        ROOT / "app" / "hub" / "__init__.py"
    )
    outside = {
        name
        for name in needed
        if name.split(".")[0] not in sys.stdlib_module_names and name != "__future__"
    }

    assert {name.split(".")[0] for name in outside} == {"cryptography"}, outside


def test_nothing_else_of_the_hub_is_used_by_the_app() -> None:
    reached: dict[str, set[str]] = {}
    for path in (ROOT / "app" / "server").rglob("*.py"):
        from_the_hub = {name for name in _imports(path) if name.split(".")[:2] == ["app", "hub"]}
        if from_the_hub:
            reached[path.relative_to(ROOT).as_posix()] = from_the_hub

    auth = {
        "app.hub.auth.dpop",
        "app.hub.auth.errors",
        "app.hub.auth.keys",
        "app.hub.auth.tokens",
    }
    assert reached == {
        "app/server/services/hub_sending.py": {SEAL},
        # D259: center's door to a member's desktop checks its token as the hub does, and seals
        # the member's proxy credentials with the hub's seal.
        "app/server/api/desktop_member.py": auth,
        "app/server/services/shared_connections.py": {SEAL},
    }, reached


def test_the_token_check_needs_only_what_both_programs_have() -> None:
    """`app/hub/auth` is copied whole (D259): it may reach nothing else of the hub."""
    outside: set[str] = set()
    for path in (ROOT / "app" / "hub" / "auth").glob("*.py"):
        for name in _imports(path):
            top = name.split(".")[0]
            if name.startswith("app.hub.auth") or top in sys.stdlib_module_names:
                continue
            if name == "__future__":
                continue
            outside.add(top)
    assert outside <= {"cryptography", "jwt", "httpx", "structlog"}, outside
