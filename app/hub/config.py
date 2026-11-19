"""The hub's settings, from the environment (`SABA_HUB_*`).

Nothing here is a secret yet: the hub checks tokens with the website's *public* keys (D184), so
the first thing it needs to know is only where to fetch them and what a token must say.
"""

from __future__ import annotations

from functools import lru_cache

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

    @field_validator("jwks_url", "public_url")
    @classmethod
    def _https_only(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("must be an https:// address")
        return value.rstrip("/")


@lru_cache(maxsize=1)
def get_hub_settings() -> HubSettings:
    return HubSettings()
