"""The Windows installer is built the same way on a PC as by GitHub Actions, and has an icon.

Until 2026-11-19 the only written way to an installer was the workflow
(``.github/workflows/windows-desktop.yml``). The owner asked for the desktop app's ``.exe`` on a
day the account's Actions could not run at all, so the steps were written a second time, for a
Windows PC (``scripts/build_installer.py``). Two copies of one list drift: this repository has
been bitten by that in its launchers. These tests read both and hold them together.

The installer also had no icon, so Windows drew Electron's own for the installed app, its
shortcut and its taskbar button. The icon is a committed file and the script that draws it
(``scripts/make_desktop_icon.py``); the two are held together here as well.

The files are read, as the launcher tests read theirs: neither PyInstaller nor electron-builder
runs on CI's Linux, and an installer is not something a unit test should make.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import struct
import uuid
import zlib
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "windows-desktop.yml"
PACKAGE = ROOT / "desktop" / "package.json"
ICON = ROOT / "desktop" / "build" / "icon.ico"
SIDEBAR = ROOT / "desktop" / "build" / "installerSidebar.bmp"
HEADER = ROOT / "desktop" / "build" / "installerHeader.bmp"

#: electron-builder's namespace for the key an install is filed under, made of the appId
#: (``ELECTRON_BUILDER_NS_UUID`` in its ``NsisTarget.js``).
ELECTRON_BUILDER_NS_UUID = uuid.UUID("50e065bc-3134-11e6-9bab-38c9862bdaf3")
#: The key every Saba Center install so far is filed under: ``HKCU\Software\<it>``, where it
#: was installed, and ``...\CurrentVersion\Uninstall\<it>``, how it is removed.
INSTALL_KEY = "0c17b599-1635-5fd7-9f14-6663eae769ca"


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _step(name: str) -> str:
    """One step of the workflow, from its name to the next step."""
    text = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(
        rf"^      - name: {re.escape(name)}\n(.*?)(?=^      - |\Z)", text, re.S | re.M
    )
    assert match, f"the workflow has no step called {name}"
    return match.group(1)


# ------------------------------------------------------------------------------- one list


def test_pyinstaller_is_told_the_same_on_a_pc_as_by_the_workflow() -> None:
    step = _step("Package local backend")
    folded = step.split("run: >", 1)[1]
    said = shlex.split(" ".join(line.strip() for line in folded.splitlines()))

    assert said[:3] == ["python", "-m", "PyInstaller"]
    assert tuple(said[3:]) == _script("build_installer").PYINSTALLER


def test_what_the_bundle_must_carry_is_named() -> None:
    """The three things the server reads from beside itself: its migrations, their settings,
    and the built interface. Left out, the installed app starts and has no database, or no
    pages -- which is what the script's own start of the bundle is there to catch."""
    told = _script("build_installer").PYINSTALLER
    carried = {told[i + 1] for i, word in enumerate(told) if word == "--add-data"}

    assert carried == {
        "alembic.ini;.",
        "app/server/migrations;app/server/migrations",
        "app/web/dist;app/web/dist",
    }
    for pair in carried:
        source = pair.split(";")[0]
        if source != "app/web/dist":  # built, not committed
            assert (ROOT / source).exists(), source
    assert told[-1] == "desktop_backend.py" and (ROOT / told[-1]).is_file()


def test_a_version_is_the_same_thing_in_both() -> None:
    rule = _script("build_installer").VERSION.pattern

    assert rule in _step("Set installer version")


def test_both_make_the_file_the_installer_is_named() -> None:
    """``Saba-Center-Setup-<version>.exe``: what electron-builder is told to call it, what the
    workflow uploads, and what the script looks for when it is done."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")

    assert package["build"]["win"]["artifactName"] == "Saba-Center-Setup-${version}.${ext}"
    assert package["build"]["directories"]["output"] == "../release"
    assert 'RELEASE / f"Saba-Center-Setup-{built}.exe"' in script
    assert "release/Saba-Center-Setup-${{ steps.version.outputs.version }}.exe" in _step(
        "Upload installer artifact"
    )


def test_the_guide_says_how() -> None:
    guide = (ROOT / "docs" / "DESKTOP_BUILD.md").read_text(encoding="utf-8")

    assert "python scripts/build_installer.py" in guide
    # The installer's name before 2026-11-13. The guide went on promising it for a week.
    assert "TG-Sell-Setup" not in guide


# ----------------------------------------------------------------------------- the window


def test_every_file_the_window_needs_is_packed() -> None:
    """electron-builder packs the files `desktop/package.json` names and no others. A module
    `main.cjs` asks for and the list leaves out is an installed app that stops at its first
    line with *Cannot find module*, on every PC but the one that built it."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    main = (ROOT / "desktop" / package["main"]).read_text(encoding="utf-8")
    its_own = set(re.findall(r'require\("\./([^"]+)"\)', main))

    assert its_own, "main.cjs asks for port.cjs at least"
    packed = set(package["build"]["files"])
    assert package["main"] in packed
    assert its_own <= packed, its_own - packed
    for name in its_own:
        assert (ROOT / "desktop" / name).is_file(), name


def test_the_window_asks_for_the_same_port_at_every_start() -> None:
    """A new port at every start was a new address for the page at every start, and a browser
    keeps what a person chose -- the theme, the folded rail, each table's columns -- under the
    address: the installed app forgot all of it each time it was opened. `port.cjs` keeps the
    port, `port.test.cjs` holds it (run by the build script), and this holds that the window
    uses it and that the script runs those tests."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")

    assert "await choosePort(userDataDirectory(), HOST)" in main
    assert "listen(0" not in main, "a port asked for anew in main.cjs is the old fault"
    assert '"--test", "port.test.cjs"' in script
    assert (ROOT / "desktop" / "port.test.cjs").is_file()


def _function(source: str, name: str) -> str:
    """One top-level function of a script, from its first line to its closing brace."""
    found = re.search(rf"^function {name}\(.*?^}}$", source, re.S | re.M)
    assert found, f"the script has one function {name}"
    return found.group(0)


def test_a_page_opens_only_what_it_is_meant_to() -> None:
    """Every page the window makes is given the same guards, as it is made: where it may go,
    by a link or by its server's redirect, and what it may open. Somebody else's site goes to
    the person's own browser, and only as http or https. No page holds another in a
    `<webview>`.

    A redirect was not guarded until 2026-11-25 (install review, startup A7): on a PC the server
    sends *API reference* to center.sabamobela.com, and an app window followed it there."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    guard = re.search(r'^app\.on\("web-contents-created".*?^}\);$', main, re.S | re.M)
    assert guard, "every page is guarded as it is made"
    assert "setWindowOpenHandler(whatAPageMayOpen)" in guard.group(0)
    assert "will-navigate" in guard.group(0)
    redirect = re.search(r'contents\.on\("will-redirect".*?\n  \}\);', guard.group(0), re.S)
    assert redirect, "a redirect is guarded as a link is"
    assert redirect.group(0).split("\n")[1:4] == [
        "    if (isTheApps(target)) return;",
        "    event.preventDefault();",
        "    handToTheBrowser(target);",
    ]
    assert 'contents.on("will-attach-webview", (event) => event.preventDefault());' in (
        guard.group(0)
    )
    # One way out to the browser, for a window asked for and a redirect alike.
    handed = _function(main, "handToTheBrowser")
    assert 'protocol === "https:" || protocol === "http:"' in handed
    assert handed.count("shell.openExternal(") == main.count("shell.openExternal(") == 1
    opened = _function(main, "whatAPageMayOpen")
    assert opened.rstrip("}\n ").endswith('handToTheBrowser(url);\n  return { action: "deny" };')
    # The windows the app makes itself keep the page away from Node, each of them.
    assert main.count("nodeIntegration: false") == main.count("sandbox: true") >= 3
    assert "nodeIntegration: true" not in main


def test_the_installed_window_has_no_menu_and_no_developer_tools() -> None:
    """Electron's own menu was behind Alt, with Reload on Ctrl+R and the developer tools on
    Ctrl+Shift+I, over the page that holds the signed-in session (install review, startup A7
    and installer A12). The app sets none, before its first window; and each window it makes
    has the developer tools only where it is run from its source, not installed."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    ready = main.split("app.whenReady().then(", 1)[1]
    assert "Menu.setApplicationMenu(null);" in ready
    assert ready.index("Menu.setApplicationMenu(null);") < ready.index("showSplash();")
    assert main.count("devTools: !app.isPackaged") == main.count("sandbox: true") >= 3
    assert "openDevTools" not in main


def test_the_program_is_packed_with_the_clients_programs_fuses() -> None:
    """The team's program was packed with Electron's fuses as Electron ships them: run as a
    plain Node by ELECTRON_RUN_AS_NODE, handed code by NODE_OPTIONS, attached to by --inspect,
    its cookies, the kept sign-in's among them, unencrypted (install review, installer A12 and
    startup A7). The clients' program flips them (H-61, D225). The team's does now, with the
    same code, which `desktop/after-pack.test.cjs` runs against a fuse wire."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    clients = json.loads((ROOT / "client-desktop" / "package.json").read_text(encoding="utf-8"))
    ours = (ROOT / "desktop" / "scripts" / "after-pack.cjs").read_text(encoding="utf-8")
    theirs = (ROOT / "client-desktop" / "scripts" / "after-pack.cjs").read_text(encoding="utf-8")

    assert package["build"]["afterPack"] == "scripts/after-pack.cjs"
    code = 'const path = require("node:path");'
    assert ours[ours.index(code) :] == theirs[theirs.index(code) :]
    # It runs its own app.asar and nothing beside it (OnlyLoadAppFromAsar): it is packed in one.
    assert package["build"]["asar"] is True
    # A build hook, not a part of the program.
    assert not [name for name in package["build"]["files"] if name.startswith("scripts")]
    # The clients' program's @electron/fuses, in the lock npm ci installs from.
    pinned = clients["devDependencies"]["@electron/fuses"]
    assert package["devDependencies"]["@electron/fuses"] == pinned
    lock = json.loads((ROOT / "desktop" / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["packages"][""]["devDependencies"]["@electron/fuses"] == pinned
    assert lock["packages"]["node_modules/@electron/fuses"]["version"] == pinned
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")
    assert '"after-pack.test.cjs"' in script
    assert (ROOT / "desktop" / "after-pack.test.cjs").is_file()


def test_a_page_may_write_to_the_clipboard_and_is_given_nothing_else() -> None:
    """Electron says yes to every permission a page asks for unless it is told otherwise (the
    camera, the microphone, the PC's location). The app's pages use one, the clipboard that
    every copy button writes to, and are given that alone, at the app's own address (install
    review, installer A12). Both ways a page learns it are answered by the one rule: the check
    most uses make first, and the request made when the check says no."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    rule = _function(main, "whatAPageMayUse")
    assert rule.split("\n")[1] == (
        '  return permission === "clipboard-sanitized-write" && isTheApps(address);'
    )
    ready = main.split("app.whenReady().then(", 1)[1]
    first_page = ready.index("showSplash();")
    checked = ready.index("session.defaultSession.setPermissionCheckHandler(")
    asked = ready.index("session.defaultSession.setPermissionRequestHandler(")
    assert checked < first_page and asked < first_page, "before the first page"
    assert ready[checked:asked].count("whatAPageMayUse(permission, origin)") == 1
    assert "answer(whatAPageMayUse(permission, details.requestingUrl))" in ready[asked:first_page]


def test_the_window_is_the_program_its_shortcuts_name() -> None:
    """The installer gives the Start-menu and desktop shortcuts the appId as their
    AppUserModelID, and Windows puts a running window under a taskbar pin by that ID. The
    window took none (install review, installer A8): Saba Center opened from a pin showed a
    second button beside it. It takes the appId now, on Windows, before anything else is
    started. electron-builder leaves ``build`` out of the package.json it packs, so the window
    names the appId itself, and this holds the two together."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    said = (
        f'if (process.platform === "win32") app.setAppUserModelId("{package["build"]["appId"]}");'
    )
    assert main.count("app.setAppUserModelId(") == 1
    assert said in main
    assert main.index(said) < main.index("app.requestSingleInstanceLock()")


def test_the_next_installer_finds_the_copy_installed() -> None:
    """The appId keeps its old name (D116). The installer files an install under a key made of
    it, and the next one finds the copy it replaces by that key: a new appId alone would leave
    two Saba Centers in Installed apps, in two program folders. A changed appId needs
    ``nsis.guid`` set to the old key (``docs/DESKTOP_BUILD.md``)."""
    build = json.loads(PACKAGE.read_text(encoding="utf-8"))["build"]

    key = build["nsis"].get("guid") or str(uuid.uuid5(ELECTRON_BUILDER_NS_UUID, build["appId"]))

    assert key == INSTALL_KEY


# ------------------------------------------------------------------------------- the icon


def _pictures(data: bytes) -> dict[int, bytes]:
    """The pictures in an icon file, by their side in pixels."""
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1), "not an icon file"
    out: dict[int, bytes] = {}
    for index in range(count):
        width, height, _, _, _, bits, size, offset = struct.unpack(
            "<BBBBHHII", data[6 + 16 * index : 22 + 16 * index]
        )
        assert width == height and bits == 32
        out[width or 256] = data[offset : offset + size]
    return out


def test_the_installed_app_has_saba_centers_icon() -> None:
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))

    assert package["build"]["win"]["icon"] == "build/icon.ico"
    pictures = _pictures(ICON.read_bytes())
    # electron-builder refuses an icon with no picture of 256; the taskbar draws the small ones.
    assert {16, 32, 48, 256} <= set(pictures)
    assert pictures[256].startswith(b"\x89PNG")


def test_the_shortcuts_say_what_the_program_is() -> None:
    """The package's description is what the Start-menu and desktop shortcuts show when the
    pointer rests on them, and the comment on the app's entry in Programs and Features. It said
    *Windows desktop installer for Saba Center*, over a shortcut that opens the app (install
    review, installer A6). The installer's own file description is the same text, which reads
    as well there."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))

    assert package["build"]["productName"] in package["description"]
    assert "installer" not in package["description"].lower()


def _pixels_of_a_png(data: bytes) -> bytes:
    """What a PNG holds once unpacked. Two zlibs pack the same pixels into different bytes --
    the one a Windows Python has is not the one CI's has -- so the pixels are compared."""
    packed, at = b"", 8
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        if data[at + 4 : at + 8] == b"IDAT":
            packed += data[at + 8 : at + 8 + length]
        at += 12 + length
    return zlib.decompress(packed)


def test_the_icon_is_the_one_the_script_draws() -> None:
    """A mark changed in the script and not drawn again is an installer with the old one."""
    kept = _pictures(ICON.read_bytes())
    drawn = _pictures(_script("make_desktop_icon").build())

    assert set(kept) == set(drawn)
    for size in kept:
        if size == 256:
            assert _pixels_of_a_png(kept[size]) == _pixels_of_a_png(drawn[size])
        else:
            assert kept[size] == drawn[size], size


def test_every_size_is_drawn_on_whole_pixels() -> None:
    icon = _script("make_desktop_icon")

    for size in icon.SIZES:
        padding, square, gap = icon.geometry(size)
        assert 2 * padding + 2 * square + gap == size
        rows = icon.picture(size)
        colours = {pixel for row in rows for pixel in row}
        assert colours == {icon.TILE, icon.RED, icon.INK}, size
        # Red at the top left and the bottom right, as the mark is on the website.
        assert rows[padding][padding] == icon.RED
        assert rows[size - padding - 1][size - padding - 1] == icon.RED
        assert rows[padding][size - padding - 1] == icon.INK


# ------------------------------------------------------------------ the installer's pictures


def _bitmap(data: bytes) -> tuple[int, int, int, int]:
    """A Windows bitmap file's width, height, bits a pixel and compression, from its headers."""
    kind, size, _, _, start = struct.unpack("<2sIHHI", data[:14])
    assert kind == b"BM", "not a bitmap file"
    assert size == len(data) and start == 54
    info, width, height, _, bits, compression = struct.unpack("<IiiHHI", data[14:34])
    assert info == 40
    return width, height, bits, compression


def test_the_installer_s_pages_have_saba_centers_pictures() -> None:
    """electron-builder found no picture of the app's for the installer's pages, and put NSIS's
    own there: a blue panel with a laptop beside *Completing Saba Center Setup*, and on the
    uninstaller's first and last pages (install review, installer A2, the owner's photo 1). The
    panel, and the corner picture of the pages between, are the mark's now, as NSIS shows
    them: a bitmap file of its sizes, 24 bits a pixel and uncompressed, with no opacity. One
    panel for both programs, as electron-builder would take it anyway, named for both."""
    nsis = json.loads(PACKAGE.read_text(encoding="utf-8"))["build"]["nsis"]

    assert nsis["installerSidebar"] == nsis["uninstallerSidebar"] == "build/installerSidebar.bmp"
    assert nsis["installerHeader"] == "build/installerHeader.bmp"
    assert _bitmap(SIDEBAR.read_bytes()) == (164, 314, 24, 0)
    assert _bitmap(HEADER.read_bytes()) == (150, 57, 24, 0)


def test_the_installer_s_pictures_are_the_ones_the_script_draws() -> None:
    """As the icon is: a mark changed in the script and not drawn again is an installer with
    the old one."""
    icon = _script("make_desktop_icon")

    assert SIDEBAR.read_bytes() == icon.as_bmp(icon.sidebar())
    assert HEADER.read_bytes() == icon.as_bmp(icon.header())


def test_the_installer_s_pictures_carry_the_mark() -> None:
    icon = _script("make_desktop_icon")

    for rows, ground in ((icon.sidebar(), icon.TILE), (icon.header(), icon.WHITE)):
        marked = [
            (x, y)
            for y, row in enumerate(rows)
            for x, pixel in enumerate(row)
            if pixel in (icon.RED, icon.INK)
        ]
        left, right = min(x for x, _ in marked), max(x for x, _ in marked)
        top, bottom = min(y for _, y in marked), max(y for _, y in marked)
        assert right - left == bottom - top, "the mark is square"
        # Red at the top left and the bottom right, as the mark is on the website.
        assert rows[top][left] == rows[bottom][right] == icon.RED
        assert rows[top][right] == rows[bottom][left] == icon.INK
        assert {pixel for row in rows for pixel in row} <= {ground, icon.RED, icon.INK, icon.LINE}


def test_a_bitmap_is_written_bottom_row_first_in_padded_rows() -> None:
    """What a reader of a bitmap file expects: a mistake here is a picture upside down, its
    red and blue swapped, or each row slid along by the padding of the one before."""
    icon = _script("make_desktop_icon")
    top, bottom = icon.RED, icon.INK

    data = icon.as_bmp([[top] * 3, [bottom] * 3])  # nine bytes a row, padded to twelve

    assert _bitmap(data) == (3, 2, 24, 0)
    assert data[54:] == (
        bytes(reversed(bottom)) * 3 + b"\0\0\0" + bytes(reversed(top)) * 3 + b"\0\0\0"
    )
