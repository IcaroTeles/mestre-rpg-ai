from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.auth_engine.auth_service import AuthService
from app.core.campaign_engine.campaign_service import (
    CampaignService,
)
from app.core.campaign_engine.campaign_types import (
    CampaignDuration,
    CampaignFrequency,
    CampaignStatus,
)
from app.core.database import DatabaseManager
from app.core.database_models import (
    CampaignAuditEvent,
    CampaignParticipant,
    User,
    UserInvite,
)
from app.core.invite_engine.invite_schemas import (
    AcceptCampaignInviteToken,
    AcceptInviteRequest,
    CampaignInviteState,
)
from app.core.invite_engine.invite_service import (
    InviteCampaignFullError,
    InviteCampaignUnavailableError,
    InviteInvalidError,
    InviteService,
    InviteUnauthorizedError,
)
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService
from app.main import app


ORIGIN = "http://127.0.0.1:8000"


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "campaign_participants.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    manager = DatabaseManager(f"sqlite:///{database_path.as_posix()}")
    yield manager
    manager.dispose()


@pytest.fixture
def app_database(monkeypatch, database):
    monkeypatch.setattr(app.state, "database", database)
    monkeypatch.setattr(
        app.state,
        "settings",
        SimpleNamespace(
            environment="test",
            campaign_max_total=None,
            invite_validity_hours=48,
            get_trusted_origins=lambda: (ORIGIN,),
        ),
    )
    return database


@pytest.fixture
def owner(database):
    return create_user(database, "owner")


def create_user(database, username):
    return UserService(database).create(
        UserCreate(
            username=username,
            email=f"{username}@example.com",
            display_name=username.title(),
        )
    )


def create_campaign(database, owner):
    return CampaignService(database).create(
        owner.id,
        {
            "name": "A Jornada",
            "duration_category": CampaignDuration.MEDIUM,
            "frequency": CampaignFrequency.WEEKLY,
        },
    )


def accept_as_new_user(invites, token, username):
    return invites.accept_invite(
        AcceptInviteRequest(
            token=token,
            username=username,
            email=f"{username}@example.com",
            display_name=username.title(),
            password="SenhaSegura123",
        )
    )


def login(client, username):
    response = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN},
        json={
            "username_or_email": username,
            "password": "SenhaSegura123",
        },
    )
    assert response.status_code == 200
    return {
        "Origin": ORIGIN,
        "X-CSRF-Token": response.json()["csrf_token"],
    }


def test_campaign_invite_acceptance_links_player_and_audits(database, owner):
    campaign = create_campaign(database, owner)
    invites = InviteService(database)
    created = invites.create_campaign_invite(campaign.id, owner.id)

    user, _, _ = accept_as_new_user(invites, created.token, "newplayer")

    with database.session_scope() as session:
        participant = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == user.id,
            )
        )
        participant_active = participant.is_active if participant is not None else False
        invite = session.get(UserInvite, created.invite.id)
        used_by_user_id = invite.used_by_user_id
        actions = list(
            session.scalars(
                select(CampaignAuditEvent.action)
                .where(CampaignAuditEvent.campaign_id == campaign.id)
                .order_by(CampaignAuditEvent.created_at, CampaignAuditEvent.id)
            )
        )

    assert participant is not None
    assert participant_active is True
    assert used_by_user_id == user.id
    assert actions == ["created", "invite_created", "invite_accepted"]


def test_campaign_invites_are_owner_scoped_and_report_state(database, owner):
    campaign = create_campaign(database, owner)
    other_owner = create_user(database, "otherowner")
    other_campaign = create_campaign(database, other_owner)
    invites = InviteService(database)
    created = invites.create_campaign_invite(campaign.id, owner.id)
    other_created = invites.create_campaign_invite(other_campaign.id, other_owner.id)

    assert invites.list_campaign_invites(campaign.id, owner.id)[0].state == (
        CampaignInviteState.PENDING
    )
    with pytest.raises(InviteUnauthorizedError):
        invites.list_campaign_invites(campaign.id, other_owner.id)
    with pytest.raises(InviteInvalidError):
        invites.revoke_campaign_invite(campaign.id, other_created.invite.id, owner.id)

    revoked = invites.revoke_campaign_invite(
        campaign.id,
        created.invite.id,
        owner.id,
    )
    assert revoked.state == CampaignInviteState.REVOKED

    expired = invites.create_campaign_invite(campaign.id, owner.id)
    with database.transaction_scope() as session:
        invite = session.get(UserInvite, expired.invite.id)
        invite.expires_at = (
            datetime.now(timezone.utc) - timedelta(minutes=1)
        ).replace(tzinfo=None)
    states = {
        invite.id: invite.state
        for invite in invites.list_campaign_invites(campaign.id, owner.id)
    }
    assert states[expired.invite.id] == CampaignInviteState.EXPIRED


@pytest.mark.parametrize(
    ("target_status", "allowed"),
    [
        (CampaignStatus.PREPARATION, True),
        (CampaignStatus.ACTIVE, True),
        (CampaignStatus.PAUSED, False),
        (CampaignStatus.ENDED, False),
    ],
)
def test_campaign_state_controls_invite_acceptance(
    database,
    owner,
    target_status,
    allowed,
):
    campaign = create_campaign(database, owner)
    campaign_service = CampaignService(database)
    if target_status == CampaignStatus.ACTIVE:
        campaign_service.transition(owner.id, campaign.id, "start")
    elif target_status == CampaignStatus.PAUSED:
        campaign_service.transition(owner.id, campaign.id, "start")
        campaign_service.transition(owner.id, campaign.id, "pause")
    elif target_status == CampaignStatus.ENDED:
        campaign_service.transition(owner.id, campaign.id, "end")

    player = create_user(database, f"player{target_status.value.lower()}")
    invites = InviteService(database)
    created = invites.create_campaign_invite(campaign.id, owner.id)
    request = AcceptCampaignInviteToken(token=created.token)

    if allowed:
        participant = invites.accept_campaign_invite_for_user(
            campaign.id,
            player.id,
            request,
        )
        assert participant.user_id == player.id
    else:
        with pytest.raises(InviteCampaignUnavailableError):
            invites.accept_campaign_invite_for_user(
                campaign.id,
                player.id,
                request,
            )

    with database.session_scope() as session:
        invite = session.get(UserInvite, created.invite.id)
        assert (invite.used_at is not None) is allowed


def test_player_limit_is_atomic_and_failed_invite_remains_unused(database, owner):
    campaign = create_campaign(database, owner)
    invites = InviteService(database)
    players = [create_user(database, f"seat{i}") for i in range(5)]
    created = [
        invites.create_campaign_invite(campaign.id, owner.id)
        for _ in players
    ]

    for player, invite in zip(players[:4], created[:4]):
        invites.accept_campaign_invite_for_user(
            campaign.id,
            player.id,
            AcceptCampaignInviteToken(token=invite.token),
        )

    with pytest.raises(InviteCampaignFullError):
        invites.accept_campaign_invite_for_user(
            campaign.id,
            players[4].id,
            AcceptCampaignInviteToken(token=created[4].token),
        )

    with database.session_scope() as session:
        active_players = session.scalar(
            select(func.count()).select_from(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.is_active.is_(True),
            )
        )
        unused_invite = session.get(UserInvite, created[4].invite.id)
        assert active_players == 4
        assert unused_invite.used_at is None


def test_concurrent_campaign_invite_acceptance_never_exceeds_four_players(
    database,
    owner,
):
    campaign = create_campaign(database, owner)
    invites = InviteService(database)
    created = [invites.create_campaign_invite(campaign.id, owner.id) for _ in range(5)]
    barrier = Barrier(len(created))

    def accept(index):
        barrier.wait(timeout=10)
        service = InviteService(database)
        try:
            accept_as_new_user(
                service,
                created[index].token,
                f"race{index}",
            )
            return "accepted"
        except InviteCampaignFullError:
            return "full"

    with ThreadPoolExecutor(max_workers=len(created)) as executor:
        results = list(executor.map(accept, range(len(created))))

    assert results.count("accepted") == 4
    assert results.count("full") == 1
    with database.session_scope() as session:
        assert session.scalar(
            select(func.count()).select_from(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.is_active.is_(True),
            )
        ) == 4
        assert session.scalar(
            select(func.count()).select_from(UserInvite).where(
                UserInvite.campaign_id == campaign.id,
                UserInvite.used_at.is_not(None),
            )
        ) == 4
        assert session.scalar(select(func.count()).select_from(User)) == 5


def test_owner_cannot_join_as_player_through_campaign_invite(database, owner):
    campaign = create_campaign(database, owner)
    invites = InviteService(database)
    created = invites.create_campaign_invite(campaign.id, owner.id)

    with pytest.raises(InviteUnauthorizedError):
        invites.accept_campaign_invite_for_user(
            campaign.id,
            owner.id,
            AcceptCampaignInviteToken(token=created.token),
        )

    with database.session_scope() as session:
        assert session.scalar(
            select(func.count()).select_from(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id
            )
        ) == 0
        assert session.get(UserInvite, created.invite.id).used_at is None


def test_campaign_reads_and_invite_management_are_isolated_by_membership(
    app_database,
    owner,
):
    database = app_database
    campaign = create_campaign(database, owner)
    player = create_user(database, "player")
    outsider = create_user(database, "outsider")
    admin = create_user(database, "admin")
    other_owner = create_user(database, "otherowner")
    other_campaign = create_campaign(database, other_owner)
    auth = AuthService(database)
    for user in (owner, player, outsider, admin, other_owner):
        auth.set_password(user.id, "SenhaSegura123")
    with database.transaction_scope() as session:
        session.get(User, admin.id).is_admin = True

    with TestClient(app) as client:
        owner_headers = login(client, "owner")
        assert client.get(
            f"/api/campaigns/{other_campaign.id}",
            headers=owner_headers,
        ).status_code == 403
        no_csrf = client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers={"Origin": ORIGIN},
        )
        assert no_csrf.status_code == 403
        untrusted_origin = client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers={**owner_headers, "Origin": "https://attacker.example"},
        )
        assert untrusted_origin.status_code == 403
        with database.session_scope() as session:
            assert session.scalar(
                select(func.count()).select_from(UserInvite).where(
                    UserInvite.campaign_id == campaign.id
                )
            ) == 0

        admin_headers = login(client, "admin")
        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=admin_headers,
        ).status_code == 403
        assert client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers=admin_headers,
        ).status_code == 403
        with database.session_scope() as session:
            assert session.scalar(
                select(func.count()).select_from(UserInvite).where(
                    UserInvite.campaign_id == campaign.id
                )
            ) == 0

        owner_headers = login(client, "owner")
        created = client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers=owner_headers,
        )
        assert created.status_code == 201
        token = created.json()["token"]

        player_headers = login(client, "player")
        accepted = client.post(
            f"/api/campaigns/{campaign.id}/invites/accept",
            headers=player_headers,
            json={"token": token},
        )
        assert accepted.status_code == 200
        assert accepted.json()["user_id"] == str(player.id)

        player_headers = login(client, "player")
        assert client.get(
            f"/api/campaigns/{other_campaign.id}",
            headers=player_headers,
        ).status_code == 403
        assert client.post(
            f"/api/campaigns/{campaign.id}/start",
            headers=player_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{campaign.id}/audit",
            headers=player_headers,
        ).status_code == 403

        owner_headers = login(client, "owner")
        started = client.post(
            f"/api/campaigns/{campaign.id}/start",
            headers=owner_headers,
        )
        assert started.status_code == 200
        assert client.delete(
            f"/api/campaigns/{campaign.id}/participants/me",
            headers=owner_headers,
        ).status_code == 403

        player_headers = login(client, "player")
        campaign_read = client.get(
            f"/api/campaigns/{campaign.id}",
            headers=player_headers,
        )
        members_read = client.get(
            f"/api/campaigns/{campaign.id}/participants",
            headers=player_headers,
        )
        assert campaign_read.status_code == 200
        assert [member["user_id"] for member in members_read.json()] == [
            str(player.id)
        ]
        assert client.get(
            f"/api/campaigns/{campaign.id}/invites",
            headers=player_headers,
        ).status_code == 403

        outsider_headers = login(client, "outsider")
        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=outsider_headers,
        ).status_code == 403
        assert (
            client.get(
                f"/api/campaigns/{campaign.id}/participants",
                headers=outsider_headers,
            ).status_code == 403
        )
        assert client.get(
            f"/api/campaigns/{campaign.id}/invites",
            headers=outsider_headers,
        ).status_code == 403
        assert client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers=outsider_headers,
        ).status_code == 403

        owner_headers = login(client, "owner")
        assert client.get(
            f"/api/campaigns/{campaign.id}/audit",
            headers=owner_headers,
        ).status_code == 200
        invite_list = client.get(
            f"/api/campaigns/{campaign.id}/invites",
            headers=owner_headers,
        )
        assert invite_list.status_code == 200
        assert invite_list.json()[0]["state"] == "accepted"

        second_invite = client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers=owner_headers,
        )
        assert second_invite.status_code == 201
        second_invite_id = second_invite.json()["invite"]["id"]
        revoked = client.delete(
            f"/api/campaigns/{campaign.id}/invites/{second_invite_id}",
            headers=owner_headers,
        )
        assert revoked.status_code == 200
        assert revoked.json()["state"] == "revoked"

        removed = client.delete(
            f"/api/campaigns/{campaign.id}/participants/{player.id}",
            headers=owner_headers,
        )
        assert removed.status_code == 204
        login(client, "player")
        assert client.get(f"/api/campaigns/{campaign.id}").status_code == 403

    with database.session_scope() as session:
        actions = set(
            session.scalars(
                select(CampaignAuditEvent.action).where(
                    CampaignAuditEvent.campaign_id == campaign.id
                )
            )
        )
    assert {
        "invite_created",
        "invite_accepted",
        "invite_revoked",
        "participant_removed",
    }.issubset(actions)


def test_player_can_leave_and_campaign_access_is_removed(app_database, owner):
    database = app_database
    campaign = create_campaign(database, owner)
    player = create_user(database, "leaver")
    AuthService(database).set_password(player.id, "SenhaSegura123")
    invites = InviteService(database)
    created = invites.create_campaign_invite(campaign.id, owner.id)
    invites.accept_campaign_invite_for_user(
        campaign.id,
        player.id,
        AcceptCampaignInviteToken(token=created.token),
    )

    with TestClient(app) as client:
        player_headers = login(client, "leaver")
        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=player_headers,
        ).status_code == 200
        left = client.delete(
            f"/api/campaigns/{campaign.id}/participants/me",
            headers=player_headers,
        )
        assert left.status_code == 204
        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=player_headers,
        ).status_code == 403

    with database.session_scope() as session:
        participant = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == player.id,
            )
        )
        assert participant.is_active is False
        assert session.scalar(
            select(CampaignAuditEvent.action).where(
                CampaignAuditEvent.campaign_id == campaign.id,
                CampaignAuditEvent.actor_user_id == player.id,
                CampaignAuditEvent.action == "participant_left",
            )
        ) == "participant_left"
