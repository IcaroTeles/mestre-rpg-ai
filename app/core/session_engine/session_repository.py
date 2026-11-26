"""Consultas e persistencia SQLAlchemy para sessoes de campanha."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.database_models import Campaign, CampaignSession, User


class CampaignSessionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def campaign_exists(self, campaign_id: UUID) -> bool:
        return self.session.get(Campaign, campaign_id) is not None

    def add(self, campaign_session: CampaignSession) -> CampaignSession:
        self.session.add(campaign_session)
        return campaign_session

    def list_by_campaign(self, campaign_id: UUID) -> list[CampaignSession]:
        statement = (
            select(CampaignSession)
            .where(CampaignSession.campaign_id == campaign_id)
            .order_by(CampaignSession.created_at, CampaignSession.id)
        )
        return list(self.session.scalars(statement))

    def get_by_campaign(
        self,
        campaign_id: UUID,
        session_id: UUID,
        *,
        for_update: bool = False,
    ) -> CampaignSession | None:
        statement = select(CampaignSession).where(
            CampaignSession.campaign_id == campaign_id,
            CampaignSession.id == session_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return self.session.scalar(statement)

    def get_designated_gm(self, user_id: UUID) -> User | None:
        return self.session.get(User, user_id)

    def clear_gm_assignments_for_player(
        self,
        campaign_id: UUID,
        user_id: UUID,
        updated_at: datetime,
    ) -> None:
        self._clear_gm_assignments(user_id, updated_at, campaign_id)

    def clear_gm_assignments_for_user(
        self,
        user_id: UUID,
        updated_at: datetime,
    ) -> None:
        self._clear_gm_assignments(user_id, updated_at)

    def _clear_gm_assignments(
        self,
        user_id: UUID,
        updated_at: datetime,
        campaign_id: UUID | None = None,
    ) -> None:
        statement = update(CampaignSession).where(
            CampaignSession.gm_user_id == user_id,
        )
        if campaign_id is not None:
            statement = statement.where(CampaignSession.campaign_id == campaign_id)
        self.session.execute(
            statement.values(gm_user_id=None, updated_at=updated_at)
        )
