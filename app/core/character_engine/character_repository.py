"""Consultas e persistencia SQLAlchemy para personagens de campanha."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database_models import CampaignCharacter


class CampaignCharacterRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_for_campaign(
        self,
        campaign_id: UUID,
        character_id: UUID,
        *,
        lock: bool = False,
    ) -> CampaignCharacter | None:
        statement = select(CampaignCharacter).where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.id == character_id,
        )
        if lock:
            statement = statement.with_for_update()
        return self.session.scalar(statement)

    def get_for_player(
        self,
        campaign_id: UUID,
        player_user_id: UUID,
    ) -> CampaignCharacter | None:
        return self.session.scalar(
            select(CampaignCharacter).where(
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.player_user_id == player_user_id,
            )
        )

    def list_for_campaign(self, campaign_id: UUID) -> list[CampaignCharacter]:
        statement = (
            select(CampaignCharacter)
            .where(CampaignCharacter.campaign_id == campaign_id)
            .order_by(CampaignCharacter.created_at, CampaignCharacter.id)
        )
        return list(self.session.scalars(statement))

    def count_for_campaign(self, campaign_id: UUID) -> int:
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(CampaignCharacter)
                .where(CampaignCharacter.campaign_id == campaign_id)
            )
            or 0
        )

    def add(self, character: CampaignCharacter) -> CampaignCharacter:
        self.session.add(character)
        return character
