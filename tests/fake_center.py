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
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass, field

import httpx

PREFIX = "/api/v1/center"


@dataclass
class FakeMember:
    email: str
    password: str
    display_name: str | None = None
    switched_on: bool = True
    suspended: bool = False
    enrolled: bool = True
    codes: list[str] = field(default_factory=list)


@dataclass
class FakeSession:
    email: str
    device: dict
    status: str = "active"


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


class FakeCenter:
    def __init__(self) -> None:
        self.members: dict[str, FakeMember] = {}
        self.hand_offs: dict[str, FakeHandOff] = {}
        self.sessions: dict[str, FakeSession] = {}
        self.refresh_tokens: dict[str, str] = {}  # live token -> session id
        self.spent: dict[str, str] = {}  # spent token -> session id
        self.access_tokens: dict[str, str] = {}  # token -> session id
        self.reachable = True
        self.failing = False
        self.throttled = False
        #: The gateway from before D207: a sign-in with no code is refused unread.
        self.before_two_steps = False
        self.requests: list[tuple[str, str, dict]] = []
        self._next_code = 100_000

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

    def exchanges(self) -> list[dict]:
        """Every exchange this gateway was asked for: the bodies, in order."""
        return [body for method, path, body in self.requests if path == "/handoff/exchange"]

    # ---------------------------------------------------------------- the wire

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if not self.reachable:
            raise httpx.ConnectError("no route to Saba Center", request=request)
        if self.failing:
            return httpx.Response(502, text="<html>Bad gateway</html>")
        path = request.url.path.removeprefix(PREFIX)
        body = json.loads(request.content or b"{}") if request.content else {}
        self.requests.append((request.method, path, body))
        if path == "/desktop/sign-in" and request.method == "POST":
            return self._sign_in(body)
        if path == "/handoff/exchange" and request.method == "POST":
            return self._exchange(body)
        if path == "/token/refresh" and request.method == "POST":
            return self._refresh(body)
        if path == "/me" and request.method == "GET":
            return self._me(request)
        if path == "/sign-out" and request.method == "POST":
            return self._sign_out(request)
        return _error(404, "NOT_FOUND", "The requested resource was not found.")

    def _sign_in(self, body: dict) -> httpx.Response:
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
        session_id = secrets.token_hex(8)
        self.sessions[session_id] = FakeSession(
            email=member.email, device=dict(body.get("device") or {})
        )
        return httpx.Response(
            200,
            json={
                **self._tokens(session_id),
                "member": {"email": member.email, "display_name": member.display_name},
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
                **self._tokens(session_id),
                "member": {"email": member.email, "display_name": member.display_name},
                "project": {"key": "tg_sell", "name": "Saba Center"},
            },
        )

    def _tokens(self, session_id: str) -> dict:
        refresh = secrets.token_urlsafe(32)
        access = secrets.token_urlsafe(24)
        self.refresh_tokens[refresh] = session_id
        self.access_tokens[access] = session_id
        return {
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": 600,
        }

    def _refresh(self, body: dict) -> httpx.Response:
        token = str(body.get("refresh_token", ""))
        if token in self.spent:
            self.sessions[self.spent[token]].status = "revoked"
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        session_id = self.refresh_tokens.pop(token, None)
        if session_id is None or self.sessions[session_id].status != "active":
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        self.spent[token] = session_id
        member = self.members[self.sessions[session_id].email]
        if member.suspended or not member.switched_on:
            self.sessions[session_id].status = "revoked"
            if member.suspended:
                return _error(403, "ACCOUNT_SUSPENDED", "This account is suspended.")
            return _error(403, "FORBIDDEN", "This account may not sign in to Saba Center.")
        return httpx.Response(200, json=self._tokens(session_id))

    def _bearer(self, request: httpx.Request) -> FakeSession | None:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        session_id = self.access_tokens.get(token) if scheme.lower() == "bearer" else None
        if session_id is None:
            return None
        session = self.sessions[session_id]
        member = self.members[session.email]
        if session.status != "active" or member.suspended or not member.switched_on:
            return None
        return session

    def _me(self, request: httpx.Request) -> httpx.Response:
        session = self._bearer(request)
        if session is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        member = self.members[session.email]
        return httpx.Response(
            200,
            json={
                "member": {"email": member.email, "display_name": member.display_name},
                "project": {"key": "tg_sell", "name": "Saba Center"},
                "session": {"id": "s", "created_at": "2026-11-12T00:00:00Z", "device_name": None},
            },
        )

    def _sign_out(self, request: httpx.Request) -> httpx.Response:
        session = self._bearer(request)
        if session is None:
            return _error(401, "INVALID_TOKEN", "The credential is not valid.")
        session.status = "revoked"
        return httpx.Response(204)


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
