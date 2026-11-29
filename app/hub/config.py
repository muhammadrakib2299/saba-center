"""The hub's settings, from the environment (`SABA_HUB_*`).

The hub checks tokens with the website's *public* keys (D184), so most of what it needs to know
is where to fetch them and what a token must say. The one secret is its database address
(`SABA_HUB_DATABASE_URL`, H-10), which is never logged and never has a default.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class HubSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SABA_HUB_", extra="ignore")

    #: The website's JSON Web Key Set (website HB-10). HTTPS only: a key set fetched in the
    #: clear could be anyone's.
    jwks_url: str = "https://sabamobela.com/api/v1/center/jwks"
    #: What the website writes in `iss`, and the audience it writes for the hub (D184).
    issuer: str = "saba-center"
    audience: str = "saba-hub"
    #: The hub's own public address. A DPoP proof names the URL it was made for (`htu`), and it
    #: is compared with this address and the request's path -- never with the request's `Host`,
    #: which a client chooses.
    public_url: str = "https://hub.sabamobela.com"
    #: How long the key set is kept before it is fetched again, and how often at most an unknown
    #: key id may make it be fetched early (a rotation, or someone trying ids).
    jwks_cache_seconds: int = Field(default=300, ge=30, le=3600)
    jwks_refetch_seconds: int = Field(default=30, ge=5, le=300)
    #: How long a key set that can no longer be fetched is still used. The website being down for
    #: a few minutes should not stop every desktop; a key set from yesterday should not be trusted.
    jwks_stale_grace_seconds: int = Field(default=3600, ge=0, le=86400)
    #: A DPoP proof's age limit, and how far ahead of the hub's clock it may be (RFC 9449 §11.1).
    dpop_max_age_seconds: int = Field(default=60, ge=10, le=300)
    dpop_clock_skew_seconds: int = Field(default=5, ge=0, le=60)
    #: The hub's own PostgreSQL (D182, D193), through pg8000 as the website's is. Unset: the hub
    #: runs without one -- its health and its door answer, and the proof ids it has seen are
    #: kept in this process alone, which is right for one process and wrong for two.
    database_url: str | None = Field(default=None, repr=False)
    #: Center's public key (H-16, D220): the staff process (`python -m app.hub staff`) takes an
    #: assertion center signed with the private half, and nothing else. A PEM, base64-encoded on
    #: one line as `deploy/deploy.sh` writes it. Unset: the staff routes answer nobody.
    dashboard_public_key: str | None = Field(default=None, repr=False)
    #: Where clients' sealed files wait for the worker (H-20): a volume of the hub's own on the
    #: server (`/var/lib/saba-hub/intake`). Unset: the intake routes answer that the hub cannot
    #: take files now.
    intake_dir: Path | None = None
    #: The intake key (H-21, D223): clients seal their files to its public half. The worker
    #: alone holds the private half; the door publishes the public half, signed with
    #: `signing_key`, whose public half is built into the clients' app. Raw keys, base64url.
    intake_kid: str = Field(default="i1", pattern=r"^[A-Za-z0-9_-]{1,32}$")
    intake_public_key: str | None = None
    intake_private_key: str | None = Field(default=None, repr=False)
    signing_key: str | None = Field(default=None, repr=False)
    #: The master key that wraps every account's data key, and the key of the blind index
    #: (H-22, D223). Not in the database; the worker's (and later the lease's) only.
    master_key: str | None = Field(default=None, repr=False)
    master_key_id: str = Field(default="m1", pattern=r"^[A-Za-z0-9_-]{1,16}$")
    blind_key: str | None = Field(default=None, repr=False)
    #: Optional dedicated HMAC key for cross-computer offer marks (`app/hub/offers.py`).
    #: When unset, the door derives a domain-separated key from ``signing_key`` so the
    #: worker-only ``blind_key`` and ``master_key`` never reach the door process (D223).
    offer_key: str | None = Field(default=None, repr=False)
    #: Where accounts' files are kept, ciphertext only (H-22): the worker's volume.
    files_dir: Path | None = None

    @field_validator("jwks_url", "public_url")
    @classmethod
    def _https_only(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("must be an https:// address")
        return value.rstrip("/")

    @field_validator("database_url")
    @classmethod
    def _postgresql_only(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("postgresql+pg8000://"):
            raise ValueError("must be a postgresql+pg8000:// address")
        return value


@lru_cache(maxsize=1)
def get_hub_settings() -> HubSettings:
    return HubSettings()
