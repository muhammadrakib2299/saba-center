"""A Saba Center that answers like the real one, in memory, for the tests (**D115**).

The website's gateway (``saba-mobela-website-platform``, ``apps/api/src/saba_api/center``) is
what this app signs people in through. This fake keeps its contract — the paths, the bodies, the
error envelope, the order of the checks, every code working once, a refresh token spent once —
so the tests here exercise the same answers the real one gives. Not a test module.

The gateway shows this app's project as *Saba Center* since 2026-11-18 (the website's CG-13;
it said *TG Sell Automation* before). The key is ``tg_sell`` as it always was.

**A sign-in in two steps** (**D207**; the website's CG-16): sent with no ``code``, the gateway
checks the password and the account, and answers ``403 MFA_REQUIRED`` naming ``body.code`` as
``code_required`` — the code is what is next. ``before_two_steps`` makes this fake the gateway
from before that: its validation refuses a body with no code (``422``, ``body.code: missing``)
before it looks at anything, which is what a PC updated ahead of the website meets.

**The hand-off** (the website's CG-15a, commit ``7a3cc44``): ``hand_off`` stands for what its
``authorize`` does for a browser signed in there — a code, good once and for a minute, bound to
the challenge the app sent — and ``/handoff/exchange`` answers as the real one was built to:
one ``401`` for a code that is unknown, used, expired, another project's or shown with the
wrong verifier; a used code shown again also ends the session its first use opened.

**Keys** (**D210**; the website's DPoP): a call that carries a proof makes a session *bound* to
the proof's key — its access token carries ``cnf.jkt`` and is only good as ``DPoP`` with a proof
that has ``ath``; a call with none makes the unbound session every one was before, good only as
``Bearer``. ``device_code`` stands for the website's device ``authorize`` and ``/device/token``
spends it for the key it was issued to; ``unbound_session`` and ``last_request`` are for tests.

**A revoked installation** (the website's HB-14): ``revoke`` stands for the Admin Portal's
*revoke* on one member's computer. The website keeps an installation per account and key, and a
revoked one opens nothing again: a sign-in or a device token that proves that key for that
account is refused after the code and the switch, with ``FORBIDDEN`` and the website's own
sentence, as the real one answers today. ``revoked_with`` is the code it answers with, for the
day the website gives it one of its own.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import uuid
from dataclasses import dataclass, field
from email.utils import formatdate

import httpx
import jwt

from app.server.infra import center

PREFIX = "/api/v1/center"

#: What the fake signs its access tokens with: long enough that PyJWT does not warn.
_TOKEN_KEY = "fake-center-signing-key-for-tests-0000"


@dataclass
class FakeMember:
    email: str
    password: str
    display_name: str | None = None
    switched_on: bool = True
    suspended: bool = False
    enrolled: bool = True
    codes: list[str] = field(default_factory=list)
    #: The member's account id at the website, sent as ``member.account_id`` (D254).
    account_id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class FakeClient:
    """A client of the website's, as its client lookups answer for a team project (D254)."""

    email: str
    display_name: str | None = None
    status: str = "active"
    account_id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class FakeSession:
    email: str
    device: dict
    status: str = "active"
    jkt: str | None = None  # the key the session is bound to; None before D210


@dataclass
class FakeDeviceCode:
    """A code the website gave a browser for the device flow: bound to a challenge, a
    redirect and the thumbprint of the key the app named."""

    email: str
    challenge: str
    redirect_uri: str
    jkt: str
    project: str = "tg_sell"
    used: bool = False


@dataclass
class FakeHandOff:
    """A code the website gave a browser: whose, for which project, bound to which challenge."""

    email: str
    challenge: str
    project: str = "tg_sell"
    used: bool = False
    expired: bool = False
    session_id: str | None = None


def challenge_of(verifier: str) -> str:
    """The challenge a verifier answers: unpadded base64url of its SHA-256 (PKCE, S256)."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _thumbprint(jwk: dict) -> str:
    """RFC 7638, for an Ed25519 public key."""
    members = {k: jwk[k] for k in ("crv", "kty", "x")}
    canonical = json.dumps(members, sort_keys=True, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(hashlib.sha256(canonical).digest()).rstrip(b"=").decode()


#: The website's window for a proof's ``iat`` (its `center/dpop.py`): 5 s ahead, 60 s behind.
PROOF_FUTURE_SECONDS = 5
PROOF_PAST_SECONDS = 60


def _proven_key(
    request: httpx.Request, *, access_token: str | None = None, now: float | None = None
) -> str | None:
    """The thumbprint of the key that signed the request's proof, or None for no proof or one
    that does not hold: not a ``dpop+jwt`` signed EdDSA, not this method, not this URL, not this
    token, not signed by its key, or -- as the website checks it (D218) -- made at a time outside
    its window by the gateway's own clock (``now``)."""
    proofs = request.headers.get_list("dpop")
    if len(proofs) != 1:
        return None
    try:
        header = jwt.get_unverified_header(proofs[0])
        if header.get("typ") != "dpop+jwt" or header.get("alg") != "EdDSA":
            return None
        jwk = header["jwk"]
        claims = jwt.decode(
            proofs[0],
            jwt.PyJWK(jwk).key,
            algorithms=["EdDSA"],
            options={"verify_aud": False, "verify_iat": False},
        )
        thumbprint = _thumbprint(jwk)
    except (jwt.PyJWTError, KeyError, TypeError):
        return None
    issued = claims.get("iat")
    clock = time.time() if now is None else now
    if not isinstance(issued, int) or not (
        clock - PROOF_PAST_SECONDS <= issued <= clock + PROOF_FUTURE_SECONDS
    ):
        return None
    if claims.get("htm") != request.method:
        return None
    if claims.get("htu") != str(request.url).split("?")[0]:
        return None
    if access_token is None:
        return thumbprint if "ath" not in claims else None
    digest = hashlib.sha256(access_token.encode()).digest()
    ath = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return thumbprint if claims.get("ath") == ath else None


class FakeCenter:
    def __init__(self) -> None:
        self.members: dict[str, FakeMember] = {}
        self.hand_offs: dict[str, FakeHandOff] = {}
        self.device_codes: dict[str, FakeDeviceCode] = {}
        self.sessions: dict[str, FakeSession] = {}
        self.refresh_tokens: dict[str, str] = {}  # live token -> session id
        self.spent: dict[str, str] = {}  # spent token -> session id
        self.access_tokens: dict[str, str] = {}  # token -> session id
        self.reachable = True
        self.failing = False
        self.throttled = False
        #: The gateway from before D207: a sign-in with no code is refused unread.
        self.before_two_steps = False
        #: How far this gateway's clock is ahead of the PC's, in seconds (D218): its answers'
        #: ``Date`` header and its window for a proof's ``iat`` both follow it.
        self.clock_ahead = 0.0
        self.requests: list[tuple[str, str, dict]] = []
        self.sent: list[httpx.Request] = []  # the requests as they came, headers included
        #: (member, key thumbprint) revoked at the Admin Portal, and the code that says so.
        self.revoked: set[tuple[str, str]] = set()
        self.revoked_with = "FORBIDDEN"
        self._next_code = 100_000
        #: The version the website offers this project's program (`GET /update`, 2026-11-29),
        #: set with `offer`; None while none is.
        self.offered: dict | None = None
        #: The website's clients, by account id, as its lookups answer a team project (D254).
        self.clients: dict[str, FakeClient] = {}
        #: Whether members may look clients up (*Clients: View*); off, the lookups answer 403.
        self.may_find_clients = True
        #: A website from before D254: no lookups at all, so a plain NOT_FOUND for their paths.
        self.without_client_lookups = False
        #: A status the lookups answer instead (429 for the website's own rate limit, say).
        self.client_lookups_refused_with: int | None = None

    def client(self, email: str, display_name: str | None = None, **changes: object) -> FakeClient:
        """A client of the website's, found by its lookups (D254)."""
        made = FakeClient(email=email.lower(), display_name=display_name, **changes)  # type: ignore[arg-type]
        self.clients[made.account_id] = made
        return made

    def offer(
        self,
        version: str,
        installer: bytes = b"MZ a synthetic installer, not a program",
        *,
        released_at: str = "2026-11-28T00:00:00+00:00",
        sha256: str | None = None,
    ) -> bytes:
        """The website offering ``version``, with ``installer`` as its file. ``sha256`` names
        other bytes than the file's, for an installer that is not the one named."""
        self.offered = {
            "version": version,
            "released_at": released_at,
            "installer": installer,
            "sha256": sha256 or hashlib.sha256(installer).hexdigest(),
        }
        return installer

    # ---------------------------------------------------------------- the people

    def member(self, email: str, password: str, **changes: object) -> FakeMember:
        made = FakeMember(email=email.lower(), password=password, **changes)  # type: ignore[arg-type]
        self.members[made.email] = made
        return made

    def code(self, email: str) -> str:
        """A fresh code from the member's authenticator. Each works once."""
        self._next_code += 7
        code = str(self._next_code)[-6:]
        self.members[email.lower()].codes.append(code)
        return code

    def revoke(self, email: str, jkt: str) -> None:
        """The Admin Portal's *revoke* on this member's installation with key ``jkt``: its
        sessions end, and the key opens nothing for this member again."""
        self.revoked.add((email.lower(), jkt))
        for session in self.sessions.values():
            if session.email == email.lower() and session.jkt == jkt:
                session.status = "revoked"

    def _revoked(self, email: str, jkt: str | None) -> httpx.Response | None:
        """The website's ``installation_revoked``, for a key it no longer registers."""
        if jkt is None or (email, jkt) not in self.revoked:
            return None
        return _error(
            403,
            self.revoked_with,
            "This computer's access to Saba Center was revoked. "
            "Sign in again to set it up as a new computer.",
        )

    def live_sessions(self, email: str) -> list[FakeSession]:
        return [
            s for s in self.sessions.values() if s.email == email.lower() and s.status == "active"
        ]

    def hand_off(self, email: str, challenge: str, *, project: str = "tg_sell") -> str:
        """The website's ``authorize``, for a browser signed in there as ``email`` with the
        project's switch on: a one-time code bound to the challenge the app sent."""
        code = secrets.token_urlsafe(32)
        self.hand_offs[code] = FakeHandOff(
            email=email.lower(), challenge=challenge, project=project
        )
        return code

    def device_code(
        self, email: str, challenge: str, *, redirect_uri: str, jkt: str, project: str = "tg_sell"
    ) -> str:
        """The website's device ``authorize``, for a browser signed in there as ``email``: a
        one-time code bound to the challenge, the redirect and the key (``dpop_jkt``) the app
        sent."""
        code = secrets.token_urlsafe(32)
        self.device_codes[code] = FakeDeviceCode(
            email=email.lower(),
            challenge=challenge,
            redirect_uri=redirect_uri,
            jkt=jkt,
            project=project,
        )
        return code

    def unbound_session(self, email: str) -> center.Tokens:
        """A live session made with no proof, as every session was before D210."""
        session_id = secrets.token_hex(8)
        self.sessions[session_id] = FakeSession(email=email.lower(), device={})
        made = self._tokens(session_id, None)
        return center.Tokens(made["access_token"], made["refresh_token"], made["expires_in"])

    def last_request(self, path: str) -> httpx.Request:
        """The newest request this gateway was given for ``path`` (headers and all)."""
        return next(r for r in reversed(self.sent) if r.url.path.removeprefix(PREFIX) == path)

    def exchanges(self) -> list[dict]:
        """Every exchange this gateway was asked for: the bodies, in order."""
        return [body for method, path, body in self.requests if path == "/handoff/exchange"]

    # ---------------------------------------------------------------- the wire

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def now(self) -> float:
        return time.time() + self.clock_ahead

    def _handle(self, request: httpx.Request) -> httpx.Response:
        response = self._dispatch(request)
        response.headers["Date"] = formatdate(self.now(), usegmt=True)
        return response

    def _dispatch(self, request: httpx.Request) -> httpx.Response:
        if not self.reachable:
            raise httpx.ConnectError("no route to Saba Center", request=request)
        if self.failing:
            return httpx.Response(502, text="<html>Bad gateway</html>")
        path = request.url.path.removeprefix(PREFIX)
        body = json.loads(request.content or b"{}") if request.content else {}
        self.requests.append((request.method, path, body))
        self.sent.append(request)
        if path == "/desktop/sign-in" and request.method == "POST":
            return self._sign_in(request, body)
        if path == "/handoff/exchange" and request.method == "POST":
            return self._exchange(body)
        if path == "/device/token" and request.method == "POST":
            return self._device_token(request, body)
        if path == "/token/refresh" and request.method == "POST":
            return self._refresh(request, body)
        if path == "/me" and request.method == "GET":
            return self._me(request)
        if path == "/sign-out" and request.method == "POST":
            return self._sign_out(request)
        if path == "/update" and request.method == "GET":
            return self._update(request)
        if path == "/update/installer" and request.method == "GET":
            return self._update_installer(request)
        if path == "/clients" and request.method == "GET" and not self.without_client_lookups:
            return self._find_clients(request)
        if (
            path.startswith("/clients/")
            and request.method == "GET"
            and not self.without_client_lookups
        ):
            return self._get_client(request, path.removeprefix("/clients/"))
        return _error(404, "NOT_FOUND", "The requested resource was not found.")

    def _client_out(self, client: FakeClient) -> dict:
        return {
            "account_id": client.account_id,
            "email": client.email,
            "display_name": client.display_name,
            "status": client.status,
            "created_at": "2026-11-20T00:00:00Z",
        }

    def _find_clients(self, request: httpx.Request) -> httpx.Response:
        """As the website's `GET /center/clients` answers (its CG-17, D254): a member with
        *Clients: View* searching by address or name; closed clients never listed."""
        if self._authorized(request) is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        if self.client_lookups_refused_with is not None:
            return _error(self.client_lookups_refused_with, "RATE_LIMITED", "Too many requests.")
        if not self.may_find_clients:
            return _error(403, "FORBIDDEN", "You do not have permission to do this.")
        needle = (request.url.params.get("q") or "").strip().lower()
        limit = int(request.url.params.get("limit") or 10)
        found = [
            self._client_out(client)
            for client in self.clients.values()
            if client.status != "closed"
            and (needle in client.email or needle in (client.display_name or "").lower())
        ]
        return httpx.Response(200, json={"items": found[:limit]})

    def _get_client(self, request: httpx.Request, account_id: str) -> httpx.Response:
        """As the website's `GET /center/clients/{id}`: the client, or CLIENT_NOT_FOUND for an id
        that is none of its clients (unknown, staff, the first System Admin, alike)."""
        if self._authorized(request) is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        if not self.may_find_clients:
            return _error(403, "FORBIDDEN", "You do not have permission to do this.")
        client = self.clients.get(account_id.lower())
        if client is None:
            return _error(404, "CLIENT_NOT_FOUND", "No client has that account ID.")
        return httpx.Response(200, json=self._client_out(client))

    def _sign_in(self, request: httpx.Request, body: dict) -> httpx.Response:
        # As the website does: a proof that is sent is checked before the password (D218).
        if request.headers.get_list("dpop") and _proven_key(request, now=self.now()) is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        if "code" not in body and self.before_two_steps:
            # The body is refused as it is read, before the project or the password.
            return _error(
                422,
                "VALIDATION_FAILED",
                "Some fields are invalid.",
                fields=[{"field": "body.code", "reason": "missing"}],
            )
        if body.get("project") != "tg_sell":
            return _error(404, "NOT_FOUND", "There is no such project.")
        if self.throttled:
            return _error(429, "AUTH_THROTTLED", "Too many attempts.", retry_after=300)
        member = self.members.get(str(body.get("email", "")).strip().lower())
        if member is None or member.password != body.get("password"):
            return _error(401, "INVALID_CREDENTIALS", "The email address or password is incorrect.")
        if member.suspended:
            return _error(403, "ACCOUNT_SUSPENDED", "This account is suspended.")
        if not member.enrolled:
            return _error(
                403,
                "MFA_REQUIRED",
                "This account has no authenticator. Sign in to the Admin Portal once to add "
                "one, then sign in here with its code.",
            )
        if "code" not in body:
            # The first half (D207): the password is right, and the code is what is next.
            # Whether the account may use the project is still told to nobody.
            return _error(
                403,
                "MFA_REQUIRED",
                "Enter the code from your authenticator.",
                fields=[{"field": "body.code", "reason": "code_required"}],
            )
        code = str(body.get("code", ""))
        if code not in member.codes:
            return _error(
                422,
                "VALIDATION_FAILED",
                "That code is not valid. Use the newest code from your authenticator.",
                fields=[{"field": "body.code", "reason": "invalid_code"}],
            )
        member.codes.remove(code)  # used: never again
        if not member.switched_on:
            return _error(
                403,
                "FORBIDDEN",
                "This account may not sign in to Saba Center. A team manager can "
                "switch it on in Team Management.",
            )
        jkt = _proven_key(request, now=self.now())
        revoked = self._revoked(member.email, jkt)
        if revoked is not None:
            return revoked
        session_id = secrets.token_hex(8)
        self.sessions[session_id] = FakeSession(
            email=member.email, device=dict(body.get("device") or {})
        )
        self.sessions[session_id].jkt = jkt
        return httpx.Response(
            200,
            json={
                **self._tokens(session_id, jkt),
                "member": {
                    "email": member.email,
                    "display_name": member.display_name,
                    "account_id": member.account_id,
                },
                "project": {"key": "tg_sell", "name": "Saba Center"},
            },
        )

    def _device_token(self, request: httpx.Request, body: dict) -> httpx.Response:
        if body.get("project") != "tg_sell":
            return _error(404, "NOT_FOUND", "There is no such project.")
        if self.throttled:
            return _error(429, "RATE_LIMITED", "Too many requests.", retry_after=60)
        refused = _error(401, "INVALID_TOKEN", "The credential is not valid.")
        offer = self.device_codes.get(str(body.get("code", "")))
        if offer is None or offer.used or offer.project != body.get("project"):
            return refused
        if challenge_of(str(body.get("code_verifier", ""))) != offer.challenge:
            return refused  # and the code is left unspent
        if body.get("redirect_uri") != offer.redirect_uri:
            return refused
        if _proven_key(request, now=self.now()) != offer.jkt:
            return refused
        offer.used = True
        member = self.members[offer.email]
        if member.suspended:
            return _error(403, "ACCOUNT_SUSPENDED", "This account is suspended.")
        if not member.switched_on:
            return _error(
                403,
                "FORBIDDEN",
                "This account may not sign in to Saba Center. A team manager can "
                "switch it on in Team Management.",
            )
        revoked = self._revoked(member.email, offer.jkt)
        if revoked is not None:
            return revoked
        session_id = secrets.token_hex(8)
        self.sessions[session_id] = FakeSession(
            email=member.email, device=dict(body.get("device") or {}), jkt=offer.jkt
        )
        return httpx.Response(
            200,
            json={
                **self._tokens(session_id, offer.jkt),
                "member": {
                    "email": member.email,
                    "display_name": member.display_name,
                    "account_id": member.account_id,
                },
                "project": {"key": "tg_sell", "name": "Saba Center"},
            },
        )

    def _exchange(self, body: dict) -> httpx.Response:
        if body.get("project") != "tg_sell":
            return _error(404, "NOT_FOUND", "There is no such project.")
        if self.throttled:
            return _error(429, "RATE_LIMITED", "Too many requests.", retry_after=60)
        refused = _error(401, "INVALID_TOKEN", "The credential is not valid.")
        offer = self.hand_offs.get(str(body.get("code", "")))
        if offer is None or offer.expired or offer.project != body.get("project"):
            return refused
        if offer.used:
            # Shown a second time: whoever holds it is not the one it was made for, so the
            # session its first use opened is ended too.
            if offer.session_id is not None:
                self.sessions[offer.session_id].status = "revoked"
            return refused
        if challenge_of(str(body.get("code_verifier", ""))) != offer.challenge:
            return refused  # and the code is left unspent
        offer.used = True
        member = self.members[offer.email]
        if member.suspended:
            return _error(403, "ACCOUNT_SUSPENDED", "This account is suspended.")
        if not member.switched_on:
            return _error(
                403,
                "FORBIDDEN",
                "This account may not sign in to Saba Center. A team manager can "
                "switch it on in Team Management.",
            )
        session_id = secrets.token_hex(8)
        offer.session_id = session_id
        self.sessions[session_id] = FakeSession(
            email=member.email, device=dict(body.get("device") or {})
        )
        return httpx.Response(
            200,
            json={
                **self._tokens(session_id, None),
                "member": {
                    "email": member.email,
                    "display_name": member.display_name,
                    "account_id": member.account_id,
                },
                "project": {"key": "tg_sell", "name": "Saba Center"},
            },
        )

    def _tokens(self, session_id: str, jkt: str | None) -> dict:
        refresh = secrets.token_urlsafe(32)
        access = jwt.encode(
            {"sid": session_id, "jti": secrets.token_urlsafe(12)}
            | ({"cnf": {"jkt": jkt}} if jkt else {}),
            _TOKEN_KEY,
            algorithm="HS256",
        )
        self.refresh_tokens[refresh] = session_id
        self.access_tokens[access] = session_id
        return {
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "DPoP" if jkt else "Bearer",
            "expires_in": 600,
        }

    def _refresh(self, request: httpx.Request, body: dict) -> httpx.Response:
        token = str(body.get("refresh_token", ""))
        if token in self.spent:
            self.sessions[self.spent[token]].status = "revoked"
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        session_id = self.refresh_tokens.pop(token, None)
        if session_id is None or self.sessions[session_id].status != "active":
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        bound_to = self.sessions[session_id].jkt
        if bound_to is not None and _proven_key(request, now=self.now()) != bound_to:
            self.refresh_tokens[token] = session_id  # a refusal that spends nothing
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        self.spent[token] = session_id
        member = self.members[self.sessions[session_id].email]
        if member.suspended or not member.switched_on:
            self.sessions[session_id].status = "revoked"
            if member.suspended:
                return _error(403, "ACCOUNT_SUSPENDED", "This account is suspended.")
            return _error(403, "FORBIDDEN", "This account may not sign in to Saba Center.")
        return httpx.Response(200, json=self._tokens(session_id, bound_to))

    def _authorized(self, request: httpx.Request) -> FakeSession | None:
        """The session a request proves, as ``center/auth.py`` decides it: a bound token only
        as ``DPoP`` with a proof of its key that has ``ath``; an unbound one only as ``Bearer``."""
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        scheme = scheme.lower()
        session_id = self.access_tokens.get(token) if scheme in ("bearer", "dpop") else None
        if session_id is None:
            return None
        bound = jwt.decode(token, options={"verify_signature": False}).get("cnf", {}).get("jkt")
        if bound is None:
            if scheme != "bearer":
                return None
        elif scheme != "dpop" or _proven_key(request, access_token=token, now=self.now()) != bound:
            return None
        session = self.sessions[session_id]
        member = self.members[session.email]
        if session.status != "active" or member.suspended or not member.switched_on:
            return None
        return session

    def _me(self, request: httpx.Request) -> httpx.Response:
        session = self._authorized(request)
        if session is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        member = self.members[session.email]
        return httpx.Response(
            200,
            json={
                "member": {
                    "email": member.email,
                    "display_name": member.display_name,
                    "account_id": member.account_id,
                },
                "project": {"key": "tg_sell", "name": "Saba Center"},
                "session": {"id": "s", "created_at": "2026-11-12T00:00:00Z", "device_name": None},
            },
        )

    def _sign_out(self, request: httpx.Request) -> httpx.Response:
        session = self._authorized(request)
        if session is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        session.status = "revoked"
        return httpx.Response(204)

    def _update(self, request: httpx.Request) -> httpx.Response:
        """As the website's `GET /center/update` answers it: the version offered, or none."""
        if self._authorized(request) is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        if self.offered is None:
            return httpx.Response(200, json={"version": None})
        return httpx.Response(
            200,
            json={
                "version": self.offered["version"],
                "released_at": self.offered["released_at"],
                "size_bytes": len(self.offered["installer"]),
                "checksum_sha256": self.offered["sha256"],
            },
        )

    def _update_installer(self, request: httpx.Request) -> httpx.Response:
        """The installer, as the website streams it: to an installation only -- a bound token
        with its proof -- and only for the version offered now."""
        if self._authorized(request) is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        if not request.headers.get("authorization", "").lower().startswith("dpop "):
            return _error(403, "FORBIDDEN", "Only an installed program downloads its own update.")
        if self.offered is None or request.url.params.get("version") != self.offered["version"]:
            return _error(404, "NOT_FOUND", "That version is not the one offered.")
        return httpx.Response(
            200,
            content=self.offered["installer"],
            headers={"Content-Type": "application/octet-stream"},
        )


def _error(
    status: int,
    code: str,
    message: str,
    *,
    fields: list[dict] | None = None,
    retry_after: int | None = None,
) -> httpx.Response:
    details = None
    if fields is not None or retry_after is not None:
        details = {"fields": fields or [], "retry_after_seconds": retry_after}
    return httpx.Response(
        status,
        json={
            "error": {
                "code": code,
                "message": message,
                "request_id": "req-test",
                "details": details,
            }
        },
    )


def sign_in_as_the_owner(
    client,
    fake: FakeCenter,
    headers: dict,
    *,
    email: str = "owner@example.test",
    password: str = "Passw0rd-Test1",
    pin: str | None = "24680",
):
    """The first person on a new PC, signed in through Saba Center, with a PIN chosen.

    What every test that needs *a person, signed in* starts from since **D115**: the member is
    switched on at the fake gateway, signs in with a fresh code, and — as the gate asks of
    everyone before the app opens — chooses a screen-lock PIN. Returns the sign-in's answer.
    """
    if email.lower() not in fake.members:
        fake.member(email, password)
    signed_in = client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": password, "code": fake.code(email)},
        headers=headers,
    )
    assert signed_in.status_code == 200, signed_in.text
    if pin is not None:
        pinned = client.put(
            "/api/v1/auth/screen/pin", json={"pin": pin, "password": password}, headers=headers
        )
        assert pinned.status_code == 200, pinned.text
    return signed_in
