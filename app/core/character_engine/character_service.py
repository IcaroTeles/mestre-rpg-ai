"""Regras de negocio e autorizacao para personagens de campanha."""

import logging
from typing import NoReturn
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.character_engine.character_repository import (
    CampaignCharacterRepository,
)
from app.core.character_engine.character_schemas import (
    CharacterCreate,
    CharacterOutput,
    CharacterUpdate,
)
from app.core.database import DatabaseManager
from app.core.database_models import (
    Campaign,
    CampaignCharacter,
    CampaignParticipant,
    CampaignSpectator,
    User,
)


logger = logging.getLogger("mestre_rpg")
MAX_CHARACTERS_PER_CAMPAIGN = 4


class CharacterError(Exception):
    """Erro base das regras de personagens."""


class CharacterNotFoundError(CharacterError):
    """Campanha ou personagem inexistente."""


class CharacterForbiddenError(CharacterError):
    """Identidade sem permissao para a operacao."""


class CharacterConflictError(CharacterError):
    """O Player ja possui personagem nesta campanha."""


class CharacterLimitReachedError(CharacterError):
    """Limite de personagens da campanha alcancado."""


class CharacterValidationError(CharacterError):
    """Dados de personagem invalidos."""


class CharacterService:
    def __init__(self, database: DatabaseManager) -> None:
        self.database = database

    def create(
        self,
        actor_user_id: UUID,
        campaign_id: UUID,
        data: CharacterCreate | dict,
    ) -> CharacterOutput:
        try:
            character_data = CharacterCreate.model_validate(data)
        except ValidationError as exc:
            raise CharacterValidationError(
                "Dados do personagem invalidos"
            ) from exc

        try:
            with self.database.transaction_scope(
                immediate=self.database.engine.dialect.name == "sqlite"
            ) as session:
                campaign = self._get_campaign_for_write(session, campaign_id)
                self._require_active_player(session, campaign, actor_user_id)
                repository = CampaignCharacterRepository(session)

                if repository.get_for_player(campaign_id, actor_user_id) is not None:
                    raise CharacterConflictError(
                        "O Player ja possui personagem nesta campanha"
                    )
                if (
                    repository.count_for_campaign(campaign_id)
                    >= MAX_CHARACTERS_PER_CAMPAIGN
                ):
                    raise CharacterLimitReachedError(
                        "Limite de personagens da campanha alcancado"
                    )

                character = CampaignCharacter(
                    id=uuid4(),
                    campaign_id=campaign_id,
                    player_user_id=actor_user_id,
                    **character_data.model_dump(),
                )
                repository.add(character)
                session.flush()
                return CharacterOutput.model_validate(character)
        except IntegrityError as exc:
            with self.database.session_scope() as session:
                duplicate = CampaignCharacterRepository(session).get_for_player(
                    campaign_id,
                    actor_user_id,
                )
            if duplicate is not None:
                raise CharacterConflictError(
                    "O Player ja possui personagem nesta campanha"
                ) from exc
            raise

    def list_for_campaign(
        self,
        actor_user_id: UUID,
        campaign_id: UUID,
    ) -> list[CharacterOutput]:
        with self.database.session_scope() as session:
            self._require_campaign_reader(session, campaign_id, actor_user_id)
            characters = CampaignCharacterRepository(session).list_for_campaign(
                campaign_id
            )
            return [
                CharacterOutput.model_validate(character)
                for character in characters
            ]

    def get(
        self,
        actor_user_id: UUID,
        campaign_id: UUID,
        character_id: UUID,
    ) -> CharacterOutput:
        with self.database.session_scope() as session:
            self._require_campaign_reader(session, campaign_id, actor_user_id)
            character = CampaignCharacterRepository(session).get_for_campaign(
                campaign_id,
                character_id,
            )
            if character is None:
                raise CharacterNotFoundError("Personagem nao encontrado")
            return CharacterOutput.model_validate(character)

    def update(
        self,
        actor_user_id: UUID,
        campaign_id: UUID,
        character_id: UUID,
        data: CharacterUpdate | dict,
    ) -> CharacterOutput:
        try:
            update_data = CharacterUpdate.model_validate(data)
        except ValidationError as exc:
            raise CharacterValidationError(
                "Dados do personagem invalidos"
            ) from exc

        with self.database.transaction_scope(
            immediate=self.database.engine.dialect.name == "sqlite"
        ) as session:
            campaign = self._get_campaign_for_write(session, campaign_id)
            self._require_active_player(session, campaign, actor_user_id)
            repository = CampaignCharacterRepository(session)
            character = repository.get_for_campaign(
                campaign_id,
                character_id,
                lock=True,
            )
            if character is None:
                raise CharacterNotFoundError("Personagem nao encontrado")
            if character.player_user_id != actor_user_id:
                self._deny(
                    campaign_id,
                    actor_user_id,
                    "update another player's character",
                )

            for field_name, new_value in update_data.model_dump(
                exclude_unset=True
            ).items():
                setattr(character, field_name, new_value)

            session.flush()
            return CharacterOutput.model_validate(character)

    @staticmethod
    def _get_campaign_for_write(
        session: Session,
        campaign_id: UUID,
    ) -> Campaign:
        campaign = session.scalar(
            select(Campaign)
            .where(Campaign.id == campaign_id)
            .with_for_update()
        )
        if campaign is None:
            raise CharacterNotFoundError("Campanha nao encontrada")
        return campaign

    @classmethod
    def _require_active_player(
        cls,
        session: Session,
        campaign: Campaign,
        actor_user_id: UUID,
    ) -> None:
        user = session.get(User, actor_user_id)
        if user is None or not user.is_active:
            cls._deny(campaign.id, actor_user_id, "write as inactive user")
        if campaign.owner_user_id == actor_user_id:
            cls._deny(campaign.id, actor_user_id, "write as campaign owner")

        participant_id = session.scalar(
            select(CampaignParticipant.id).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == actor_user_id,
                CampaignParticipant.is_active.is_(True),
            )
        )
        if participant_id is None:
            cls._deny(campaign.id, actor_user_id, "write without active player link")

    @classmethod
    def _require_campaign_reader(
        cls,
        session: Session,
        campaign_id: UUID,
        actor_user_id: UUID,
    ) -> None:
        campaign = session.get(Campaign, campaign_id)
        if campaign is None:
            raise CharacterNotFoundError("Campanha nao encontrada")

        user = session.get(User, actor_user_id)
        if user is None or not user.is_active:
            cls._deny(campaign_id, actor_user_id, "read as inactive user")
        if campaign.owner_user_id == actor_user_id:
            return

        participant_id = session.scalar(
            select(CampaignParticipant.id).where(
                CampaignParticipant.campaign_id == campaign_id,
                CampaignParticipant.user_id == actor_user_id,
                CampaignParticipant.is_active.is_(True),
            )
        )
        spectator_id = session.scalar(
            select(CampaignSpectator.id).where(
                CampaignSpectator.campaign_id == campaign_id,
                CampaignSpectator.user_id == actor_user_id,
                CampaignSpectator.is_active.is_(True),
            )
        )
        if participant_id is None and spectator_id is None:
            cls._deny(campaign_id, actor_user_id, "read without campaign link")

    @staticmethod
    def _deny(
        campaign_id: UUID,
        actor_user_id: UUID,
        operation: str,
    ) -> NoReturn:
        logger.warning(
            "Operacao de personagem nao autorizada: "
            "campaign_id=%s actor_user_id=%s operation=%s",
            campaign_id,
            actor_user_id,
            operation,
        )
        raise CharacterForbiddenError("Operacao nao autorizada")
