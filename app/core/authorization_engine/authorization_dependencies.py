"""Dependencias FastAPI para exigir papeis persistidos."""

from collections.abc import Callable
from uuid import UUID

from fastapi import Depends, HTTPException, Request

from app.core.auth_engine.auth_dependencies import (
    get_authenticated_user,
)
from app.core.auth_engine.auth_schemas import AuthUser
from app.core.authorization_engine.authorization_service import AuthorizationService
from app.core.authorization_engine.authorization_types import (
    AuthorizationContext,
    AuthorizationDeniedError,
    AuthorizationIdentityError,
    AuthorizationResourceNotFoundError,
    AuthorizationRole,
)


def get_authorization_service(request: Request) -> AuthorizationService:
    return AuthorizationService(request.app.state.database)


def _identity_error_response() -> HTTPException:
    return HTTPException(status_code=401, detail="Autenticacao necessaria")


def require_campaign_roles(
    *allowed_roles: AuthorizationRole,
) -> Callable[..., AuthorizationContext]:
    campaign_roles = {
        AuthorizationRole.OWNER,
        AuthorizationRole.PLAYER,
    }
    if not allowed_roles or not set(allowed_roles).issubset(campaign_roles):
        raise ValueError(
            "Exija Owner/Player nesta dependencia; ADM usa require_adm"
        )

    def dependency(
        campaign_id: UUID,
        user: AuthUser = Depends(get_authenticated_user),
        service: AuthorizationService = Depends(get_authorization_service),
    ) -> AuthorizationContext:
        try:
            context = service.resolve(user.id, campaign_id)
        except AuthorizationIdentityError as exc:
            raise _identity_error_response() from exc
        except AuthorizationResourceNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail="Campanha nao encontrada",
            ) from exc

        try:
            context.require_any(*allowed_roles)
        except AuthorizationDeniedError as exc:
            raise HTTPException(
                status_code=403,
                detail="Operacao nao autorizada",
            ) from exc
        return context

    return dependency


def require_campaign_read_access() -> Callable[..., AuthorizationContext]:
    allowed_roles = (
        AuthorizationRole.OWNER,
        AuthorizationRole.PLAYER,
        AuthorizationRole.SPECTATOR,
    )

    def dependency(
        campaign_id: UUID,
        user: AuthUser = Depends(get_authenticated_user),
        service: AuthorizationService = Depends(get_authorization_service),
    ) -> AuthorizationContext:
        try:
            context = service.resolve(user.id, campaign_id)
        except AuthorizationIdentityError as exc:
            raise _identity_error_response() from exc
        except AuthorizationResourceNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail="Campanha nao encontrada",
            ) from exc

        try:
            context.require_any(*allowed_roles)
        except AuthorizationDeniedError as exc:
            raise HTTPException(
                status_code=403,
                detail="Operacao nao autorizada",
            ) from exc
        return context

    return dependency


def require_adm(
    user: AuthUser = Depends(get_authenticated_user),
    service: AuthorizationService = Depends(get_authorization_service),
) -> AuthorizationContext:
    try:
        context = service.resolve(user.id)
    except AuthorizationIdentityError as exc:
        raise _identity_error_response() from exc

    try:
        context.require_any(AuthorizationRole.ADM)
    except AuthorizationDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail="Operacao nao autorizada",
        ) from exc
    return context
