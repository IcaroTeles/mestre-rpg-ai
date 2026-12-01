"""Tipos e erros compartilhados pela camada de autorizacao."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class AuthorizationRole(StrEnum):
    ADM = "adm"
    OWNER = "owner"
    PLAYER = "player"
    SPECTATOR = "spectator"


class AuthorizationError(Exception):
    """Erro base de identidade e autorizacao."""


class AuthorizationIdentityError(AuthorizationError):
    """A identidade nao corresponde a uma conta ativa persistida."""


class AuthorizationResourceNotFoundError(AuthorizationError):
    """O recurso de autorizacao solicitado nao existe."""


class AuthorizationDeniedError(AuthorizationError):
    """O usuario autenticado nao possui um papel exigido."""


@dataclass(frozen=True)
class AuthorizationContext:
    user_id: UUID
    campaign_id: UUID | None
    roles: frozenset[AuthorizationRole]

    def has_role(self, role: AuthorizationRole) -> bool:
        return role in self.roles

    def require_any(self, *roles: AuthorizationRole) -> None:
        if not roles or not self.roles.intersection(roles):
            raise AuthorizationDeniedError("Operacao nao autorizada")
