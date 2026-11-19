"""The one refusal of the hub's credential checks."""

from __future__ import annotations


class Refused(Exception):
    """A credential that does not hold. ``reason`` is for the log, never for the caller: telling a
    caller *which* check failed tells a forger what to fix next.

    ``proof`` says whether the DPoP proof (rather than the token) was at fault, which decides the
    `error` code of the `WWW-Authenticate` answer (RFC 9449 §7.1: `invalid_dpop_proof` or
    `invalid_token`) -- the one thing the standard says a client should be told.
    """

    def __init__(self, reason: str, *, proof: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.proof = proof
