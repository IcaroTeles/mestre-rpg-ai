"""Regras de negocio para criacao e ciclo de vida das sessoes."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import select

from app.core.database import DatabaseManager
from app.core.database_models import Campaign, CampaignParticipant, CampaignSession, User
from app.core.session_engine.session_repository import CampaignSessionRepository
from app.core.session_engine.session_schemas import (
    CampaignSessionGMOutput,
    CampaignSessionOutput,
)
from app.core.session_engine.session_types import (
    ALLOWED_SESSION_TRANSITIONS,
    CampaignSessionStatus,
)


class CampaignSessionError(Exception):
    """Erro base das regras de sessoes."""


class CampaignSessionNotFoundError(CampaignSessionError):
    """Campanha ou sessao inexistente."""


class CampaignSessionTransitionError(CampaignSessionError):
    """Transicao de estado da sessao invalida."""


class CampaignSessionGMNotEligibleError(CampaignSessionError):
    """O usuario nao e Owner ou Player ativo da campanha."""


class CampaignSessionService:
    def __init__(self, database: DatabaseManager) -> None:
        self.database = database

    def create(self, campaign_id: UUID) -> CampaignSessionOutput:
        with self.database.transaction_scope() as session:
            repository = CampaignSessionRepository(session)
            if not repository.campaign_exists(campaign_id):
                raise CampaignSessionNotFoundError("Campanha inexistente")
            campaign_session = repository.add(
                CampaignSession(
                    id=uuid4(),
                    campaign_id=campaign_id,
                    status=CampaignSessionStatus.SCHEDULED,
                )
            )
            session.flush()
            return CampaignSessionOutput.model_validate(campaign_session)

    def list_by_campaign(
        self,
        campaign_id: UUID,
    ) -> list[CampaignSessionOutput]:
        with self.database.session_scope() as session:
            repository = CampaignSessionRepository(session)
            if not repository.campaign_exists(campaign_id):
                raise CampaignSessionNotFoundError("Campanha inexistente")
            return [
                CampaignSessionOutput.model_validate(campaign_session)
                for campaign_session in repository.list_by_campaign(campaign_id)
            ]

    def get(
        self,
        campaign_id: UUID,
        session_id: UUID,
    ) -> CampaignSessionOutput:
        with self.database.session_scope() as session:
            campaign_session = CampaignSessionRepository(session).get_by_campaign(
                campaign_id,
                session_id,
            )
            if campaign_session is None:
                raise CampaignSessionNotFoundError("Sessao inexistente")
            return CampaignSessionOutput.model_validate(campaign_session)

    def transition(
        self,
        campaign_id: UUID,
        session_id: UUID,
        target_status: CampaignSessionStatus,
    ) -> CampaignSessionOutput:
        immediate = self.database.engine.dialect.name == "sqlite"
        with self.database.transaction_scope(immediate=immediate) as session:
            campaign_session = CampaignSessionRepository(session).get_by_campaign(
                campaign_id,
                session_id,
                for_update=True,
            )
            if campaign_session is None:
                raise CampaignSessionNotFoundError("Sessao inexistente")

            allowed_targets = ALLOWED_SESSION_TRANSITIONS[campaign_session.status]
            if target_status not in allowed_targets:
                raise CampaignSessionTransitionError(
                    "Transicao de estado da sessao invalida"
                )

            now = datetime.now(timezone.utc)
            if (
                target_status == CampaignSessionStatus.ACTIVE
                and campaign_session.started_at is None
            ):
                campaign_session.started_at = now
            elif target_status == CampaignSessionStatus.PAUSED:
                campaign_session.paused_at = now
            elif target_status == CampaignSessionStatus.COMPLETED:
                campaign_session.completed_at = now
            elif target_status == CampaignSessionStatus.CANCELLED:
                campaign_session.cancelled_at = now

            campaign_session.status = target_status
            campaign_session.updated_at = now
            session.flush()
            return CampaignSessionOutput.model_validate(campaign_session)

    def get_gm(
        self,
        campaign_id: UUID,
        session_id: UUID,
    ) -> CampaignSessionGMOutput | None:
        with self.database.session_scope() as session:
            repository = CampaignSessionRepository(session)
            campaign_session = repository.get_by_campaign(campaign_id, session_id)
            if campaign_session is None:
                raise CampaignSessionNotFoundError("Sessao inexistente")
            if campaign_session.gm_user_id is None:
                return None
            gm = repository.get_designated_gm(campaign_session.gm_user_id)
            if gm is None:
                raise CampaignSessionNotFoundError("GM designado inexistente")
            return CampaignSessionGMOutput(
                user_id=gm.id,
                display_name=gm.display_name,
            )

    def assign_gm(
        self,
        campaign_id: UUID,
        session_id: UUID,
        gm_user_id: UUID,
    ) -> CampaignSessionGMOutput:
        immediate = self.database.engine.dialect.name == "sqlite"
        with self.database.transaction_scope(immediate=immediate) as session:
            campaign = session.scalar(
                select(Campaign)
                .where(Campaign.id == campaign_id)
                .with_for_update()
            )
            if campaign is None:
                raise CampaignSessionNotFoundError("Campanha inexistente")

            repository = CampaignSessionRepository(session)
            campaign_session = repository.get_by_campaign(
                campaign_id,
                session_id,
                for_update=True,
            )
            if campaign_session is None:
                raise CampaignSessionNotFoundError("Sessao inexistente")

            gm = session.get(User, gm_user_id)
            if gm is None or not gm.is_active:
                raise CampaignSessionGMNotEligibleError(
                    "GM deve ser Owner ativo ou Player ativo da campanha"
                )
            if gm.id != campaign.owner_user_id:
                active_participant_id = session.scalar(
                    select(CampaignParticipant.id).where(
                        CampaignParticipant.campaign_id == campaign_id,
                        CampaignParticipant.user_id == gm.id,
                        CampaignParticipant.is_active.is_(True),
                    )
                )
                if active_participant_id is None:
                    raise CampaignSessionGMNotEligibleError(
                        "GM deve ser Owner ativo ou Player ativo da campanha"
                    )

            campaign_session.gm_user_id = gm.id
            campaign_session.updated_at = datetime.now(timezone.utc)
            session.flush()
            return CampaignSessionGMOutput(
                user_id=gm.id,
                display_name=gm.display_name,
            )

    def remove_gm(self, campaign_id: UUID, session_id: UUID) -> None:
        immediate = self.database.engine.dialect.name == "sqlite"
        with self.database.transaction_scope(immediate=immediate) as session:
            campaign = session.scalar(
                select(Campaign)
                .where(Campaign.id == campaign_id)
                .with_for_update()
            )
            if campaign is None:
                raise CampaignSessionNotFoundError("Campanha inexistente")

            campaign_session = CampaignSessionRepository(session).get_by_campaign(
                campaign_id,
                session_id,
                for_update=True,
            )
            if campaign_session is None:
                raise CampaignSessionNotFoundError("Sessao inexistente")
            if campaign_session.gm_user_id is not None:
                campaign_session.gm_user_id = None
                campaign_session.updated_at = datetime.now(timezone.utc)
                session.flush()
