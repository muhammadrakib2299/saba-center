"""Who is calling the hub: the website's token, and the installation's proof (H-11).

Two checks, both required on every request of a program:

1. **The access token** (`tokens.py`) -- an Ed25519-signed JWT the website issued (D184): its
   signature against the website's published keys (`keys.py`), its issuer, audience, expiry, and
   the claims the hub acts on: the account, the installation, the kind of program, the tenant,
   the scopes, and the thumbprint of the installation's key (`cnf.jkt`).
2. **The DPoP proof** (`dpop.py`, RFC 9449) -- a JWT the installation signs for this one request
   with its own private key, which never leaves its PC (D186): its signature with the public key
   it carries, that this key is the one the token is bound to, the method and URL, its age, that
   it was never used before, and the hash of the token it goes with.

A token copied off a PC is therefore useless anywhere else: without the installation's key no
proof can be made for it. Every refusal is the same answer to the caller; the reason is logged.
"""

from app.hub.auth.errors import Refused

__all__ = ["Refused"]
