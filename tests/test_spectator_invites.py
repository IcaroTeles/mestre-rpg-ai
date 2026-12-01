import sqlite3
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text

from app.core.authorization_engine.authorization_service import AuthorizationService
from app.core.authorization_engine.authorization_types import AuthorizationRole
from app.core.campaign_engine.campaign_service import CampaignService
from app.core.campaign_engine.campaign_types import (
    CampaignDuration,
    CampaignFrequency,
    CampaignStatus,
)
from app.core.database import DatabaseManager
from app.core.database_models import (
    Campaign,
    CampaignAuditEvent,
    CampaignParticipant,
    CampaignSession,
    CampaignSpectator,
    User,
    UserInvite,
)
from app.core.invite_engine.invite_repository import InviteRepository
from app.core.invite_engine.invite_schemas import (
    AcceptCampaignInviteToken,
    AcceptInviteRequest,
)
from app.core.invite_engine.invite_service import (
    InviteAlreadyMemberError,
    InviteCampaignUnavailableError,
    InviteExpiredError,
    InviteInvalidError,
    InvitePendingExistsError,
    InviteRevokedError,
    InviteService,
    InviteUnauthorizedError,
    InviteUsedError,
)
from app.core.session_engine.session_service import CampaignSessionService
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService


BASE_REVISION = "e236ac904b7d"


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "spectator_invites.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    manager = DatabaseManager(f"sqlite:///{database_path.as_posix()}")
    yield manager
    manager.dispose()


def create_user(database, username, email=None):
    return UserService(database).create(
        UserCreate(
            username=username,
            email=email or f"{username}@example.com",
            display_name=username.title(),
        )
    )


def create_campaign(database, owner, name):
    return CampaignService(database).create(
        owner.id,
        {
            "name": name,
            "duration_category": CampaignDuration.MEDIUM,
            "frequency": CampaignFrequency.WEEKLY,
        },
    )


def spectator_count(database, campaign_id, *, active_only=False):
    statement = select(func.count()).select_from(CampaignSpectator).where(
        CampaignSpectator.campaign_id == campaign_id
    )
    if active_only:
        statement = statement.where(CampaignSpectator.is_active.is_(True))
    with database.session_scope() as session:
        return session.scalar(statement)


def accept_spectator(service, campaign_id, user_id, token):
    return service.accept_spectator_invite_for_user(
        campaign_id,
        user_id,
        AcceptCampaignInviteToken(token=token),
    )


def test_spectator_invite_targets_existing_active_account_by_email(database):
    owner = create_user(database, "owner")
    recipient = create_user(database, "recipient", "Reader@Example.com")
    campaign = create_campaign(database, owner, "Spectator Invite Campaign")
    service = InviteService(database)

    created = service.create_spectator_invite(
        campaign.id,
        owner.id,
        " READER@example.com ",
    )

    assert created.invite.purpose == "spectator"
    assert created.invite.recipient_user_id == recipient.id
    assert created.invite.campaign_id == campaign.id
    assert created.invite.state == "pending"
    assert created.invite.expires_at - created.invite.created_at == timedelta(hours=48)
    with database.session_scope() as session:
        invite = session.get(UserInvite, created.invite.id)
        assert invite.token_hash == service.hash_token(created.token)
        assert invite.token_hash != created.token
        assert invite.recipient_user_id == recipient.id


def test_spectator_invite_rejects_missing_or_inactive_recipient(database):
    owner = create_user(database, "owner")
    inactive = create_user(database, "inactive")
    campaign = create_campaign(database, owner, "Recipient Validation Campaign")
    UserService(database).deactivate(inactive.id)
    service = InviteService(database)

    with pytest.raises(InviteInvalidError):
        service.create_spectator_invite(
            campaign.id,
            owner.id,
            "missing@example.com",
        )
    with pytest.raises(InviteInvalidError):
        service.create_spectator_invite(
            campaign.id,
            owner.id,
            inactive.email,
        )


def test_inactive_user_cannot_accept_spectator_invite(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Inactive Acceptance Campaign")
    service = InviteService(database)
    created = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )
    UserService(database).deactivate(spectator.id)

    with pytest.raises(InviteUnauthorizedError):
        accept_spectator(service, campaign.id, spectator.id, created.token)
    assert spectator_count(database, campaign.id) == 0
    with database.session_scope() as session:
        assert session.get(UserInvite, created.invite.id).used_at is None


def test_duplicate_pending_invites_and_active_spectator_are_blocked(database):
    owner = create_user(database, "owner")
    recipient = create_user(database, "recipient")
    campaign = create_campaign(database, owner, "Duplicate Invite Campaign")
    service = InviteService(database)
    created = service.create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )

    with pytest.raises(InvitePendingExistsError):
        service.create_spectator_invite(campaign.id, owner.id, recipient.email)

    service.revoke_campaign_invite(campaign.id, created.invite.id, owner.id)
    replacement = service.create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )
    assert replacement.invite.id != created.invite.id

    with database.transaction_scope() as session:
        session.add(
            CampaignSpectator(
                campaign_id=campaign.id,
                user_id=recipient.id,
            )
        )
    with pytest.raises(InviteAlreadyMemberError):
        service.create_spectator_invite(campaign.id, owner.id, recipient.email)


def test_spectator_acceptance_checks_token_campaign_recipient_and_status(database):
    owner = create_user(database, "owner")
    recipient = create_user(database, "recipient")
    other_user = create_user(database, "otheruser")
    campaign = create_campaign(database, owner, "Acceptance Validation Campaign")
    other_campaign = create_campaign(database, other_user, "Other Campaign")
    service = InviteService(database)
    created = service.create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )

    with pytest.raises(InviteInvalidError):
        accept_spectator(service, campaign.id, recipient.id, "x" * 43)
    with pytest.raises(InviteUnauthorizedError):
        accept_spectator(service, campaign.id, other_user.id, created.token)
    with pytest.raises(InviteInvalidError):
        accept_spectator(service, other_campaign.id, recipient.id, created.token)
    assert spectator_count(database, campaign.id) == 0
    with database.session_scope() as session:
        assert session.get(UserInvite, created.invite.id).used_at is None


def test_spectator_creation_and_acceptance_block_campaign_owner_and_active_player(
    database,
):
    owner = create_user(database, "owner")
    player = create_user(database, "player")
    future_player = create_user(database, "futureplayer")
    campaign = create_campaign(database, owner, "Role Exclusion Campaign")
    service = InviteService(database)
    with database.transaction_scope() as session:
        session.add(
            CampaignParticipant(
                campaign_id=campaign.id,
                user_id=player.id,
            )
        )

    with pytest.raises(InviteUnauthorizedError):
        service.create_spectator_invite(campaign.id, owner.id, owner.email)
    with pytest.raises(InviteAlreadyMemberError):
        service.create_spectator_invite(campaign.id, owner.id, player.email)

    with database.session_scope() as session:
        assert session.scalar(
            select(func.count())
            .select_from(UserInvite)
            .where(UserInvite.campaign_id == campaign.id)
        ) == 0
        assert session.scalar(
            select(func.count())
            .select_from(CampaignAuditEvent)
            .where(
                CampaignAuditEvent.campaign_id == campaign.id,
                CampaignAuditEvent.action == "spectator_invite_created",
            )
        ) == 0

    preexisting_player_invite = service.create_spectator_invite(
        campaign.id,
        owner.id,
        future_player.email,
    )
    owner_db_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    with database.transaction_scope() as session:
        session.add(
            CampaignParticipant(
                campaign_id=campaign.id,
                user_id=future_player.id,
            )
        )
        session.add(
            UserInvite(
                id=uuid4(),
                token_hash=service.hash_token(owner_db_token),
                created_at=now,
                expires_at=now + timedelta(hours=48),
                created_by_user_id=owner.id,
                recipient_user_id=owner.id,
                purpose="spectator",
                campaign_id=campaign.id,
            )
        )

    with pytest.raises(InviteUnauthorizedError):
        accept_spectator(service, campaign.id, owner.id, owner_db_token)
    with pytest.raises(InviteAlreadyMemberError):
        accept_spectator(
            service,
            campaign.id,
            future_player.id,
            preexisting_player_invite.token,
        )
    assert spectator_count(database, campaign.id) == 0
    with database.session_scope() as session:
        assert session.get(UserInvite, preexisting_player_invite.invite.id).used_at is None


def test_player_of_another_campaign_accepts_without_player_slot_or_role_change(
    database,
):
    campaign_owner = create_user(database, "campaignowner")
    other_owner = create_user(database, "otherowner")
    player = create_user(database, "player")
    campaign_players = [
        create_user(database, f"campaignplayer{index}")
        for index in range(4)
    ]
    campaign = create_campaign(database, campaign_owner, "Spectated Campaign")
    other_campaign = create_campaign(database, other_owner, "Player Campaign")
    with database.transaction_scope() as session:
        session.add_all(
            [
                CampaignParticipant(
                    campaign_id=other_campaign.id,
                    user_id=player.id,
                ),
                *[
                    CampaignParticipant(
                        campaign_id=campaign.id,
                        user_id=campaign_player.id,
                    )
                    for campaign_player in campaign_players
                ],
            ]
        )
    service = InviteService(database)
    created = service.create_spectator_invite(
        campaign.id,
        campaign_owner.id,
        player.email,
    )

    result = accept_spectator(service, campaign.id, player.id, created.token)

    assert result.campaign_id == campaign.id
    assert result.user_id == player.id
    assert result.is_active is True
    assert spectator_count(database, campaign.id, active_only=True) == 1
    with database.session_scope() as session:
        assert session.scalar(
            select(CampaignParticipant.id).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == player.id,
                CampaignParticipant.is_active.is_(True),
            )
        ) is None
        assert session.scalar(
            select(CampaignParticipant.id).where(
                CampaignParticipant.campaign_id == other_campaign.id,
                CampaignParticipant.user_id == player.id,
                CampaignParticipant.is_active.is_(True),
            )
        ) is not None
        assert session.scalar(
            select(func.count())
            .select_from(CampaignParticipant)
            .where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.is_active.is_(True),
            )
        ) == 4
        invite = session.get(UserInvite, created.invite.id)
        assert invite.used_by_user_id == player.id
        assert invite.used_at is not None


def test_spectator_acceptance_reactivates_existing_link_without_duplication(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Reactivated Spectator Campaign")
    service = InviteService(database)
    created = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )
    revoked_at = datetime.now(timezone.utc) - timedelta(days=1)
    with database.transaction_scope() as session:
        link = CampaignSpectator(
            campaign_id=campaign.id,
            user_id=spectator.id,
            is_active=False,
            joined_at=revoked_at - timedelta(days=1),
            ended_at=revoked_at,
        )
        session.add(link)
        session.flush()
        link_id = link.id

    accepted = accept_spectator(service, campaign.id, spectator.id, created.token)

    assert accepted.id == link_id
    assert accepted.is_active is True
    assert accepted.ended_at is None
    assert spectator_count(database, campaign.id) == 1


@pytest.mark.parametrize(
    ("failure", "expected_error"),
    [
        ("expired", InviteExpiredError),
        ("revoked", InviteRevokedError),
    ],
)
def test_spectator_invitation_rejects_expired_and_revoked_tokens(
    database,
    failure,
    expected_error,
):
    owner = create_user(database, f"owner{failure}")
    spectator = create_user(database, f"spectator{failure}")
    campaign = create_campaign(database, owner, f"{failure.title()} Campaign")
    service = InviteService(database)
    created = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )
    if failure == "expired":
        with database.transaction_scope() as session:
            invite = session.get(UserInvite, created.invite.id)
            invite.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    else:
        service.revoke_campaign_invite(campaign.id, created.invite.id, owner.id)

    with pytest.raises(expected_error):
        accept_spectator(service, campaign.id, spectator.id, created.token)
    assert spectator_count(database, campaign.id) == 0


def test_used_spectator_token_cannot_be_consumed_twice(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Used Token Campaign")
    service = InviteService(database)
    created = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )

    accept_spectator(service, campaign.id, spectator.id, created.token)
    with pytest.raises(InviteUsedError):
        accept_spectator(service, campaign.id, spectator.id, created.token)
    assert spectator_count(database, campaign.id) == 1


def test_invite_purposes_cannot_be_cross_accepted(database):
    owner = create_user(database, "owner")
    player = create_user(database, "player")
    campaign = create_campaign(database, owner, "Invite Purpose Campaign")
    service = InviteService(database)
    player_invite = service.create_campaign_invite(campaign.id, owner.id)

    with pytest.raises(InviteInvalidError):
        accept_spectator(service, campaign.id, player.id, player_invite.token)

    spectator_invite = service.create_spectator_invite(
        campaign.id,
        owner.id,
        player.email,
    )
    with pytest.raises(InviteInvalidError):
        service.accept_campaign_invite_for_user(
            campaign.id,
            player.id,
            AcceptCampaignInviteToken(token=spectator_invite.token),
        )
    with pytest.raises(InviteInvalidError):
        service.accept_invite(
            AcceptInviteRequest(
                token=spectator_invite.token,
                username="newaccount",
                email="newaccount@example.com",
                display_name="New Account",
                password="SenhaSegura123",
            )
        )


def test_only_owner_can_revoke_spectator_access_without_affecting_other_data(
    database,
):
    owner = create_user(database, "owner")
    other_owner = create_user(database, "otherowner")
    spectator = create_user(database, "spectator")
    other_spectator = create_user(database, "otherspectator")
    player = create_user(database, "player")
    campaign = create_campaign(database, owner, "Revocation Campaign")
    other_campaign = create_campaign(database, other_owner, "Other Campaign")
    with database.transaction_scope() as session:
        session.add_all(
            [
                CampaignSpectator(campaign_id=campaign.id, user_id=spectator.id),
                CampaignSpectator(
                    campaign_id=campaign.id,
                    user_id=other_spectator.id,
                ),
                CampaignSpectator(
                    campaign_id=other_campaign.id,
                    user_id=spectator.id,
                ),
                CampaignParticipant(campaign_id=campaign.id, user_id=player.id),
            ]
        )
    campaign_session = CampaignSessionService(database).create(campaign.id)
    service = InviteService(database)

    with pytest.raises(InviteUnauthorizedError):
        service.revoke_campaign_spectator(
            campaign.id,
            spectator.id,
            other_owner.id,
        )
    revoked = service.revoke_campaign_spectator(
        campaign.id,
        spectator.id,
        owner.id,
    )

    assert revoked.is_active is False
    assert revoked.ended_at is not None
    with database.session_scope() as session:
        target_link = session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign.id,
                CampaignSpectator.user_id == spectator.id,
            )
        )
        other_campaign_link = session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == other_campaign.id,
                CampaignSpectator.user_id == spectator.id,
            )
        )
        other_link_is_active = session.scalar(
            select(CampaignSpectator.is_active).where(
                CampaignSpectator.campaign_id == campaign.id,
                CampaignSpectator.user_id == other_spectator.id,
            )
        )
        player_link_is_active = session.scalar(
            select(CampaignParticipant.is_active).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == player.id,
            )
        )
        stored_session = session.get(CampaignSession, campaign_session.id)
        assert target_link.ended_at is not None
        assert target_link.is_active is False
        assert other_campaign_link.is_active is True
        assert stored_session.campaign_id == campaign.id
    assert other_link_is_active is True
    assert player_link_is_active is True


def test_failed_spectator_invite_consumption_rolls_back_link_and_token(
    database,
    monkeypatch,
):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Rollback Campaign")
    service = InviteService(database)
    created = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )

    def fail_consume(session, invite, user_id, now):
        raise RuntimeError("simulated token consumption failure")

    monkeypatch.setattr(
        InviteService,
        "_consume_invite",
        staticmethod(fail_consume),
    )
    with pytest.raises(RuntimeError, match="simulated token consumption failure"):
        accept_spectator(service, campaign.id, spectator.id, created.token)

    assert spectator_count(database, campaign.id) == 0
    with database.session_scope() as session:
        invite = session.get(UserInvite, created.invite.id)
        assert invite.used_at is None
        assert invite.used_by_user_id is None


def test_concurrent_spectator_invite_creation_prevents_duplicate_pending(
    database,
):
    owner = create_user(database, "owner")
    recipient = create_user(database, "recipient")
    campaign = create_campaign(database, owner, "Concurrent Invite Campaign")
    barrier = Barrier(2)

    def create_invite():
        barrier.wait(timeout=10)
        try:
            InviteService(database).create_spectator_invite(
                campaign.id,
                owner.id,
                recipient.email,
            )
            return "created"
        except InvitePendingExistsError:
            return "duplicate"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: create_invite(), range(2)))

    assert results.count("created") == 1
    assert results.count("duplicate") == 1
    with database.session_scope() as session:
        assert session.scalar(
            select(func.count())
            .select_from(UserInvite)
            .where(
                UserInvite.campaign_id == campaign.id,
                UserInvite.recipient_user_id == recipient.id,
                UserInvite.purpose == "spectator",
                UserInvite.used_at.is_(None),
                UserInvite.revoked_at.is_(None),
            )
        ) == 1


def test_concurrent_acceptance_of_same_token_consumes_once(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Concurrent Acceptance Campaign")
    created = InviteService(database).create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )
    barrier = Barrier(2)

    def accept():
        barrier.wait(timeout=10)
        try:
            accept_spectator(
                InviteService(database),
                campaign.id,
                spectator.id,
                created.token,
            )
            return "accepted"
        except InviteUsedError:
            return "used"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: accept(), range(2)))

    assert results.count("accepted") == 1
    assert results.count("used") == 1
    assert spectator_count(database, campaign.id, active_only=True) == 1


def test_concurrent_distinct_invites_do_not_duplicate_spectator_link(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Concurrent Link Campaign")
    service = InviteService(database)
    first = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )
    second_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    with database.transaction_scope() as session:
        session.add(
            UserInvite(
                id=uuid4(),
                token_hash=service.hash_token(second_token),
                created_at=now,
                expires_at=now + timedelta(hours=48),
                created_by_user_id=owner.id,
                recipient_user_id=spectator.id,
                purpose="spectator",
                campaign_id=campaign.id,
            )
        )

    barrier = Barrier(2)

    def accept(token):
        barrier.wait(timeout=10)
        try:
            accept_spectator(
                InviteService(database),
                campaign.id,
                spectator.id,
                token,
            )
            return "accepted"
        except InviteAlreadyMemberError:
            return "already_spectator"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(accept, (first.token, second_token)))

    assert results.count("accepted") == 1
    assert results.count("already_spectator") == 1
    assert spectator_count(database, campaign.id, active_only=True) == 1


def test_spectator_invite_migration_preserves_player_invites(tmp_path):
    database_path = tmp_path / "spectator_invite_migration.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, BASE_REVISION)

    database = DatabaseManager(database_url)
    owner = create_user(database, "migrationowner")
    campaign = create_campaign(database, owner, "Migration Campaign")
    player_invite_id = uuid4()
    with database.transaction_scope() as session:
        session.execute(
            text(
                "INSERT INTO user_invites "
                "(id, token_hash, expires_at, created_by_user_id, purpose, campaign_id) "
                "VALUES (:id, :token_hash, :expires_at, :created_by, 'player', :campaign_id)"
            ),
            {
                "id": player_invite_id.hex,
                "token_hash": "a" * 64,
                "expires_at": datetime.now(timezone.utc) + timedelta(hours=48),
                "created_by": owner.id.hex,
                "campaign_id": campaign.id.hex,
            },
        )
    database.dispose()

    command.upgrade(config, "head")
    connection = sqlite3.connect(database_path)
    player_invite = connection.execute(
        "SELECT purpose, recipient_user_id FROM user_invites WHERE id = ?",
        (player_invite_id.hex,),
    ).fetchone()
    columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(user_invites)").fetchall()
    }
    connection.close()

    assert player_invite == ("player", None)
    assert "recipient_user_id" in columns

    command.downgrade(config, BASE_REVISION)
    connection = sqlite3.connect(database_path)
    player_invite = connection.execute(
        "SELECT purpose FROM user_invites WHERE id = ?",
        (player_invite_id.hex,),
    ).fetchone()
    columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(user_invites)").fetchall()
    }
    connection.close()
    assert player_invite == ("player",)
    assert "recipient_user_id" not in columns

    command.upgrade(config, "head")
    connection = sqlite3.connect(database_path)
    columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(user_invites)").fetchall()
    }
    connection.close()
    assert "recipient_user_id" in columns


def test_spectator_invite_migration_refuses_downgrade_with_spectator_data(
    tmp_path,
):
    database_path = tmp_path / "spectator_invite_downgrade_guard.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")

    database = DatabaseManager(database_url)
    owner = create_user(database, "downgradeowner")
    recipient = create_user(database, "downgraderecipient")
    campaign = create_campaign(database, owner, "Downgrade Guard Campaign")
    created = InviteService(database).create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )
    database.dispose()

    with pytest.raises(RuntimeError, match="spectator invitations exist"):
        command.downgrade(config, "2a71c8d3f0b4")

    database = DatabaseManager(database_url)
    with database.session_scope() as session:
        invite = session.get(UserInvite, created.invite.id)
        assert invite.purpose == "spectator"
        assert invite.recipient_user_id == recipient.id
    database.dispose()


def test_spectator_invite_migration_refuses_downgrade_with_spectator_link_only(
    tmp_path,
):
    database_path = tmp_path / "spectator_link_downgrade_guard.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")

    database = DatabaseManager(database_url)
    owner = create_user(database, "linkdowngradeowner")
    recipient = create_user(database, "linkdowngraderecipient")
    campaign = create_campaign(database, owner, "Link Downgrade Guard")
    with database.transaction_scope() as session:
        session.add(
            CampaignSpectator(
                campaign_id=campaign.id,
                user_id=recipient.id,
                is_active=False,
                joined_at=datetime.now(timezone.utc),
                ended_at=datetime.now(timezone.utc),
            )
        )
    database.dispose()

    with pytest.raises(RuntimeError, match="spectator links exist"):
        command.downgrade(config, "2a71c8d3f0b4")

    database = DatabaseManager(database_url)
    with database.session_scope() as session:
        spectator = session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign.id,
                CampaignSpectator.user_id == recipient.id,
            )
        )
        assert spectator is not None
        assert spectator.is_active is False
    database.dispose()


@pytest.mark.parametrize(
    ("target_status", "allowed"),
    [
        (CampaignStatus.PREPARATION, True),
        (CampaignStatus.ACTIVE, True),
        (CampaignStatus.PAUSED, True),
        (CampaignStatus.ENDED, False),
    ],
)
def test_spectator_invite_creation_and_acceptance_respect_campaign_status(
    database,
    target_status,
    allowed,
):
    owner = create_user(database, f"statusowner{target_status.value.lower()}")
    spectator = create_user(database, f"statusspec{target_status.value.lower()}")
    campaign = create_campaign(database, owner, f"Status {target_status.value}")
    campaigns = CampaignService(database)
    if target_status == CampaignStatus.ACTIVE:
        campaigns.transition(owner.id, campaign.id, "start")
    elif target_status == CampaignStatus.PAUSED:
        campaigns.transition(owner.id, campaign.id, "start")
        campaigns.transition(owner.id, campaign.id, "pause")
    elif target_status == CampaignStatus.ENDED:
        campaigns.transition(owner.id, campaign.id, "end")

    service = InviteService(database)
    if allowed:
        created = service.create_spectator_invite(
            campaign.id,
            owner.id,
            spectator.email,
        )
        accepted = accept_spectator(service, campaign.id, spectator.id, created.token)
        assert accepted.is_active is True
        assert spectator_count(database, campaign.id, active_only=True) == 1
    else:
        with pytest.raises(InviteCampaignUnavailableError):
            service.create_spectator_invite(campaign.id, owner.id, spectator.email)
        with database.session_scope() as session:
            assert session.scalar(
                select(func.count())
                .select_from(UserInvite)
                .where(UserInvite.campaign_id == campaign.id)
            ) == 0
            assert session.scalar(
                select(func.count())
                .select_from(CampaignAuditEvent)
                .where(
                    CampaignAuditEvent.campaign_id == campaign.id,
                    CampaignAuditEvent.action == "spectator_invite_created",
                )
            ) == 0


def test_ended_campaign_rejects_acceptance_of_existing_spectator_invite(database):
    owner = create_user(database, "endedowner")
    spectator = create_user(database, "endedspectator")
    campaign = create_campaign(database, owner, "Ended Campaign")
    service = InviteService(database)
    created = service.create_spectator_invite(campaign.id, owner.id, spectator.email)
    CampaignService(database).transition(owner.id, campaign.id, "end")

    with pytest.raises(InviteCampaignUnavailableError):
        accept_spectator(service, campaign.id, spectator.id, created.token)

    assert spectator_count(database, campaign.id) == 0
    with database.session_scope() as session:
        invite = session.get(UserInvite, created.invite.id)
        assert invite.used_at is None


def test_accepting_player_invite_closes_spectator_link_atomically(
    database,
    monkeypatch,
):
    owner = create_user(database, "transowner")
    other_owner = create_user(database, "transotherowner")
    member = create_user(database, "transmember")
    campaign = create_campaign(database, owner, "Transition Campaign")
    other_campaign = create_campaign(database, other_owner, "Other Spectated Campaign")
    with database.transaction_scope() as session:
        spectator_link = CampaignSpectator(
            campaign_id=campaign.id,
            user_id=member.id,
            is_active=True,
        )
        other_spectator_link = CampaignSpectator(
            campaign_id=other_campaign.id,
            user_id=member.id,
            is_active=True,
        )
        session.add_all([spectator_link, other_spectator_link])
        session.flush()
        spectator_link_id = spectator_link.id

    observed_states = []
    original_audit = InviteService._add_acceptance_audit

    def inspect_mid_transaction(session, camp_id, actor_user_id, invite_id):
        spec_active = session.scalar(
            select(CampaignSpectator.is_active).where(
                CampaignSpectator.campaign_id == camp_id,
                CampaignSpectator.user_id == actor_user_id,
            )
        )
        part_active = session.scalar(
            select(CampaignParticipant.is_active).where(
                CampaignParticipant.campaign_id == camp_id,
                CampaignParticipant.user_id == actor_user_id,
            )
        )
        observed_states.append((spec_active, part_active))
        original_audit(session, camp_id, actor_user_id, invite_id)

    monkeypatch.setattr(
        InviteService,
        "_add_acceptance_audit",
        staticmethod(inspect_mid_transaction),
    )

    service = InviteService(database)
    player_invite = service.create_campaign_invite(campaign.id, owner.id)
    participant = service.accept_campaign_invite_for_user(
        campaign.id,
        member.id,
        AcceptCampaignInviteToken(token=player_invite.token),
    )

    assert participant.user_id == member.id
    assert observed_states == [(False, True)]
    assert AuthorizationService(database).resolve(member.id, campaign.id).roles == frozenset(
        {AuthorizationRole.PLAYER}
    )
    assert (
        AuthorizationService(database).resolve(member.id, other_campaign.id).roles
        == frozenset({AuthorizationRole.SPECTATOR})
    )
    with database.session_scope() as session:
        closed_spectator = session.get(CampaignSpectator, spectator_link_id)
        other_spectator = session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == other_campaign.id,
                CampaignSpectator.user_id == member.id,
            )
        )
        assert closed_spectator is not None
        assert closed_spectator.is_active is False
        assert closed_spectator.ended_at is not None
        assert other_spectator.is_active is True


def test_player_transition_rolls_back_spectator_closure_on_failure(
    database,
    monkeypatch,
):
    owner = create_user(database, "failtransowner")
    member = create_user(database, "failtransmember")
    campaign = create_campaign(database, owner, "Failed Transition Campaign")
    with database.transaction_scope() as session:
        session.add(
            CampaignSpectator(
                campaign_id=campaign.id,
                user_id=member.id,
                is_active=True,
            )
        )
    service = InviteService(database)
    player_invite = service.create_campaign_invite(campaign.id, owner.id)

    def fail_consume(session, invite, user_id, now):
        raise RuntimeError("simulated transition failure")

    monkeypatch.setattr(
        InviteService,
        "_consume_invite",
        staticmethod(fail_consume),
    )

    with pytest.raises(RuntimeError, match="simulated transition failure"):
        service.accept_campaign_invite_for_user(
            campaign.id,
            member.id,
            AcceptCampaignInviteToken(token=player_invite.token),
        )

    with database.session_scope() as session:
        spectator_link = session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign.id,
                CampaignSpectator.user_id == member.id,
            )
        )
        participant_link = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == member.id,
            )
        )
        invite = session.get(UserInvite, player_invite.invite.id)
        assert spectator_link.is_active is True
        assert spectator_link.ended_at is None
        assert participant_link is None
        assert invite.used_at is None


def test_revoke_campaign_invite_audits_player_and_spectator_metadata(database):
    owner = create_user(database, "revokeauditowner")
    other_owner = create_user(database, "revokeauditotherowner")
    recipient = create_user(database, "revokeauditrecipient")
    campaign = create_campaign(database, owner, "Revoke Audit Campaign")
    other_campaign = create_campaign(database, other_owner, "Other Audit Campaign")
    service = InviteService(database)

    player_invite = service.create_campaign_invite(campaign.id, owner.id)
    spectator_invite = service.create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )
    other_invite = service.create_campaign_invite(other_campaign.id, other_owner.id)

    revoked_player = service.revoke_campaign_invite(
        campaign.id,
        player_invite.invite.id,
        owner.id,
    )
    revoked_spectator = service.revoke_campaign_invite(
        campaign.id,
        spectator_invite.invite.id,
        owner.id,
    )

    assert revoked_player.state == "revoked"
    assert revoked_spectator.state == "revoked"

    with database.session_scope() as session:
        events = list(
            session.scalars(
                select(CampaignAuditEvent)
                .where(
                    CampaignAuditEvent.campaign_id == campaign.id,
                    CampaignAuditEvent.action == "invite_revoked",
                )
                .order_by(CampaignAuditEvent.created_at, CampaignAuditEvent.id)
            )
        )
        details_by_invite = {
            event.details["invite_id"]: event.details for event in events
        }
        actor_ids = {event.actor_user_id for event in events}

    assert len(events) == 2
    assert actor_ids == {owner.id}
    assert details_by_invite[str(player_invite.invite.id)] == {
        "invite_id": str(player_invite.invite.id),
        "purpose": "player",
        "recipient_user_id": None,
    }
    assert details_by_invite[str(spectator_invite.invite.id)] == {
        "invite_id": str(spectator_invite.invite.id),
        "purpose": "spectator",
        "recipient_user_id": str(recipient.id),
    }

    # Revogacao nao autorizada, inexistente, de outra campanha ou ja usada nao gera evento
    with pytest.raises(InviteUnauthorizedError):
        service.revoke_campaign_invite(other_campaign.id, other_invite.invite.id, owner.id)
    with pytest.raises(InviteInvalidError):
        service.revoke_campaign_invite(campaign.id, other_invite.invite.id, owner.id)
    with pytest.raises(InviteInvalidError):
        service.revoke_campaign_invite(campaign.id, uuid4(), owner.id)

    used_invite = service.create_campaign_invite(campaign.id, owner.id)
    used_user = create_user(database, "revokeuseduser")
    service.accept_campaign_invite_for_user(
        campaign.id,
        used_user.id,
        AcceptCampaignInviteToken(token=used_invite.token),
    )
    with pytest.raises(InviteUsedError):
        service.revoke_campaign_invite(campaign.id, used_invite.invite.id, owner.id)

    with database.session_scope() as session:
        total_revoked_events = session.scalar(
            select(func.count())
            .select_from(CampaignAuditEvent)
            .where(CampaignAuditEvent.action == "invite_revoked")
        )
        other_invite_row = session.get(UserInvite, other_invite.invite.id)
        assert total_revoked_events == 2
        assert other_invite_row.revoked_at is None


def test_revoke_campaign_invite_rolls_back_invite_and_audit_on_failure(
    database,
    monkeypatch,
):
    owner = create_user(database, "revokerollbackowner")
    recipient = create_user(database, "revokerollbackrecipient")
    campaign = create_campaign(database, owner, "Revoke Rollback Campaign")
    service = InviteService(database)
    spectator_invite = service.create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )

    def fail_output(invite, now):
        raise RuntimeError("simulated revoke rollback failure")

    monkeypatch.setattr(
        InviteService,
        "_campaign_invite_output",
        staticmethod(fail_output),
    )

    with pytest.raises(RuntimeError, match="simulated revoke rollback failure"):
        service.revoke_campaign_invite(
            campaign.id,
            spectator_invite.invite.id,
            owner.id,
        )

    with database.session_scope() as session:
        stored_invite = session.get(UserInvite, spectator_invite.invite.id)
        revoked_events = session.scalar(
            select(func.count())
            .select_from(CampaignAuditEvent)
            .where(
                CampaignAuditEvent.campaign_id == campaign.id,
                CampaignAuditEvent.action == "invite_revoked",
            )
        )
        assert stored_invite.revoked_at is None
        assert revoked_events == 0

    def fail_revoke(self, invite, now):
        raise RuntimeError("simulated repository revoke failure")

    monkeypatch.undo()
    monkeypatch.setattr(InviteRepository, "revoke", fail_revoke)
    with pytest.raises(RuntimeError, match="simulated repository revoke failure"):
        service.revoke_campaign_invite(
            campaign.id,
            spectator_invite.invite.id,
            owner.id,
        )

    with database.session_scope() as session:
        stored_invite = session.get(UserInvite, spectator_invite.invite.id)
        revoked_events = session.scalar(
            select(func.count())
            .select_from(CampaignAuditEvent)
            .where(
                CampaignAuditEvent.campaign_id == campaign.id,
                CampaignAuditEvent.action == "invite_revoked",
            )
        )
        assert stored_invite.revoked_at is None
        assert revoked_events == 0


def test_spectator_invite_expiration_boundaries_and_explicit_timezones(
    database,
    monkeypatch,
):
    from app.core.invite_engine import invite_service as invite_service_module

    owner = create_user(database, "tzowner")
    spectator = create_user(database, "tzspectator")
    other_spectator = create_user(database, "tzother")
    campaign = create_campaign(database, owner, "Timezone Spectator Campaign")
    service = InviteService(database)

    fixed_now = datetime(2026, 11, 28, 15, 0, 0, tzinfo=timezone.utc)
    tz_minus_3 = timezone(timedelta(hours=-3))
    tz_plus_3 = timezone(timedelta(hours=3))

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return fixed_now.replace(tzinfo=None)
            return fixed_now.astimezone(tz)

    monkeypatch.setattr(invite_service_module, "datetime", FixedDateTime)

    # 1. Limite exato (expires_at == fixed_now) e expirado em timezone explicito (+03:00)
    boundary_invite = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )
    with database.transaction_scope() as session:
        row = session.get(UserInvite, boundary_invite.invite.id)
        row.expires_at = fixed_now.astimezone(tz_minus_3)

    # No SQLite, recuperado como naive UTC; deve manter o instante exato e marcar EXPIRED
    with database.session_scope() as session:
        raw_row = session.get(UserInvite, boundary_invite.invite.id)
        assert raw_row.expires_at == fixed_now.replace(tzinfo=None)
    listed = service.list_campaign_invites(campaign.id, owner.id)
    assert listed[0].state == "expired"

    with pytest.raises(InviteExpiredError):
        accept_spectator(service, campaign.id, spectator.id, boundary_invite.token)

    # Como esta exatamente no limite de expiracao, ja permite criar convite substituto
    replacement = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )
    with database.transaction_scope() as session:
        row = session.get(UserInvite, replacement.invite.id)
        # Relogio local +03:00 parece futuro na parede, mas instante UTC e 10 min no passado
        row.expires_at = (fixed_now - timedelta(minutes=10)).astimezone(tz_plus_3)

    with pytest.raises(InviteExpiredError):
        accept_spectator(service, campaign.id, spectator.id, replacement.token)

    # 2. Convite valido com timezone explicito (-03:00) deve aceitar e preservar uso unico
    valid_invite = service.create_spectator_invite(
        campaign.id,
        owner.id,
        other_spectator.email,
    )
    with database.transaction_scope() as session:
        row = session.get(UserInvite, valid_invite.invite.id)
        # Relogio local -03:00 parece passado em UTC se nao converter, mas esta +10 min no futuro
        row.expires_at = (fixed_now + timedelta(minutes=10)).astimezone(tz_minus_3)

    accepted = accept_spectator(service, campaign.id, other_spectator.id, valid_invite.token)
    assert accepted.is_active is True
    with pytest.raises(InviteUsedError):
        accept_spectator(service, campaign.id, other_spectator.id, valid_invite.token)

    # 3. Validacao SQL direta em _consume_invite no limite exato (expires_at == now)
    boundary_consume_invite = service.create_spectator_invite(
        campaign.id,
        owner.id,
        spectator.email,
    )
    with database.transaction_scope() as session:
        row = session.get(UserInvite, boundary_consume_invite.invite.id)
        row.expires_at = fixed_now
    with database.transaction_scope() as session:
        row = session.get(UserInvite, boundary_consume_invite.invite.id)
        with pytest.raises(InviteUsedError):
            InviteService._consume_invite(
                session,
                row,
                spectator.id,
                fixed_now.astimezone(tz_minus_3),
            )

    # 4. Fluxo de aceite Player para usuario existente com timezone explicito e uso unico
    player_candidate = create_user(database, "tzplayer")
    player_boundary = service.create_campaign_invite(campaign.id, owner.id)
    with database.transaction_scope() as session:
        row = session.get(UserInvite, player_boundary.invite.id)
        row.expires_at = fixed_now.astimezone(tz_minus_3)
    with pytest.raises(InviteExpiredError):
        service.accept_campaign_invite_for_user(
            campaign.id,
            player_candidate.id,
            AcceptCampaignInviteToken(token=player_boundary.token),
        )

    player_valid = service.create_campaign_invite(campaign.id, owner.id)
    with database.transaction_scope() as session:
        row = session.get(UserInvite, player_valid.invite.id)
        row.expires_at = (fixed_now + timedelta(seconds=30)).astimezone(tz_minus_3)
    participant = service.accept_campaign_invite_for_user(
        campaign.id,
        player_candidate.id,
        AcceptCampaignInviteToken(token=player_valid.token),
    )
    assert participant.user_id == player_candidate.id
    with pytest.raises(InviteUsedError):
        service.accept_campaign_invite_for_user(
            campaign.id,
            player_candidate.id,
            AcceptCampaignInviteToken(token=player_valid.token),
        )
