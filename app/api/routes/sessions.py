"""Endpoints de ciclo de vida das sessoes de campanha."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth_engine.auth_dependencies import require_csrf
from app.core.authorization_engine.authorization_dependencies import (
    require_campaign_roles,
)
from app.core.authorization_engine.authorization_types import (
    AuthorizationContext,
    AuthorizationRole,
)
from app.core.session_engine.session_schemas import (
    CampaignSessionGMOutput,
    CampaignSessionGMSet,
    CampaignSessionOutput,
    CampaignSessionTransition,
)
from app.core.session_engine.session_service import (
    CampaignSessionError,
    CampaignSessionGMNotEligibleError,
    CampaignSessionNotFoundError,
    CampaignSessionService,
    CampaignSessionTransitionError,
)


router = APIRouter(
    prefix="/api/campaigns/{campaign_id}/sessions",
    tags=["campaign-sessions"],
)
_require_owner = require_campaign_roles(AuthorizationRole.OWNER)
_require_campaign_member = require_campaign_roles(
    AuthorizationRole.OWNER,
    AuthorizationRole.PLAYER,
)


def get_campaign_session_service(request: Request) -> CampaignSessionService:
    return CampaignSessionService(request.app.state.database)


def session_error_response(exc: CampaignSessionError) -> HTTPException:
    if isinstance(exc, CampaignSessionNotFoundError):
        return HTTPException(status_code=404, detail="Sessao nao encontrada")
    if isinstance(exc, CampaignSessionTransitionError):
        return HTTPException(
            status_code=409,
            detail="Transicao de estado da sessao invalida",
        )
    if isinstance(exc, CampaignSessionGMNotEligibleError):
        return HTTPException(
            status_code=422,
            detail="GM deve ser Owner ativo ou Player ativo da campanha",
        )
    return HTTPException(status_code=500, detail="Erro interno do servidor")


@router.post(
    "",
    response_model=CampaignSessionOutput,
    status_code=status.HTTP_201_CREATED,
)
def create_campaign_session(
    campaign_id: UUID,
    service: CampaignSessionService = Depends(get_campaign_session_service),
    _: AuthorizationContext = Depends(_require_owner),
    __: None = Depends(require_csrf),
) -> CampaignSessionOutput:
    try:
        return service.create(campaign_id)
    except CampaignSessionError as exc:
        raise session_error_response(exc) from exc


@router.get("", response_model=list[CampaignSessionOutput])
def list_campaign_sessions(
    campaign_id: UUID,
    service: CampaignSessionService = Depends(get_campaign_session_service),
    _: AuthorizationContext = Depends(_require_campaign_member),
) -> list[CampaignSessionOutput]:
    try:
        return service.list_by_campaign(campaign_id)
    except CampaignSessionError as exc:
        raise session_error_response(exc) from exc


@router.get("/{session_id}", response_model=CampaignSessionOutput)
def get_campaign_session(
    campaign_id: UUID,
    session_id: UUID,
    service: CampaignSessionService = Depends(get_campaign_session_service),
    _: AuthorizationContext = Depends(_require_campaign_member),
) -> CampaignSessionOutput:
    try:
        return service.get(campaign_id, session_id)
    except CampaignSessionError as exc:
        raise session_error_response(exc) from exc


@router.patch(
    "/{session_id}/status",
    response_model=CampaignSessionOutput,
)
def transition_campaign_session(
    campaign_id: UUID,
    session_id: UUID,
    data: CampaignSessionTransition,
    service: CampaignSessionService = Depends(get_campaign_session_service),
    _: AuthorizationContext = Depends(_require_owner),
    __: None = Depends(require_csrf),
) -> CampaignSessionOutput:
    try:
        return service.transition(campaign_id, session_id, data.status)
    except CampaignSessionError as exc:
        raise session_error_response(exc) from exc


@router.get(
    "/{session_id}/gm",
    response_model=CampaignSessionGMOutput | None,
)
def get_campaign_session_gm(
    campaign_id: UUID,
    session_id: UUID,
    service: CampaignSessionService = Depends(get_campaign_session_service),
    _: AuthorizationContext = Depends(_require_campaign_member),
) -> CampaignSessionGMOutput | None:
    try:
        return service.get_gm(campaign_id, session_id)
    except CampaignSessionError as exc:
        raise session_error_response(exc) from exc


@router.put(
    "/{session_id}/gm",
    response_model=CampaignSessionGMOutput,
)
def assign_campaign_session_gm(
    campaign_id: UUID,
    session_id: UUID,
    data: CampaignSessionGMSet,
    service: CampaignSessionService = Depends(get_campaign_session_service),
    _: AuthorizationContext = Depends(_require_owner),
    __: None = Depends(require_csrf),
) -> CampaignSessionGMOutput:
    try:
        return service.assign_gm(campaign_id, session_id, data.user_id)
    except CampaignSessionError as exc:
        raise session_error_response(exc) from exc


@router.delete(
    "/{session_id}/gm",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_campaign_session_gm(
    campaign_id: UUID,
    session_id: UUID,
    service: CampaignSessionService = Depends(get_campaign_session_service),
    _: AuthorizationContext = Depends(_require_owner),
    __: None = Depends(require_csrf),
) -> None:
    try:
        service.remove_gm(campaign_id, session_id)
    except CampaignSessionError as exc:
        raise session_error_response(exc) from exc
