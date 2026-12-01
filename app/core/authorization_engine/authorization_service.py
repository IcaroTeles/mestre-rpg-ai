"""Resolve papeis de autorizacao exclusivamente a partir do banco."""

from uuid import UUID

from app.core.auth_engine.auth_repository import AuthRepository
from app.core.authorization_engine.authorization_types import (
    AuthorizationContext,
    AuthorizationIdentityError,
    AuthorizationResourceNotFoundError,
    AuthorizationRole,
)
from app.core.campaign_engine.campaign_repository import CampaignRepository
from app.core.database import DatabaseManager


class AuthorizationService:
    def __init__(self, database: DatabaseManager) -> None:
        self.database = database

    def resolve(
        self,
        authenticated_user_id: UUID,
        campaign_id: UUID | None = None,
    ) -> AuthorizationContext:
        with self.database.session_scope() as session:
            user = AuthRepository(session).get_user_by_id(authenticated_user_id)
            if user is None or not user.is_active:
                raise AuthorizationIdentityError("Identidade nao autorizada")

            roles: set[AuthorizationRole] = set()
            if user.is_admin:
                roles.add(AuthorizationRole.ADM)

            if campaign_id is not None:
                campaign_repository = CampaignRepository(session)
                campaign = campaign_repository.get_by_id(campaign_id)
                if campaign is None:
                    raise AuthorizationResourceNotFoundError(
                        "Campanha inexistente"
                    )
                if campaign.owner_user_id == user.id:
                    roles.add(AuthorizationRole.OWNER)
                if campaign_repository.is_active_participant(campaign.id, user.id):
                    roles.add(AuthorizationRole.PLAYER)
                if campaign_repository.is_active_spectator(campaign.id, user.id):
                    roles.add(AuthorizationRole.SPECTATOR)

            return AuthorizationContext(
                user_id=user.id,
                campaign_id=campaign_id,
                roles=frozenset(roles),
            )
