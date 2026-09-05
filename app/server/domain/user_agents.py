"""Reading a User-Agent for the login record. Pure, coarse, and honest about not knowing.

A sign-in row wants *Chrome on Windows · desktop*, not a fingerprint. A wrong-but-confident
parse of an exotic UA is worse than a blank, so anything this cannot place is left empty and
the raw string is kept on the row for a person to read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_BROWSERS: tuple[tuple[str, str], ...] = (
    ("Edg/", "Edge"),
    ("EdgA/", "Edge"),
    ("OPR/", "Opera"),
    ("Opera", "Opera"),
    ("Brave", "Brave"),
    ("Vivaldi", "Vivaldi"),
    ("SamsungBrowser", "Samsung Internet"),
    ("Chrome/", "Chrome"),
    ("CriOS/", "Chrome"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("Safari/", "Safari"),
)

_SYSTEMS: tuple[tuple[str, str], ...] = (
    ("Windows", "Windows"),
    ("Android", "Android"),
    ("iPhone", "iOS"),
    ("iPad", "iPadOS"),
    ("Mac OS", "macOS"),
    ("Macintosh", "macOS"),
    ("CrOS", "ChromeOS"),
    ("Linux", "Linux"),
)

_VERSION = re.compile(r"(?:Edg|EdgA|OPR|Chrome|CriOS|Firefox|FxiOS|Version)/(\d+)")


@dataclass(frozen=True, slots=True)
class ParsedAgent:
    browser: str
    """``Chrome``, ``Firefox`` … or ``""`` when nothing recognisable was found."""
    os: str
    """``Windows``, ``macOS``, ``Android`` … or ``""``."""
    device: str
    """``desktop`` · ``mobile`` · ``tablet`` · ``bot`` · ``""``."""

    @property
    def label(self) -> str:
        """The footer's one-line reading — ``Chrome on Windows`` — or ``""``."""
        if self.browser and self.os:
            return f"{self.browser} on {self.os}"
        return self.browser or self.os or ""


def parse_user_agent(user_agent: str | None) -> ParsedAgent:
    ua = (user_agent or "").strip()
    if not ua:
        return ParsedAgent("", "", "")

    lowered = ua.lower()
    automated = any(
        token in lowered
        for token in ("bot", "crawler", "spider", "curl/", "python-requests", "httpx/")
    )
    # Automated clients — the suite's own TestClient among them — are not a browser and
    # must not be dressed as one.
    if automated and not any(token in ua for token, _ in _BROWSERS):
        return ParsedAgent("", "", "bot")

    browser = next((name for token, name in _BROWSERS if token in ua), "")
    system = next((name for token, name in _SYSTEMS if token in ua), "")
    if "iPad" in ua:
        system = "iPadOS"

    if "iPad" in ua or ("Android" in ua and "Mobile" not in ua) or "Tablet" in ua:
        device = "tablet"
    elif "Mobile" in ua or "iPhone" in ua or "Android" in ua:
        device = "mobile"
    elif system or browser:
        device = "desktop"
    else:
        device = ""

    if browser:
        version = _VERSION.search(ua)
        if version and browser != "Safari":
            browser = f"{browser} {version.group(1)}"
    return ParsedAgent(browser, system, device)
