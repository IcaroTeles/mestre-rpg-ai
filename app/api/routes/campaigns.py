"""Endpoints autenticados para criacao e gerenciamento de campanhas."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth_engine.auth_dependencies import get_authenticated_user, require_csrf
from app.core.auth_engine.auth_schemas import AuthUser
from app.core.authorization_engine.authorization_dependencies import (
    require_campaign_read_access,
    require_campaign_roles,
)
from app.core.authorization_engine.authorization_types import (
    AuthorizationContext,
    AuthorizationRole,
)
from app.core.campaign_engine.campaign_schemas import (
    CampaignAuditOutput,
    CampaignCreate,
    CampaignOutput,
    CampaignParticipantOutput,
    CampaignSpectatorOutput,
    CampaignUpdate,
)
from app.core.campaign_engine.campaign_service import (
    CampaignError,
    CampaignForbiddenError,
    CampaignLimitReachedError,
    CampaignNotFoundError,
    CampaignOwnerError,
    CampaignParticipantNotFoundError,
    CampaignService,
    CampaignStateError,
    CampaignValidationError,
)
from app.core.invite_engine.invite_schemas import (
    AcceptCampaignInviteToken,
    CampaignInviteOutput,
    CreateCampaignSpectatorInvite,
    CreatedCampaignInviteOutput,
)
from app.core.invite_engine.invite_service import (
    InviteAlreadyMemberError,
    InviteCampaignFullError,
    InviteCampaignUnavailableError,
    InviteError,
    InviteExpiredError,
    InviteInvalidError,
    InviteRevokedError,
    InviteService,
    InviteUnauthorizedError,
    InviteUsedError,
    InviteValidationError,
)


router = APIRouter(prefix="/api/campaigns", tags=["campaigns"])
_require_owner = require_campaign_roles(AuthorizationRole.OWNER)
_require_campaign_reader = require_campaign_read_access()
_require_player = require_campaign_roles(AuthorizationRole.PLAYER)


def get_campaign_service(request: Request) -> CampaignService:
    settings = request.app.state.settings
    return CampaignService(
        request.app.state.database,
        max_campaigns_total=getattr(settings, "campaign_max_total", None),
    )


def get_invite_service(request: Request) -> InviteService:
    settings = request.app.state.settings
    return InviteService(
        request.app.state.database,
        validity_hours=getattr(settings, "invite_validity_hours", 48),
    )


def campaign_error_response(exc: CampaignError) -> HTTPException:
    if isinstance(exc, CampaignNotFoundError):
        return HTTPException(status_code=404, detail="Campanha nao encontrada")
    if isinstance(exc, CampaignForbiddenError):
        return HTTPException(status_code=403, detail="Operacao nao autorizada")
    if isinstance(exc, CampaignOwnerError):
        return HTTPException(status_code=403, detail="Owner inexistente ou inativo")
    if isinstance(exc, CampaignParticipantNotFoundError):
        return HTTPException(status_code=404, detail="Participante nao encontrado")
    if isinstance(exc, CampaignStateError):
        return HTTPException(status_code=409, detail="Transicao de campanha invalida")
    if isinstance(exc, CampaignValidationError):
        return HTTPException(status_code=422, detail="Dados da campanha invalidos")
    if isinstance(exc, CampaignLimitReachedError):
        return HTTPException(status_code=503, detail="Limite tecnico de campanhas atingido")
    return HTTPException(status_code=500, detail="Erro interno do servidor")


def invite_error_response(exc: InviteError) -> HTTPException:
    if isinstance(exc, InviteUnauthorizedError):
        return HTTPException(status_code=403, detail="Operacao nao autorizada")
    if isinstance(exc, InviteInvalidError):
        return HTTPException(status_code=404, detail="Convite ou campanha nao encontrado")
    if isinstance(
        exc,
        (
            InviteUsedError,
            InviteAlreadyMemberError,
            InviteCampaignFullError,
            InviteCampaignUnavailableError,
        ),
    ):
        return HTTPException(status_code=409, detail="Convite indisponivel")
    if isinstance(exc, (InviteExpiredError, InviteRevokedError, InviteValidationError)):
        return HTTPException(status_code=400, detail="Convite invalido ou indisponivel")
    return HTTPException(status_code=500, detail="Erro interno do servidor")


@router.post(
    "",
    response_model=CampaignOutput,
    status_code=status.HTTP_201_CREATED,
)
def create_campaign(
    data: CampaignCreate,
    service: CampaignService = Depends(get_campaign_service),
    user: AuthUser = Depends(get_authenticated_user),
    _: None = Depends(require_csrf),
) -> CampaignOutput:
    try:
        return CampaignOutput.model_validate(service.create(user.id, data))
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


@router.get("", response_model=list[CampaignOutput])
def list_campaigns(
    service: CampaignService = Depends(get_campaign_service),
    user: AuthUser = Depends(get_authenticated_user),
) -> list[CampaignOutput]:
    return service.list_accessible(user.id)


@router.get("/{campaign_id}", response_model=CampaignOutput)
def get_campaign(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(
        _require_campaign_reader
    ),
) -> CampaignOutput:
    try:
        return service.get(authorization.user_id, campaign_id)
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


@router.patch("/{campaign_id}", response_model=CampaignOutput)
def update_campaign(
    campaign_id: UUID,
    data: CampaignUpdate,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CampaignOutput:
    try:
        return service.update(authorization.user_id, campaign_id, data)
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


def _transition(
    action: str,
    campaign_id: UUID,
    service: CampaignService,
    actor_user_id: UUID,
) -> CampaignOutput:
    try:
        return service.transition(actor_user_id, campaign_id, action)
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


@router.post("/{campaign_id}/start", response_model=CampaignOutput)
def start_campaign(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CampaignOutput:
    return _transition("start", campaign_id, service, authorization.user_id)


@router.post("/{campaign_id}/pause", response_model=CampaignOutput)
def pause_campaign(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CampaignOutput:
    return _transition("pause", campaign_id, service, authorization.user_id)


@router.post("/{campaign_id}/resume", response_model=CampaignOutput)
def resume_campaign(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CampaignOutput:
    return _transition("resume", campaign_id, service, authorization.user_id)


@router.post("/{campaign_id}/end", response_model=CampaignOutput)
def end_campaign(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CampaignOutput:
    return _transition("end", campaign_id, service, authorization.user_id)


@router.post("/{campaign_id}/reopen", response_model=CampaignOutput)
def reopen_campaign(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CampaignOutput:
    return _transition("reopen", campaign_id, service, authorization.user_id)


@router.get(
    "/{campaign_id}/audit",
    response_model=list[CampaignAuditOutput],
)
def list_campaign_audit(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(
        require_campaign_roles(AuthorizationRole.OWNER)
    ),
) -> list[CampaignAuditOutput]:
    try:
        return service.list_audit_events(authorization.user_id, campaign_id)
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


@router.get(
    "/{campaign_id}/participants",
    response_model=list[CampaignParticipantOutput],
)
def list_campaign_participants(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(
        _require_campaign_reader
    ),
) -> list[CampaignParticipantOutput]:
    try:
        return service.list_participants(authorization.user_id, campaign_id)
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


@router.get(
    "/{campaign_id}/spectators",
    response_model=list[CampaignSpectatorOutput],
)
def list_campaign_spectators(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_campaign_reader),
) -> list[CampaignSpectatorOutput]:
    try:
        return service.list_spectators(authorization.user_id, campaign_id)
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


@router.delete(
    "/{campaign_id}/participants/me",
    status_code=status.HTTP_204_NO_CONTENT,
)
def leave_campaign(
    campaign_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_player),
    _: None = Depends(require_csrf),
) -> None:
    try:
        service.leave_campaign(authorization.user_id, campaign_id)
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


@router.delete(
    "/{campaign_id}/participants/{participant_user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_campaign_participant(
    campaign_id: UUID,
    participant_user_id: UUID,
    service: CampaignService = Depends(get_campaign_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> None:
    try:
        service.remove_participant(
            authorization.user_id,
            campaign_id,
            participant_user_id,
        )
    except CampaignError as exc:
        raise campaign_error_response(exc) from exc


@router.post(
    "/{campaign_id}/invites/accept",
    response_model=CampaignParticipantOutput,
)
def accept_campaign_invite(
    campaign_id: UUID,
    data: AcceptCampaignInviteToken,
    service: InviteService = Depends(get_invite_service),
    user: AuthUser = Depends(get_authenticated_user),
    _: None = Depends(require_csrf),
) -> CampaignParticipantOutput:
    try:
        return service.accept_campaign_invite_for_user(
            campaign_id,
            user.id,
            data,
        )
    except InviteError as exc:
        raise invite_error_response(exc) from exc


@router.post(
    "/{campaign_id}/invites",
    response_model=CreatedCampaignInviteOutput,
    status_code=status.HTTP_201_CREATED,
)
def create_campaign_invite(
    campaign_id: UUID,
    service: InviteService = Depends(get_invite_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CreatedCampaignInviteOutput:
    try:
        return service.create_campaign_invite(
            campaign_id,
            authorization.user_id,
        )
    except InviteError as exc:
        raise invite_error_response(exc) from exc


@router.post(
    "/{campaign_id}/spectator-invites",
    response_model=CreatedCampaignInviteOutput,
    status_code=status.HTTP_201_CREATED,
)
def create_campaign_spectator_invite(
    campaign_id: UUID,
    data: CreateCampaignSpectatorInvite,
    service: InviteService = Depends(get_invite_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CreatedCampaignInviteOutput:
    try:
        return service.create_spectator_invite(
            campaign_id,
            authorization.user_id,
            data.email,
        )
    except InviteError as exc:
        raise invite_error_response(exc) from exc


@router.post(
    "/{campaign_id}/spectator-invites/accept",
    response_model=CampaignSpectatorOutput,
)
def accept_campaign_spectator_invite(
    campaign_id: UUID,
    data: AcceptCampaignInviteToken,
    service: InviteService = Depends(get_invite_service),
    user: AuthUser = Depends(get_authenticated_user),
    _: None = Depends(require_csrf),
) -> CampaignSpectatorOutput:
    try:
        return service.accept_spectator_invite_for_user(
            campaign_id,
            user.id,
            data,
        )
    except InviteError as exc:
        raise invite_error_response(exc) from exc


@router.get(
    "/{campaign_id}/invites",
    response_model=list[CampaignInviteOutput],
)
def list_campaign_invites(
    campaign_id: UUID,
    service: InviteService = Depends(get_invite_service),
    authorization: AuthorizationContext = Depends(_require_owner),
) -> list[CampaignInviteOutput]:
    try:
        return service.list_campaign_invites(
            campaign_id,
            authorization.user_id,
        )
    except InviteError as exc:
        raise invite_error_response(exc) from exc


@router.delete(
    "/{campaign_id}/invites/{invite_id}",
    response_model=CampaignInviteOutput,
)
def revoke_campaign_invite(
    campaign_id: UUID,
    invite_id: UUID,
    service: InviteService = Depends(get_invite_service),
    authorization: AuthorizationContext = Depends(_require_owner),
    _: None = Depends(require_csrf),
) -> CampaignInviteOutput:
    try:
        return service.revoke_campaign_invite(
            campaign_id,
            invite_id,
            authorization.user_id,
        )
    except InviteError as exc:
        raise invite_error_response(exc) from exc
