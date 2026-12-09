from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AuthConfigRead(BaseModel):
    """Frontend (Keycloak JS) үшін ашық OIDC конфигурациясы (құпиясыз)."""

    url: str
    realm: str
    clientId: str


class UserRead(BaseModel):
    """Пайдаланушы мәліметтерін оқу схемасы."""

    id: UUID
    keycloak_id: str
    email: str
    full_name: str
    role: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
