"""AI on center.sabamobela.com (**D221**): the owner's Claude and Gemini keys, sealed; an assistant
that answers with this app's own reads; the day's brief; *Explain* on an account.

The server's alone. The desktop app neither offers it nor carries the providers' libraries
(`requirements-server.txt`).
"""

from __future__ import annotations

from .assistant import (
    AiLimitReached,
    ask,
    ask_stream,
    explain_account,
    forget_thread,
    make_brief,
    sweep,
    thread_turns,
    threads,
)
from .providers import (
    DEFAULT_MODELS,
    KEY_PAGES,
    LABELS,
    PROVIDERS,
    AiKeyRefused,
    AiProviderBusy,
    AiProviderFailed,
    AiRateLimited,
    provider,
)
from .schedule import scheduled_brief
from .store import AiNotHere

__all__ = [
    "DEFAULT_MODELS",
    "KEY_PAGES",
    "LABELS",
    "PROVIDERS",
    "AiKeyRefused",
    "AiLimitReached",
    "AiNotHere",
    "AiProviderBusy",
    "AiProviderFailed",
    "AiRateLimited",
    "ask",
    "ask_stream",
    "explain_account",
    "forget_thread",
    "make_brief",
    "provider",
    "scheduled_brief",
    "sweep",
    "thread_turns",
    "threads",
]
