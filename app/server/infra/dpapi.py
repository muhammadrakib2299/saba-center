"""Windows' own sealing of a small secret to the Windows user (DPAPI) — and nothing else.

The installation key (``installation_key``) has to sit on disk between runs, and a file that
holds a private key in the clear is a key anyone who copies the data folder owns. DPAPI seals
bytes so that only the same Windows user on the same PC can open them again: a copy of the file
taken to another PC, or opened by another user, refuses.

Off Windows (CI's Linux, a server) there is nothing to call, so both functions pass their input
through and ``SEALS`` says so — whoever records a sealed blob must record that flag with it.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

#: True when ``protect`` really seals. False means it returns its input unchanged.
SEALS = sys.platform == "win32"

CRYPTPROTECT_UI_FORBIDDEN = 0x1


class DpapiError(Exception):
    """A blob this Windows user cannot open (another user, another PC, damaged), or a refusal."""


if SEALS:

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    def _through(fn, data: bytes) -> bytes:
        buf = ctypes.create_string_buffer(data, len(data))
        src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out = _Blob()
        if not fn(
            ctypes.byref(src), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)
        ):
            raise DpapiError(ctypes.FormatError(ctypes.get_last_error()))
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def protect(data: bytes) -> bytes:
        """Seal ``data`` to this Windows user."""
        return _through(_crypt32.CryptProtectData, data)

    def unprotect(blob: bytes) -> bytes:
        """Open what ``protect`` sealed; ``DpapiError`` when this user cannot."""
        return _through(_crypt32.CryptUnprotectData, blob)

else:

    def protect(data: bytes) -> bytes:
        return data

    def unprotect(blob: bytes) -> bytes:
        return blob
