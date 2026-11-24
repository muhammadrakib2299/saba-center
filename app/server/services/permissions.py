"""Who may do what. One matrix, read on the server, never trusted from the browser.

Three roles and a short list of named permissions. A role is a *bundle* of permissions; a
person may carry named grants on top of their role (``users.extra_permissions``), which is
how a member comes to start runs without being made an admin. The browser reads the resolved
set only to decide what to draw — every route that matters asks :func:`allows` itself.

The keys are the application's own verbs, not a generic CRUD grid: this app has exactly one
irreversible action and a handful of consequential ones, and those are what a permission
protects. Adding a key is one line here and one ``Depends(require_permission(...))`` on the
route; adding a role is one entry in :data:`ROLE_PERMISSIONS`.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.states import UserRole


@dataclass(frozen=True, slots=True)
class Permission:
    key: str
    label: str
    description: str
    #: Only an owner may hold it, and it cannot be granted to anyone else.
    owner_only: bool = False


PERMISSIONS: tuple[Permission, ...] = (
    Permission(
        "inventory.write",
        "Change stock",
        "Hold, release, note, verify, re-proxy and set the fate of accounts; act on quarantine "
        "and background tasks.",
    ),
    Permission(
        "sell.run",
        "Sell",
        "Start and stop automated runs, sell by hand, read a login code, settle and review "
        "offers, and refresh prices on demand.",
    ),
    Permission("imports.run", "Import", "Preview and run an import of session pairs."),
    Permission(
        "prices.read",
        "Read live prices",
        "Check real-time buyer prices and capacity remotely with an API key (read-only).",
    ),
    Permission(
        "buyers.manage",
        "Manage buyers",
        "Edit buyer profiles, pin identities, add or retire markers, reconcile.",
    ),
    Permission("sales.manage", "Adjust sales", "Verify, unverify and correct recorded sales."),
    Permission(
        "sellers.manage",
        "Connect Telegram accounts",
        "Connect, configure, disconnect and delete the accounts the app sells from.",
    ),
    Permission(
        "settings.manage",
        "Change settings",
        "Site Settings, backups, and the exit and job controls. Turning a protection off "
        "additionally needs the owner-only override.",
    ),
    Permission(
        "vault.reveal",
        "Reveal stored secrets",
        "Read a stored api_hash, cloud password or login code back out of the vault. Audited.",
    ),
    Permission("vault.lock", "Lock the vault", "Drop the data key and end every session."),
    Permission("users.read", "See people", "The Users page, without editing."),
    Permission(
        "users.manage",
        "Manage people",
        "Create, edit, activate, deactivate and delete members; reset their passwords; "
        "set their team label.",
    ),
    Permission(
        "audit.read",
        "Read everyone's history",
        "The Activity log, and every person's sign-in history rather than only your own.",
    ),
    Permission(
        "hub.read",
        "See the hub",
        "The Hub pages on center.sabamobela.com: every desktop installation, who is online, and "
        "the one event log (D220).",
    ),
    Permission(
        "hub.manage",
        "Set clients' limits",
        "On the Hub pages: each client's limits on what it sends -- files and size per batch, "
        "batches a day (H-24). Recorded at the hub and in the audit trail.",
    ),
    Permission(
        "hub.assign",
        "Assign accounts",
        "On the Hub pages: give accounts to a team computer and take them back, and settle the "
        "accounts in review (H-30). Recorded at the hub and in the audit trail.",
    ),
    Permission(
        "hub.stop",
        "Stop computers",
        "The hub's kill switch (H-33): stop one computer or one client's computers for good at "
        "the hub, or stop every computer until it is turned off again. A reason is asked; each "
        "is recorded at the hub and in the audit trail.",
    ),
    Permission(
        "ai.use",
        "Use AI",
        "The assistant, the day's brief and Explain on center.sabamobela.com (D221): read-only "
        "answers from the owner's AI keys, counted per person and day.",
    ),
    Permission(
        "users.manage_admins",
        "Manage admins",
        "Create, edit and remove admins, and make someone an admin.",
        owner_only=True,
    ),
    Permission(
        "permissions.manage",
        "Grant permissions",
        "Give a person a permission their role does not carry, or take one away.",
        owner_only=True,
    ),
    Permission(
        "ai.manage",
        "Manage AI keys",
        "Add, test, change and remove the Claude and Gemini keys, choose the models and set the "
        "limits (D221). The keys are the owner's billing.",
        owner_only=True,
    ),
    Permission(
        "safety.override",
        "Turn a protection off",
        "Switch off safe mode or the daily backup, and move the backup folder. The one-way "
        "door's last lock.",
        owner_only=True,
    ),
)

BY_KEY: dict[str, Permission] = {p.key: p for p in PERMISSIONS}
ALL: frozenset[str] = frozenset(BY_KEY)
OWNER_ONLY: frozenset[str] = frozenset(p.key for p in PERMISSIONS if p.owner_only)
GRANTABLE: frozenset[str] = ALL - OWNER_ONLY

#: What each role carries before any named grant. The owner holds everything, including the
#: three keys nobody else can be given. A member starts with nothing beyond reading the
#: screens every signed-in person can see; grants are how they earn more.
ROLE_PERMISSIONS: dict[UserRole, frozenset[str]] = {
    UserRole.OWNER: ALL,
    UserRole.ADMIN: GRANTABLE,
    UserRole.MEMBER: frozenset({"prices.read"}),
}


def permissions_for(role: UserRole | str, extra: list[str] | None = None) -> frozenset[str]:
    """The resolved set: the role's bundle plus any grant that is grantable."""
    base = ROLE_PERMISSIONS[UserRole(role)]
    granted = {key for key in (extra or []) if key in GRANTABLE}
    return frozenset(base | granted)


def validate_grants(keys: list[str]) -> list[str]:
    """Normalise a grant list from the edge: known, grantable, de-duplicated, ordered."""
    from ..domain.errors import ValidationError

    unknown = sorted({k for k in keys if k not in BY_KEY})
    if unknown:
        raise ValidationError(f"Unknown permission: {', '.join(unknown)}.")
    reserved = sorted({k for k in keys if k in OWNER_ONLY})
    if reserved:
        raise ValidationError(
            f"{', '.join(reserved)} belongs to the owner and cannot be granted to anyone."
        )
    return sorted(set(keys))


def describe() -> list[dict]:
    """Every permission, for the grants editor. Says which ones are owner-only."""
    return [
        {
            "key": p.key,
            "label": p.label,
            "description": p.description,
            "owner_only": p.owner_only,
            "roles": sorted(role.value for role, keys in ROLE_PERMISSIONS.items() if p.key in keys),
        }
        for p in PERMISSIONS
    ]
