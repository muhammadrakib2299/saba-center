"""Saba TG Sell Automations - Console Brand Banner.

Renders the official robot mascot logo (the shapes of `app/web/public/favicon.svg`) in ANSI true-color
and displays system environment telemetry.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import platform
import subprocess
import sys


def _detect_node() -> str:
    """Quickly probe Node.js version if available."""
    with contextlib.suppress(Exception):
        proc = subprocess.run(
            ["node", "--version"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    return "Not Detected"


def _service_url(port: str | int | None = None) -> str:
    """Where the app is about to serve — the port by the app's own rule: ``TGSELL_PORT`` from the
    window, else ``.env``, else 8765 (``config.Settings.port``). It was a hard-coded 8765, so a
    start on another port announced the wrong one. A banner must never stop a start, so anything
    that goes wrong reading the settings shows the default.

    ``start.bat`` passes the port it resolved itself: it runs this on the system Python, which
    usually cannot import the app's settings, so reading them here fell back to 8765 whatever
    ``TGSELL_PORT`` said."""
    with contextlib.suppress(TypeError, ValueError):
        if port is not None and 0 < int(port) < 65536:
            return f"http://127.0.0.1:{int(port)}"
    resolved = 8765
    with contextlib.suppress(Exception):
        from .config import get_settings

        resolved = int(get_settings().port)
    return f"http://127.0.0.1:{resolved}"


def get_banner_text(
    py_name: str | None = None, node_ver: str | None = None, port: str | None = None
) -> str:
    """Generate the formatted ASCII/Unicode brand banner in a clean card box."""
    # Terminal colors matching the brand mark (favicon.svg)
    CYAN = "\033[38;2;0;229;255m"  # #00e5ff
    TEAL = "\033[38;2;29;233;182m"  # #1de9b6
    PURPLE = "\033[38;2;200;96;255m"  # #c860ff
    WHITE = "\033[97m"
    GRAY = "\033[90m"
    BOLD = "\033[1m"
    RESET = "\033[0m"

    py_str = (py_name or platform.python_version())[:10]
    node_str = (node_ver or _detect_node())[:10]
    # Padded to the width the box was drawn for, so its right edge stays put whatever the port.
    service = _service_url(port)[:38]

    return f"""
  {CYAN}╭────────────────────────────────────────────────────────────────────────────╮{RESET}
  {CYAN}│{RESET}       {WHITE}(( {CYAN}●{WHITE} )){RESET}            {BOLD}{WHITE}TG SELL AUTOMATIONS{RESET}                               {CYAN}│{RESET}
  {CYAN}│{RESET}        {CYAN}│ │ │{RESET}             {GRAY}Saba Center · Enterprise Edition{RESET}                  {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}╭────{CYAN}┴─┴─┴{PURPLE}────╮{RESET}        {GRAY}─────────────────────────────────────────────{RESET}     {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}│  {CYAN}╭───────╮{PURPLE}  │{RESET}        {TEAL}●{RESET} {WHITE}Python  {RESET}: {TEAL}{py_str:<10}{RESET} {GRAY}[active interpreter]{RESET}       {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}│  {CYAN}│ {CYAN}◉   {TEAL}◉ {CYAN}│{PURPLE}  │{RESET}        {CYAN}●{RESET} {WHITE}Node.js {RESET}: {CYAN}{node_str:<10}{RESET} {GRAY}[web compiler]{RESET}             {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}│  {CYAN}╰───────╯{PURPLE}  │{RESET}        {PURPLE}●{RESET} {WHITE}Engine  {RESET}: {PURPLE}Dynamic Proxy Matrix & TG Lab{RESET}         {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}│   {GRAY}──═══──{PURPLE}   │{RESET}        {WHITE}●{RESET} {GRAY}Service {RESET}: {WHITE}{service:<38}{RESET}{CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}╰─────────────╯{RESET}        {GRAY}─────────────────────────────────────────────{RESET}     {CYAN}│{RESET}
  {CYAN}╰────────────────────────────────────────────────────────────────────────────╯{RESET}
"""


def show_banner(
    py_name: str | None = None, node_ver: str | None = None, port: str | None = None
) -> None:
    """Print the banner safely in UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8", errors="replace")

    # Enable Virtual Terminal Sequences on Windows console if needed
    if os.name == "nt":
        with contextlib.suppress(Exception):
            import ctypes

            kernel32 = ctypes.windll.kernel32
            # STD_OUTPUT_HANDLE = -11
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)

    print(get_banner_text(py_name=py_name, node_ver=node_ver, port=port))


def main() -> int:
    parser = argparse.ArgumentParser(description="TG Sell Brand Banner")
    parser.add_argument("--py", default=None, help="Python version string")
    parser.add_argument("--node", default=None, help="Node.js version string")
    parser.add_argument("--port", default=None, help="the port the launcher resolved")
    args = parser.parse_args()
    show_banner(py_name=args.py, node_ver=args.node, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
