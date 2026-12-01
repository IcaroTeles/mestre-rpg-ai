"""Regras de negocio e ciclo de vida dos convites."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.auth_engine.auth_service import AuthService, PasswordValidationError
from app.core.campaign_engine.campaign_schemas import (
    CampaignParticipantOutput,
    CampaignSpectatorOutput,
)
from app.core.campaign_engine.campaign_types import CampaignStatus
from app.core.database import DatabaseManager
from app.core.database_models import (
    Campaign,
    CampaignAuditEvent,
    CampaignParticipant,
    CampaignSpectator,
    User,
    UserInvite,
)
from app.core.invite_engine.invite_repository import InviteRepository
from app.core.invite_engine.invite_schemas import (
    AcceptCampaignInviteToken,
    AcceptInviteRequest,
    CampaignInviteOutput,
    CampaignInviteState,
    CreateCampaignSpectatorInvite,
    CreatedCampaignInviteOutput,
    CreatedInviteOutput,
    InviteOutput,
    InvitePurpose,
)
from app.core.user_engine.user_service import (
    UserConflictError,
    UserService,
    UserValidationError,
)
from app.core.user_engine.user_schemas import UserCreate, UserOutput


class InviteError(Exception):
    pass


class InviteUnauthorizedError(InviteError):
    pass


class InviteInvalidError(InviteError):
    pass


class InviteExpiredError(InviteError):
    pass


class InviteRevokedError(InviteError):
    pass


class InviteUsedError(InviteError):
    pass


class InviteValidationError(InviteError):
    pass


class InviteCampaignFullError(InviteError):
    pass


class InviteCampaignUnavailableError(InviteError):
    pass


class InviteAlreadyMemberError(InviteError):
    pass


class InvitePendingExistsError(InviteAlreadyMemberError):
    pass


class InviteSpectatorNotFoundError(InviteInvalidError):
    pass


class InviteService:
    def __init__(
        self,
        database: DatabaseManager,
        validity_hours: int = 48,
        auth_service: AuthService | None = None,
    ) -> None:
        self.database = database
        self.validity_hours = validity_hours
        self.auth_service = auth_service or AuthService(database)
        self.user_service = UserService(database)

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create_invite(
        self,
        created_by_user_id: UUID,
        authorized_as_administrator: bool = False,
        validity_hours: int | None = None,
        campaign_id: UUID | None = None,
        *,
        internal_authority_confirmation: bool = False,
    ) -> CreatedInviteOutput | CreatedCampaignInviteOutput:
        if campaign_id is None and not (
            authorized_as_administrator or internal_authority_confirmation
        ):
            raise InviteUnauthorizedError("Operacao nao autorizada")

        duration = validity_hours if validity_hours is not None else self.validity_hours
        if duration < 1 or duration > 24 * 30:
            raise InviteValidationError("Validade invalida")

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(hours=duration)
        token = secrets.token_urlsafe(32)

        with self.database.transaction_scope() as session:
            creator = session.get(User, created_by_user_id)
            if creator is None or not creator.is_active:
                raise InviteUnauthorizedError("Criador nao autorizado")
            campaign = None
            if campaign_id is not None:
                campaign = session.get(Campaign, campaign_id)
                if campaign is None:
                    raise InviteInvalidError("Campanha inexistente")
                if campaign.owner_user_id != created_by_user_id:
                    raise InviteUnauthorizedError("Operacao nao autorizada")

            invite = UserInvite(
                id=uuid4(),
                token_hash=self.hash_token(token),
                created_at=now,
                expires_at=expires_at,
                used_at=None,
                revoked_at=None,
                created_by_user_id=created_by_user_id,
                used_by_user_id=None,
                purpose="player",
                campaign_id=campaign_id,
            )
            InviteRepository(session).add(invite)
            if campaign is not None:
                session.add(
                    CampaignAuditEvent(
                        id=uuid4(),
                        campaign_id=campaign.id,
                        actor_user_id=created_by_user_id,
                        action="invite_created",
                        details={
                            "invite_id": str(invite.id),
                            "purpose": "player",
                        },
                    )
                )
            session.flush()
            if campaign is not None:
                return CreatedCampaignInviteOutput(
                    invite=self._campaign_invite_output(invite, now),
                    token=token,
                )
            return CreatedInviteOutput(
                invite=InviteOutput.model_validate(invite),
                token=token,
            )

    def list_invites(
        self,
        page: int = 1,
        page_size: int = 20,
        authorized_as_administrator: bool = False,
    ) -> list[InviteOutput]:
        if not authorized_as_administrator:
            raise InviteUnauthorizedError("Operacao nao autorizada")
        if page < 1 or page_size < 1 or page_size > 100:
            raise InviteValidationError("Parametros de paginacao invalidos")
        offset = (page - 1) * page_size
        with self.database.session_scope() as session:
            invites = InviteRepository(session).list(offset, page_size)
            return [InviteOutput.model_validate(invite) for invite in invites]

    def create_campaign_invite(
        self,
        campaign_id: UUID,
        actor_user_id: UUID,
        validity_hours: int | None = None,
    ) -> CreatedCampaignInviteOutput:
        created = self.create_invite(
            actor_user_id,
            validity_hours=validity_hours,
            campaign_id=campaign_id,
        )
        if not isinstance(created, CreatedCampaignInviteOutput):
            raise RuntimeError("Convite de campanha retornou formato invalido")
        return created

    def create_spectator_invite(
        self,
        campaign_id: UUID,
        actor_user_id: UUID,
        recipient_email: str,
        validity_hours: int | None = None,
    ) -> CreatedCampaignInviteOutput:
        try:
            request = CreateCampaignSpectatorInvite(email=recipient_email)
        except ValidationError as exc:
            raise InviteValidationError("E-mail do destinatario invalido") from exc

        duration = validity_hours if validity_hours is not None else self.validity_hours
        if duration < 1 or duration > 24 * 30:
            raise InviteValidationError("Validade invalida")

        now = datetime.now(timezone.utc)
        token = secrets.token_urlsafe(32)
        with self.database.transaction_scope(
            immediate=self.database.engine.dialect.name == "sqlite"
        ) as session:
            campaign = session.scalar(
                select(Campaign)
                .where(Campaign.id == campaign_id)
                .with_for_update()
            )
            self._require_campaign_owner(campaign, actor_user_id)
            if campaign.status == CampaignStatus.ENDED:
                raise InviteCampaignUnavailableError(
                    "Campanha encerrada nao aceita convites de espectador"
                )

            creator = session.get(User, actor_user_id)
            if creator is None or not creator.is_active:
                raise InviteUnauthorizedError("Criador nao autorizado")
            recipient = session.scalar(
                select(User)
                .where(func.lower(User.email) == request.email)
                .with_for_update()
            )
            if recipient is None or not recipient.is_active:
                raise InviteInvalidError("Destinatario indisponivel")
            if recipient.id == campaign.owner_user_id:
                raise InviteUnauthorizedError(
                    "Owner nao pode ser convidado como espectador"
                )
            active_player_id = session.scalar(
                select(CampaignParticipant.id)
                .where(
                    CampaignParticipant.campaign_id == campaign_id,
                    CampaignParticipant.user_id == recipient.id,
                    CampaignParticipant.is_active.is_(True),
                )
                .with_for_update()
            )
            if active_player_id is not None:
                raise InviteAlreadyMemberError(
                    "Player ativo nao pode ser convidado como espectador"
                )

            spectator = session.scalar(
                select(CampaignSpectator)
                .where(
                    CampaignSpectator.campaign_id == campaign_id,
                    CampaignSpectator.user_id == recipient.id,
                )
                .with_for_update()
            )
            if spectator is not None and spectator.is_active:
                raise InviteAlreadyMemberError(
                    "Usuario ja e espectador da campanha"
                )

            pending_invite = session.scalar(
                select(UserInvite)
                .where(
                    UserInvite.campaign_id == campaign_id,
                    UserInvite.recipient_user_id == recipient.id,
                    UserInvite.purpose == InvitePurpose.SPECTATOR.value,
                    UserInvite.used_at.is_(None),
                    UserInvite.revoked_at.is_(None),
                    UserInvite.expires_at > now,
                )
            )
            if pending_invite is not None:
                raise InvitePendingExistsError(
                    "Ja existe convite pendente para este espectador"
                )

            invite = UserInvite(
                id=uuid4(),
                token_hash=self.hash_token(token),
                created_at=now,
                expires_at=now + timedelta(hours=duration),
                used_at=None,
                revoked_at=None,
                created_by_user_id=actor_user_id,
                used_by_user_id=None,
                recipient_user_id=recipient.id,
                purpose=InvitePurpose.SPECTATOR.value,
                campaign_id=campaign_id,
            )
            InviteRepository(session).add(invite)
            session.add(
                CampaignAuditEvent(
                    id=uuid4(),
                    campaign_id=campaign_id,
                    actor_user_id=actor_user_id,
                    action="spectator_invite_created",
                    details={
                        "invite_id": str(invite.id),
                        "recipient_user_id": str(recipient.id),
                    },
                )
            )
            session.flush()
            return CreatedCampaignInviteOutput(
                invite=self._campaign_invite_output(invite, now),
                token=token,
            )

    def accept_spectator_invite_for_user(
        self,
        campaign_id: UUID,
        actor_user_id: UUID,
        data: AcceptCampaignInviteToken,
    ) -> CampaignSpectatorOutput:
        try:
            data = AcceptCampaignInviteToken.model_validate(data.model_dump())
        except ValidationError as exc:
            raise InviteValidationError("Token de convite invalido") from exc

        now = datetime.now(timezone.utc)
        with self.database.transaction_scope(
            immediate=self.database.engine.dialect.name == "sqlite"
        ) as session:
            user = session.get(User, actor_user_id)
            if user is None or not user.is_active:
                raise InviteUnauthorizedError("Usuario nao autorizado")

            invite = self._get_usable_invite(
                session,
                self.hash_token(data.token),
                now,
            )
            if invite.purpose != InvitePurpose.SPECTATOR.value:
                raise InviteInvalidError("Convite de espectador invalido")
            if invite.campaign_id != campaign_id:
                raise InviteInvalidError("Convite invalido")
            if invite.recipient_user_id != actor_user_id:
                raise InviteUnauthorizedError("Convite destinado a outro usuario")

            campaign = session.scalar(
                select(Campaign)
                .where(Campaign.id == campaign_id)
                .with_for_update()
            )
            if campaign is None:
                raise InviteInvalidError("Campanha inexistente")
            if campaign.status == CampaignStatus.ENDED:
                raise InviteCampaignUnavailableError(
                    "Campanha encerrada nao aceita espectadores"
                )
            if campaign.owner_user_id == actor_user_id:
                raise InviteUnauthorizedError(
                    "Owner nao pode aceitar convite de espectador"
                )
            active_player_id = session.scalar(
                select(CampaignParticipant.id)
                .where(
                    CampaignParticipant.campaign_id == campaign_id,
                    CampaignParticipant.user_id == actor_user_id,
                    CampaignParticipant.is_active.is_(True),
                )
                .with_for_update()
            )
            if active_player_id is not None:
                raise InviteAlreadyMemberError(
                    "Player ativo nao pode aceitar convite de espectador"
                )

            spectator = session.scalar(
                select(CampaignSpectator)
                .where(
                    CampaignSpectator.campaign_id == campaign_id,
                    CampaignSpectator.user_id == actor_user_id,
                )
                .with_for_update()
            )
            if spectator is not None and spectator.is_active:
                raise InviteAlreadyMemberError(
                    "Usuario ja e espectador da campanha"
                )
            if spectator is None:
                spectator = CampaignSpectator(
                    id=uuid4(),
                    campaign_id=campaign_id,
                    user_id=actor_user_id,
                    is_active=True,
                    joined_at=now,
                    ended_at=None,
                )
                session.add(spectator)
            else:
                spectator.is_active = True
                spectator.joined_at = now
                spectator.ended_at = None

            self._consume_invite(
                session,
                invite,
                actor_user_id,
                now,
            )
            session.add(
                CampaignAuditEvent(
                    id=uuid4(),
                    campaign_id=campaign_id,
                    actor_user_id=actor_user_id,
                    action="spectator_invite_accepted",
                    details={
                        "invite_id": str(invite.id),
                        "spectator_user_id": str(actor_user_id),
                    },
                )
            )
            session.flush()
            return CampaignSpectatorOutput.model_validate(spectator)

    def revoke_campaign_spectator(
        self,
        campaign_id: UUID,
        spectator_user_id: UUID,
        actor_user_id: UUID,
    ) -> CampaignSpectatorOutput:
        now = datetime.now(timezone.utc)
        with self.database.transaction_scope(
            immediate=self.database.engine.dialect.name == "sqlite"
        ) as session:
            campaign = session.scalar(
                select(Campaign)
                .where(Campaign.id == campaign_id)
                .with_for_update()
            )
            self._require_campaign_owner(campaign, actor_user_id)

            creator = session.get(User, actor_user_id)
            if creator is None or not creator.is_active:
                raise InviteUnauthorizedError("Usuario nao autorizado")
            spectator = session.scalar(
                select(CampaignSpectator)
                .where(
                    CampaignSpectator.campaign_id == campaign_id,
                    CampaignSpectator.user_id == spectator_user_id,
                    CampaignSpectator.is_active.is_(True),
                )
                .with_for_update()
            )
            if spectator is None:
                raise InviteSpectatorNotFoundError(
                    "Espectador inexistente ou inativo"
                )

            spectator.is_active = False
            spectator.ended_at = now
            session.add(
                CampaignAuditEvent(
                    id=uuid4(),
                    campaign_id=campaign_id,
                    actor_user_id=actor_user_id,
                    action="spectator_access_revoked",
                    details={"spectator_user_id": str(spectator_user_id)},
                )
            )
            session.flush()
            return CampaignSpectatorOutput.model_validate(spectator)

    def revoke_invite(
        self,
        invite_id: UUID,
        authorized_as_administrator: bool = False,
    ) -> InviteOutput:
        if not authorized_as_administrator:
            raise InviteUnauthorizedError("Operacao nao autorizada")
        now = datetime.now(timezone.utc)
        with self.database.transaction_scope() as session:
            invite = InviteRepository(session).get_by_id(invite_id)
            if invite is None:
                raise InviteInvalidError("Convite inexistente")
            if invite.used_at is not None:
                raise InviteUsedError("Convite ja utilizado")
            if invite.revoked_at is not None:
                return InviteOutput.model_validate(invite)
            InviteRepository(session).revoke(invite, now)
            session.flush()
            return InviteOutput.model_validate(invite)

    def list_campaign_invites(
        self,
        campaign_id: UUID,
        actor_user_id: UUID,
    ) -> list[CampaignInviteOutput]:
        now = datetime.now(timezone.utc)
        with self.database.session_scope() as session:
            campaign = session.get(Campaign, campaign_id)
            self._require_campaign_owner(campaign, actor_user_id)
            invites = InviteRepository(session).list_for_campaign(campaign_id)
            return [
                self._campaign_invite_output(invite, now)
                for invite in invites
            ]

    def revoke_campaign_invite(
        self,
        campaign_id: UUID,
        invite_id: UUID,
        actor_user_id: UUID,
    ) -> CampaignInviteOutput:
        now = datetime.now(timezone.utc)
        with self.database.transaction_scope(
            immediate=self.database.engine.dialect.name == "sqlite"
        ) as session:
            invite = session.scalar(
                select(UserInvite)
                .where(
                    UserInvite.id == invite_id,
                    UserInvite.campaign_id == campaign_id,
                )
                .with_for_update()
            )
            if invite is None:
                raise InviteInvalidError("Convite inexistente")
            campaign = session.scalar(
                select(Campaign)
                .where(Campaign.id == campaign_id)
                .with_for_update()
            )
            self._require_campaign_owner(campaign, actor_user_id)
            if invite.used_at is not None:
                raise InviteUsedError("Convite ja utilizado")
            if invite.revoked_at is None:
                InviteRepository(session).revoke(invite, now)
                session.add(
                    CampaignAuditEvent(
                        id=uuid4(),
                        campaign_id=campaign_id,
                        actor_user_id=actor_user_id,
                        action="invite_revoked",
                        details={
                            "invite_id": str(invite.id),
                            "purpose": invite.purpose,
                            "recipient_user_id": (
                                str(invite.recipient_user_id)
                                if invite.recipient_user_id is not None
                                else None
                            ),
                        },
                    )
                )
                session.flush()
            return self._campaign_invite_output(invite, now)

    def accept_invite(
        self,
        data: AcceptInviteRequest,
    ) -> tuple[UserOutput, str, str]:
        try:
            data = AcceptInviteRequest.model_validate(data.model_dump())
        except ValidationError as exc:
            raise InviteValidationError("Dados de cadastro invalidos") from exc

        now = datetime.now(timezone.utc)
        token_hash = self.hash_token(data.token)

        with self.database.transaction_scope(
            immediate=self.database.engine.dialect.name == "sqlite"
        ) as session:
            invite = self._get_usable_invite(session, token_hash, now)
            if invite.purpose != InvitePurpose.PLAYER.value:
                raise InviteInvalidError("Convite invalido")
            self._campaign_for_join(session, invite, None)

            try:
                user = self.user_service.create_in_session(
                    session,
                    UserCreate(
                        username=data.username,
                        email=data.email,
                        display_name=data.display_name,
                    ),
                )
            except UserValidationError as exc:
                raise InviteValidationError("Dados de cadastro invalidos") from exc
            except UserConflictError as exc:
                raise InviteInvalidError("Dados de cadastro invalidos") from exc

            try:
                self.auth_service.set_password_in_session(
                    session,
                    user,
                    data.password,
                )
                session.flush()
            except PasswordValidationError as exc:
                raise InviteValidationError("Senha invalida") from exc

            campaign, participant = self._campaign_for_join(
                session,
                invite,
                user.id,
            )
            if campaign is not None:
                self._add_player(
                    session,
                    campaign,
                    participant,
                    user.id,
                    now,
                )
                self._add_acceptance_audit(session, campaign.id, user.id, invite.id)
            self._consume_invite(session, invite, user.id, now)

            session.flush()
            output = UserOutput.model_validate(user)

        token, csrf_token, _, _ = self.auth_service.create_session(output.id)
        return output, token, csrf_token

    def accept_campaign_invite_for_user(
        self,
        campaign_id: UUID,
        actor_user_id: UUID,
        data: AcceptCampaignInviteToken,
    ) -> CampaignParticipantOutput:
        try:
            data = AcceptCampaignInviteToken.model_validate(data.model_dump())
        except ValidationError as exc:
            raise InviteValidationError("Token de convite invalido") from exc

        now = datetime.now(timezone.utc)
        with self.database.transaction_scope(
            immediate=self.database.engine.dialect.name == "sqlite"
        ) as session:
            user = session.get(User, actor_user_id)
            if user is None or not user.is_active:
                raise InviteUnauthorizedError("Usuario nao autorizado")
            invite = self._get_usable_invite(
                session,
                self.hash_token(data.token),
                now,
            )
            if invite.campaign_id != campaign_id:
                raise InviteInvalidError("Convite invalido")
            if invite.purpose != InvitePurpose.PLAYER.value:
                raise InviteInvalidError("Convite invalido")
            campaign, participant = self._campaign_for_join(
                session,
                invite,
                actor_user_id,
            )
            if campaign is None:
                raise InviteInvalidError("Convite invalido")
            membership = self._add_player(
                session,
                campaign,
                participant,
                actor_user_id,
                now,
            )
            self._add_acceptance_audit(
                session,
                campaign.id,
                actor_user_id,
                invite.id,
            )
            self._consume_invite(
                session,
                invite,
                actor_user_id,
                now,
            )
            session.flush()
            return CampaignParticipantOutput(
                user_id=user.id,
                username=user.username,
                display_name=user.display_name,
                joined_at=membership.joined_at,
            )

    @staticmethod
    def _require_campaign_owner(
        campaign: Campaign | None,
        actor_user_id: UUID,
    ) -> Campaign:
        if campaign is None:
            raise InviteInvalidError("Campanha inexistente")
        if campaign.owner_user_id != actor_user_id:
            raise InviteUnauthorizedError("Operacao nao autorizada")
        return campaign

    @staticmethod
    def _ensure_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @classmethod
    def _campaign_invite_output(
        cls,
        invite: UserInvite,
        now: datetime,
    ) -> CampaignInviteOutput:
        now_utc = cls._ensure_utc(now)
        expires_at = cls._ensure_utc(invite.expires_at)
        if invite.used_at is not None:
            state = CampaignInviteState.ACCEPTED
        elif invite.revoked_at is not None:
            state = CampaignInviteState.REVOKED
        elif expires_at <= now_utc:
            state = CampaignInviteState.EXPIRED
        else:
            state = CampaignInviteState.PENDING
        if invite.campaign_id is None:
            raise InviteInvalidError("Convite sem campanha")
        return CampaignInviteOutput(
            id=invite.id,
            created_at=invite.created_at,
            expires_at=invite.expires_at,
            used_at=invite.used_at,
            revoked_at=invite.revoked_at,
            created_by_user_id=invite.created_by_user_id,
            used_by_user_id=invite.used_by_user_id,
            campaign_id=invite.campaign_id,
            purpose=InvitePurpose(invite.purpose),
            recipient_user_id=invite.recipient_user_id,
            state=state,
        )

    @classmethod
    def _get_usable_invite(
        cls,
        session: Session,
        token_hash: str,
        now: datetime,
    ) -> UserInvite:
        invite = session.scalar(
            select(UserInvite)
            .where(UserInvite.token_hash == token_hash)
            .with_for_update()
        )
        if invite is None:
            raise InviteInvalidError("Convite invalido")
        if invite.revoked_at is not None:
            raise InviteRevokedError("Convite revogado")
        if invite.used_at is not None:
            raise InviteUsedError("Convite ja utilizado")
        now_utc = cls._ensure_utc(now)
        expires_at = cls._ensure_utc(invite.expires_at)
        if expires_at <= now_utc:
            raise InviteExpiredError("Convite expirado")
        return invite

    @staticmethod
    def _campaign_for_join(
        session: Session,
        invite: UserInvite,
        user_id: UUID | None,
    ) -> tuple[Campaign | None, CampaignParticipant | None]:
        if invite.campaign_id is None:
            return None, None
        campaign = session.scalar(
            select(Campaign)
            .where(Campaign.id == invite.campaign_id)
            .with_for_update()
        )
        if campaign is None:
            raise InviteInvalidError("Campanha inexistente")
        if campaign.status not in (
            CampaignStatus.PREPARATION,
            CampaignStatus.ACTIVE,
        ):
            raise InviteCampaignUnavailableError(
                "A campanha nao aceita novos jogadores"
            )
        if user_id is not None and campaign.owner_user_id == user_id:
            raise InviteUnauthorizedError("O Owner nao pode aderir como Player")
        participant = None
        if user_id is not None:
            participant = session.scalar(
                select(CampaignParticipant)
                .where(
                    CampaignParticipant.campaign_id == campaign.id,
                    CampaignParticipant.user_id == user_id,
                )
                .with_for_update()
            )
            if participant is not None and participant.is_active:
                raise InviteAlreadyMemberError("Usuario ja participa da campanha")
        active_players = session.scalar(
            select(func.count())
            .select_from(CampaignParticipant)
            .where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.is_active.is_(True),
            )
        )
        if int(active_players or 0) >= 4:
            raise InviteCampaignFullError("Limite de jogadores atingido")
        return campaign, participant

    @staticmethod
    def _close_active_spectator(
        session: Session,
        campaign_id: UUID,
        user_id: UUID,
        now: datetime,
    ) -> None:
        spectator = session.scalar(
            select(CampaignSpectator)
            .where(
                CampaignSpectator.campaign_id == campaign_id,
                CampaignSpectator.user_id == user_id,
                CampaignSpectator.is_active.is_(True),
            )
            .with_for_update()
        )
        if spectator is not None:
            spectator.is_active = False
            spectator.ended_at = now
            session.flush()

    @classmethod
    def _add_player(
        cls,
        session: Session,
        campaign: Campaign,
        participant: CampaignParticipant | None,
        user_id: UUID,
        now: datetime,
    ) -> CampaignParticipant:
        cls._close_active_spectator(session, campaign.id, user_id, now)
        if participant is None:
            participant = CampaignParticipant(
                id=uuid4(),
                campaign_id=campaign.id,
                user_id=user_id,
                is_active=True,
                joined_at=now,
                ended_at=None,
            )
            session.add(participant)
        else:
            participant.is_active = True
            participant.joined_at = now
            participant.ended_at = None
        session.flush()
        return participant

    @staticmethod
    def _add_acceptance_audit(
        session: Session,
        campaign_id: UUID,
        actor_user_id: UUID,
        invite_id: UUID,
    ) -> None:
        session.add(
            CampaignAuditEvent(
                id=uuid4(),
                campaign_id=campaign_id,
                actor_user_id=actor_user_id,
                action="invite_accepted",
                details={
                    "invite_id": str(invite_id),
                    "participant_user_id": str(actor_user_id),
                },
            )
        )

    @classmethod
    def _consume_invite(
        cls,
        session: Session,
        invite: UserInvite,
        user_id: UUID,
        now: datetime,
    ) -> None:
        now_utc = cls._ensure_utc(now)
        result = session.execute(
            update(UserInvite)
            .where(
                UserInvite.id == invite.id,
                UserInvite.used_at.is_(None),
                UserInvite.revoked_at.is_(None),
                UserInvite.expires_at > now_utc,
            )
            .values(
                used_at=now_utc,
                used_by_user_id=user_id,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise InviteUsedError("Convite ja utilizado")
