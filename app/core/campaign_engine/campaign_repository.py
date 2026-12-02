"""Consultas e persistencia SQLAlchemy para campanhas."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database_models import (
    Campaign,
    CampaignAuditEvent,
    CampaignParticipant,
    CampaignSpectator,
)


class CampaignRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, campaign: Campaign) -> Campaign:
        self.session.add(campaign)
        return campaign

    def get_by_id(self, campaign_id: UUID) -> Campaign | None:
        return self.session.scalar(
            select(Campaign).where(Campaign.id == campaign_id)
        )

    def list_by_owner(self, owner_user_id: UUID) -> list[Campaign]:
        statement = (
            select(Campaign)
            .where(Campaign.owner_user_id == owner_user_id)
            .order_by(Campaign.created_at.desc(), Campaign.id)
        )
        return list(self.session.scalars(statement))

    def list_accessible(self, user_id: UUID) -> list[Campaign]:
        participant_campaigns = select(CampaignParticipant.campaign_id).where(
            CampaignParticipant.user_id == user_id,
            CampaignParticipant.is_active.is_(True),
        )
        spectator_campaigns = select(CampaignSpectator.campaign_id).where(
            CampaignSpectator.user_id == user_id,
            CampaignSpectator.is_active.is_(True),
        )
        statement = (
            select(Campaign)
            .where(
                or_(
                    Campaign.owner_user_id == user_id,
                    Campaign.id.in_(participant_campaigns),
                    Campaign.id.in_(spectator_campaigns),
                )
            )
            .order_by(Campaign.created_at.desc(), Campaign.id)
        )
        return list(self.session.scalars(statement))

    def is_active_participant(self, campaign_id: UUID, user_id: UUID) -> bool:
        participant_id = self.session.scalar(
            select(CampaignParticipant.id).where(
                CampaignParticipant.campaign_id == campaign_id,
                CampaignParticipant.user_id == user_id,
                CampaignParticipant.is_active.is_(True),
            )
        )
        return participant_id is not None

    def is_active_spectator(self, campaign_id: UUID, user_id: UUID) -> bool:
        spectator_id = self.session.scalar(
            select(CampaignSpectator.id).where(
                CampaignSpectator.campaign_id == campaign_id,
                CampaignSpectator.user_id == user_id,
                CampaignSpectator.is_active.is_(True),
            )
        )
        return spectator_id is not None

    def list_active_spectators(self, campaign_id: UUID) -> list[CampaignSpectator]:
        statement = (
            select(CampaignSpectator)
            .where(
                CampaignSpectator.campaign_id == campaign_id,
                CampaignSpectator.is_active.is_(True),
            )
            .order_by(CampaignSpectator.joined_at, CampaignSpectator.id)
        )
        return list(self.session.scalars(statement))

    def count_all(self) -> int:
        return int(self.session.scalar(select(func.count()).select_from(Campaign)) or 0)

    def add_audit_event(self, event: CampaignAuditEvent) -> CampaignAuditEvent:
        self.session.add(event)
        return event

    def list_audit_events(self, campaign_id: UUID) -> list[CampaignAuditEvent]:
        statement = (
            select(CampaignAuditEvent)
            .where(CampaignAuditEvent.campaign_id == campaign_id)
            .order_by(CampaignAuditEvent.created_at, CampaignAuditEvent.id)
        )
        return list(self.session.scalars(statement))
