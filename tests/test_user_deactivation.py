import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.core.authorization_engine.authorization_service import AuthorizationService
from app.core.campaign_engine.campaign_service import CampaignService
from app.core.campaign_engine.campaign_types import (
    CampaignDuration,
    CampaignFrequency,
)
from app.core.database import DatabaseManager
from app.core.database_models import (
    Campaign,
    CampaignAuditEvent,
    CampaignParticipant,
    CampaignSession,
    CampaignSpectator,
    User,
)
from app.core.invite_engine.invite_schemas import AcceptCampaignInviteToken
from app.core.invite_engine.invite_service import InviteService
from app.core.session_engine.session_service import CampaignSessionService
from app.core.session_engine.session_types import CampaignSessionStatus
from app.core.session_engine.session_repository import CampaignSessionRepository
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "user_deactivation.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    manager = DatabaseManager(f"sqlite:///{database_path.as_posix()}")
    yield manager
    manager.dispose()


def create_user(database, username):
    return UserService(database).create(
        UserCreate(
            username=username,
            email=f"{username}@example.com",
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


def add_players(database, campaign_id, *users):
    with database.transaction_scope() as session:
        session.add_all(
            [
                CampaignParticipant(
                    campaign_id=campaign_id,
                    user_id=user.id,
                )
                for user in users
            ]
        )


def active_player_count(database, campaign_id):
    with database.session_scope() as session:
        return session.scalar(
            select(func.count())
            .select_from(CampaignParticipant)
            .where(
                CampaignParticipant.campaign_id == campaign_id,
                CampaignParticipant.is_active.is_(True),
            )
        )


def test_deactivating_player_closes_links_and_clears_only_their_gm_assignments(
    database,
):
    target = create_user(database, "target")
    other_player = create_user(database, "otherplayer")
    owner_one = create_user(database, "ownerone")
    owner_two = create_user(database, "ownertwo")
    campaign_one = create_campaign(database, owner_one, "Campaign One")
    campaign_two = create_campaign(database, owner_two, "Campaign Two")
    add_players(database, campaign_one.id, target, other_player)
    add_players(database, campaign_two.id, target)

    sessions = CampaignSessionService(database)
    target_session_one = sessions.create(campaign_one.id)
    target_session_two = sessions.create(campaign_one.id)
    other_player_session = sessions.create(campaign_one.id)
    target_session_other_campaign = sessions.create(campaign_two.id)
    started = sessions.transition(
        campaign_one.id,
        target_session_one.id,
        CampaignSessionStatus.ACTIVE,
    )
    sessions.assign_gm(campaign_one.id, target_session_one.id, target.id)
    sessions.assign_gm(campaign_one.id, target_session_two.id, target.id)
    sessions.assign_gm(campaign_one.id, other_player_session.id, other_player.id)
    sessions.assign_gm(
        campaign_two.id,
        target_session_other_campaign.id,
        target.id,
    )

    with database.session_scope() as session:
        audit_count = session.scalar(
            select(func.count()).select_from(CampaignAuditEvent)
        )

    deactivated = UserService(database).deactivate(target.id)

    assert deactivated.is_active is False
    target_session_one_after = sessions.get(campaign_one.id, target_session_one.id)
    assert target_session_one_after.status == CampaignSessionStatus.ACTIVE
    assert (
        target_session_one_after.started_at
        == started.started_at.replace(tzinfo=None)
    )
    assert target_session_one_after.gm_user_id is None
    assert sessions.get(campaign_one.id, target_session_two.id).gm_user_id is None
    assert (
        sessions.get(campaign_two.id, target_session_other_campaign.id).gm_user_id
        is None
    )
    assert (
        sessions.get(campaign_one.id, other_player_session.id).gm_user_id
        == other_player.id
    )

    with database.session_scope() as session:
        target_links = [
            (link.is_active, link.ended_at)
            for link in session.scalars(
                select(CampaignParticipant).where(
                    CampaignParticipant.user_id == target.id
                )
            )
        ]
        other_link = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign_one.id,
                CampaignParticipant.user_id == other_player.id,
            )
        )
        other_link_is_active = other_link.is_active
        campaign_exists = (
            session.get(Campaign, campaign_one.id) is not None
            and session.get(Campaign, campaign_two.id) is not None
        )
        session_ids = {
            target_session_one.id,
            target_session_two.id,
            other_player_session.id,
            target_session_other_campaign.id,
        }
        existing_session_ids = set(
            session.scalars(
                select(CampaignSession.id).where(
                    CampaignSession.id.in_(session_ids)
                )
            )
        )
        final_audit_count = session.scalar(
            select(func.count()).select_from(CampaignAuditEvent)
        )

    assert len(target_links) == 2
    assert all(
        not is_active and ended_at is not None
        for is_active, ended_at in target_links
    )
    assert other_link_is_active is True
    assert campaign_exists is True
    assert existing_session_ids == session_ids
    assert final_audit_count == audit_count


def test_deactivating_player_without_gm_closes_only_their_membership(database):
    owner = create_user(database, "owner")
    player = create_user(database, "player")
    other_player = create_user(database, "otherplayer")
    campaign = create_campaign(database, owner, "Membership Campaign")
    add_players(database, campaign.id, player, other_player)
    campaign_session = CampaignSessionService(database).create(campaign.id)

    UserService(database).deactivate(player.id)

    with database.session_scope() as session:
        player_link = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == player.id,
            )
        )
        other_link = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == other_player.id,
            )
        )
        stored_session = session.get(CampaignSession, campaign_session.id)
        player_link_state = (player_link.is_active, player_link.ended_at)
        other_link_is_active = other_link.is_active
        stored_gm_user_id = stored_session.gm_user_id

    assert player_link_state[0] is False
    assert player_link_state[1] is not None
    assert other_link_is_active is True
    assert stored_gm_user_id is None


def test_deactivating_owner_gm_clears_assignment_without_changing_ownership(
    database,
):
    owner = create_user(database, "owner")
    other_owner = create_user(database, "otherowner")
    player = create_user(database, "player")
    owned_campaign = create_campaign(database, owner, "Owned Campaign")
    player_campaign = create_campaign(database, other_owner, "Player Campaign")
    add_players(database, player_campaign.id, owner, player)

    sessions = CampaignSessionService(database)
    owner_session = sessions.create(owned_campaign.id)
    player_campaign_session = sessions.create(player_campaign.id)
    other_gm_session = sessions.create(player_campaign.id)
    sessions.assign_gm(owned_campaign.id, owner_session.id, owner.id)
    sessions.assign_gm(player_campaign.id, player_campaign_session.id, owner.id)
    sessions.assign_gm(player_campaign.id, other_gm_session.id, player.id)

    UserService(database).deactivate(owner.id)

    with database.session_scope() as session:
        stored_owned_campaign = session.get(Campaign, owned_campaign.id)
        owner_link = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == player_campaign.id,
                CampaignParticipant.user_id == owner.id,
            )
        )
        owner_user_id = stored_owned_campaign.owner_user_id
        owner_link_is_active = owner_link.is_active

    assert owner_user_id == owner.id
    assert owner_link_is_active is False
    assert sessions.get(owned_campaign.id, owner_session.id).gm_user_id is None
    assert (
        sessions.get(player_campaign.id, player_campaign_session.id).gm_user_id
        is None
    )
    assert sessions.get(player_campaign.id, other_gm_session.id).gm_user_id == player.id


def test_deactivating_user_without_campaign_links_succeeds(database):
    user = create_user(database, "unlinked")

    result = UserService(database).deactivate(user.id)

    assert result.is_active is False


def test_deactivation_releases_player_slot_and_preserves_invite(database):
    owner = create_user(database, "owner")
    players = [create_user(database, f"seat{index}") for index in range(5)]
    campaign = create_campaign(database, owner, "Full Campaign")
    add_players(database, campaign.id, *players[:4])
    invites = InviteService(database)
    invite = invites.create_campaign_invite(campaign.id, owner.id)
    campaign_session = CampaignSessionService(database).create(campaign.id)
    CampaignSessionService(database).assign_gm(
        campaign.id,
        campaign_session.id,
        players[0].id,
    )

    UserService(database).deactivate(players[0].id)
    accepted = invites.accept_campaign_invite_for_user(
        campaign.id,
        players[4].id,
        AcceptCampaignInviteToken(token=invite.token),
    )

    assert accepted.user_id == players[4].id
    assert active_player_count(database, campaign.id) == 4
    with database.session_scope() as session:
        deactivated_link = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == players[0].id,
            )
        )
        deactivated_link_is_active = deactivated_link.is_active
    assert deactivated_link_is_active is False
    assert (
        CampaignSessionService(database).get(campaign.id, campaign_session.id).gm_user_id
        is None
    )


def test_deactivation_rolls_back_all_changes_when_gm_cleanup_fails(
    database,
    monkeypatch,
):
    owner = create_user(database, "owner")
    player = create_user(database, "player")
    campaign = create_campaign(database, owner, "Rollback Campaign")
    add_players(database, campaign.id, player)
    campaign_session = CampaignSessionService(database).create(campaign.id)
    CampaignSessionService(database).assign_gm(
        campaign.id,
        campaign_session.id,
        player.id,
    )

    def fail_gm_cleanup(self, user_id, updated_at):
        raise RuntimeError("simulated cleanup failure")

    monkeypatch.setattr(
        CampaignSessionRepository,
        "clear_gm_assignments_for_user",
        fail_gm_cleanup,
    )
    with pytest.raises(RuntimeError, match="simulated cleanup failure"):
        UserService(database).deactivate(player.id)

    with database.session_scope() as session:
        stored_user = session.get(User, player.id)
        player_link = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == player.id,
            )
        )
        stored_session = session.get(CampaignSession, campaign_session.id)
        stored_user_is_active = stored_user.is_active
        player_link_state = (player_link.is_active, player_link.ended_at)
        stored_gm_user_id = stored_session.gm_user_id

    assert stored_user_is_active is True
    assert player_link_state == (True, None)
    assert stored_gm_user_id == player.id


def test_deactivating_user_closes_spectator_links_and_reactivation_does_not_restore(
    database,
):
    from datetime import datetime, timedelta, timezone

    owner_one = create_user(database, "specownerone")
    owner_two = create_user(database, "specownertwo")
    owner_three = create_user(database, "specownerthree")
    target = create_user(database, "spectarget")
    other_spectator = create_user(database, "otherspectator")
    campaign_one = create_campaign(database, owner_one, "Spectator One")
    campaign_two = create_campaign(database, owner_two, "Spectator Two")
    campaign_historical = create_campaign(database, owner_three, "Spectator Historical")
    old_ended_at = (datetime.now(timezone.utc) - timedelta(days=2)).replace(tzinfo=None)

    with database.transaction_scope() as session:
        session.add_all(
            [
                CampaignSpectator(
                    campaign_id=campaign_one.id,
                    user_id=target.id,
                    is_active=True,
                ),
                CampaignSpectator(
                    campaign_id=campaign_two.id,
                    user_id=target.id,
                    is_active=True,
                ),
                CampaignSpectator(
                    campaign_id=campaign_historical.id,
                    user_id=target.id,
                    is_active=False,
                    joined_at=old_ended_at - timedelta(days=1),
                    ended_at=old_ended_at,
                ),
                CampaignSpectator(
                    campaign_id=campaign_one.id,
                    user_id=other_spectator.id,
                    is_active=True,
                ),
            ]
        )

    UserService(database).deactivate(target.id)

    with database.session_scope() as session:
        active_target_links = list(
            session.scalars(
                select(CampaignSpectator).where(
                    CampaignSpectator.user_id == target.id,
                    CampaignSpectator.campaign_id.in_(
                        [campaign_one.id, campaign_two.id]
                    ),
                )
            )
        )
        historical_link = session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign_historical.id,
                CampaignSpectator.user_id == target.id,
            )
        )
        other_link = session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign_one.id,
                CampaignSpectator.user_id == other_spectator.id,
            )
        )
        closed_states = [(link.is_active, link.ended_at) for link in active_target_links]
        historical_state = (historical_link.is_active, historical_link.ended_at)
        other_active = other_link.is_active

    assert len(closed_states) == 2
    assert all(
        is_active is False and ended_at is not None
        for is_active, ended_at in closed_states
    )
    assert historical_state == (False, old_ended_at)
    assert other_active is True

    reactivated = UserService(database).reactivate(target.id)
    assert reactivated.is_active is True
    assert (
        AuthorizationService(database).resolve(target.id, campaign_one.id).roles
        == frozenset()
    )
    assert CampaignService(database).list_accessible(target.id) == []
    with database.session_scope() as session:
        persisted = [
            link.is_active
            for link in session.scalars(
                select(CampaignSpectator).where(CampaignSpectator.user_id == target.id)
            )
        ]
    assert persisted == [False, False, False]


def test_deactivation_rolls_back_spectator_closure_when_cleanup_fails(
    database,
    monkeypatch,
):
    owner = create_user(database, "rollbackspecowner")
    spectator = create_user(database, "rollbackspec")
    campaign = create_campaign(database, owner, "Rollback Spectator Campaign")
    with database.transaction_scope() as session:
        session.add(
            CampaignSpectator(
                campaign_id=campaign.id,
                user_id=spectator.id,
                is_active=True,
            )
        )

    def fail_gm_cleanup(self, user_id, updated_at):
        raise RuntimeError("simulated spectator rollback failure")

    monkeypatch.setattr(
        CampaignSessionRepository,
        "clear_gm_assignments_for_user",
        fail_gm_cleanup,
    )
    with pytest.raises(RuntimeError, match="simulated spectator rollback failure"):
        UserService(database).deactivate(spectator.id)

    with database.session_scope() as session:
        stored_user = session.get(User, spectator.id)
        spectator_link = session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign.id,
                CampaignSpectator.user_id == spectator.id,
            )
        )
        stored_user_is_active = stored_user.is_active
        spectator_state = (spectator_link.is_active, spectator_link.ended_at)

    assert stored_user_is_active is True
    assert spectator_state == (True, None)
