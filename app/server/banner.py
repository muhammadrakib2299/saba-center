"""Saba TG Sell Automations - Console Brand Banner.

Renders the official robot mascot logo from `saba_logo.svg` in ANSI true-color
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


def get_banner_text(py_name: str | None = None, node_ver: str | None = None) -> str:
    """Generate the formatted ASCII/Unicode brand banner in a clean card box."""
    # Terminal colors matching official saba_logo.svg brand gradients
    CYAN = "\033[38;2;0;229;255m"  # #00e5ff
    TEAL = "\033[38;2;29;233;182m"  # #1de9b6
    PURPLE = "\033[38;2;200;96;255m"  # #c860ff
    WHITE = "\033[97m"
    GRAY = "\033[90m"
    BOLD = "\033[1m"
    RESET = "\033[0m"

    py_str = (py_name or platform.python_version())[:10]
    node_str = (node_ver or _detect_node())[:10]

    return f"""
  {CYAN}╭────────────────────────────────────────────────────────────────────────────╮{RESET}
  {CYAN}│{RESET}       {WHITE}(( {CYAN}●{WHITE} )){RESET}            {BOLD}{WHITE}TG SELL AUTOMATIONS{RESET}                               {CYAN}│{RESET}
  {CYAN}│{RESET}        {CYAN}│ │ │{RESET}             {GRAY}Saba Center · Enterprise Edition{RESET}                  {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}╭────{CYAN}┴─┴─┴{PURPLE}────╮{RESET}        {GRAY}─────────────────────────────────────────────{RESET}     {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}│  {CYAN}╭───────╮{PURPLE}  │{RESET}        {TEAL}●{RESET} {WHITE}Python  {RESET}: {TEAL}{py_str:<10}{RESET} {GRAY}[active interpreter]{RESET}       {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}│  {CYAN}│ {CYAN}◉   {TEAL}◉ {CYAN}│{PURPLE}  │{RESET}        {CYAN}●{RESET} {WHITE}Node.js {RESET}: {CYAN}{node_str:<10}{RESET} {GRAY}[web compiler]{RESET}             {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}│  {CYAN}╰───────╯{PURPLE}  │{RESET}        {PURPLE}●{RESET} {WHITE}Engine  {RESET}: {PURPLE}Dynamic Proxy Matrix & TG Lab{RESET}         {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}│   {GRAY}──═══──{PURPLE}   │{RESET}        {WHITE}●{RESET} {GRAY}Service {RESET}: {WHITE}http://127.0.0.1:8765{RESET}                 {CYAN}│{RESET}
  {CYAN}│{RESET}   {PURPLE}╰─────────────╯{RESET}        {GRAY}─────────────────────────────────────────────{RESET}     {CYAN}│{RESET}
  {CYAN}╰────────────────────────────────────────────────────────────────────────────╯{RESET}
"""


def show_banner(py_name: str | None = None, node_ver: str | None = None) -> None:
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

    print(get_banner_text(py_name=py_name, node_ver=node_ver))


def main() -> int:
    parser = argparse.ArgumentParser(description="TG Sell Brand Banner")
    parser.add_argument("--py", default=None, help="Python version string")
    parser.add_argument("--node", default=None, help="Node.js version string")
    args = parser.parse_args()
    show_banner(py_name=args.py, node_ver=args.node)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
