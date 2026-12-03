"""Endpoints autenticados para personagens mecanicos de campanha."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth_engine.auth_dependencies import require_csrf
from app.core.authorization_engine.authorization_dependencies import (
    require_campaign_read_access,
    require_campaign_roles,
)
from app.core.authorization_engine.authorization_types import (
    AuthorizationContext,
    AuthorizationRole,
)
from app.core.character_engine.character_schemas import (
    CharacterCreate,
    CharacterOutput,
    CharacterUpdate,
)
from app.core.character_engine.character_service import (
    CharacterConflictError,
    CharacterError,
    CharacterForbiddenError,
    CharacterLimitReachedError,
    CharacterNotFoundError,
    CharacterService,
    CharacterValidationError,
)


router = APIRouter(
    prefix="/api/campaigns/{campaign_id}/characters",
    tags=["characters"],
)
_require_player = require_campaign_roles(AuthorizationRole.PLAYER)
_require_campaign_reader = require_campaign_read_access()


def get_character_service(request: Request) -> CharacterService:
    return CharacterService(request.app.state.database)


def character_error_response(exc: CharacterError) -> HTTPException:
    if isinstance(exc, CharacterNotFoundError):
        return HTTPException(status_code=404, detail="Personagem nao encontrado")
    if isinstance(exc, CharacterForbiddenError):
        return HTTPException(status_code=403, detail="Operacao nao autorizada")
    if isinstance(exc, (CharacterConflictError, CharacterLimitReachedError)):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, CharacterValidationError):
        return HTTPException(status_code=422, detail="Dados do personagem invalidos")
    return HTTPException(status_code=500, detail="Erro interno do servidor")


@router.post(
    "",
    response_model=CharacterOutput,
    status_code=status.HTTP_201_CREATED,
)
def create_character(
    campaign_id: UUID,
    data: CharacterCreate,
    service: CharacterService = Depends(get_character_service),
    authorization: AuthorizationContext = Depends(_require_player),
    _: None = Depends(require_csrf),
) -> CharacterOutput:
    try:
        return service.create(authorization.user_id, campaign_id, data)
    except CharacterError as exc:
        raise character_error_response(exc) from exc


@router.get("", response_model=list[CharacterOutput])
def list_characters(
    campaign_id: UUID,
    service: CharacterService = Depends(get_character_service),
    authorization: AuthorizationContext = Depends(_require_campaign_reader),
) -> list[CharacterOutput]:
    try:
        return service.list_for_campaign(authorization.user_id, campaign_id)
    except CharacterError as exc:
        raise character_error_response(exc) from exc


@router.get("/{character_id}", response_model=CharacterOutput)
def get_character(
    campaign_id: UUID,
    character_id: UUID,
    service: CharacterService = Depends(get_character_service),
    authorization: AuthorizationContext = Depends(_require_campaign_reader),
) -> CharacterOutput:
    try:
        return service.get(
            authorization.user_id,
            campaign_id,
            character_id,
        )
    except CharacterError as exc:
        raise character_error_response(exc) from exc


@router.patch("/{character_id}", response_model=CharacterOutput)
def update_character(
    campaign_id: UUID,
    character_id: UUID,
    data: CharacterUpdate,
    service: CharacterService = Depends(get_character_service),
    authorization: AuthorizationContext = Depends(_require_player),
    _: None = Depends(require_csrf),
) -> CharacterOutput:
    try:
        return service.update(
            authorization.user_id,
            campaign_id,
            character_id,
            data,
        )
    except CharacterError as exc:
        raise character_error_response(exc) from exc
