from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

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
    CampaignSpectator,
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
from app.core.session_engine.session_service import CampaignSessionService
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


def test_spectator_has_campaign_and_session_read_only_access(app_database, owner):
    database = app_database
    campaign = create_campaign(database, owner)
    other_owner = create_user(database, "otherowner")
    other_campaign = create_campaign(database, other_owner)
    spectator = create_user(database, "reader")
    AuthService(database).set_password(spectator.id, "SenhaSegura123")
    with database.transaction_scope() as session:
        session.add(
            CampaignSpectator(
                campaign_id=campaign.id,
                user_id=spectator.id,
                is_active=True,
            )
        )
    campaign_session = CampaignSessionService(database).create(campaign.id)

    with TestClient(app) as client:
        headers = login(client, "reader")
        listed = client.get("/api/campaigns", headers=headers)
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()] == [str(campaign.id)]

        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=headers,
        ).status_code == 200
        assert client.get(
            f"/api/campaigns/{campaign.id}/participants",
            headers=headers,
        ).status_code == 200
        assert client.get(
            f"/api/campaigns/{other_campaign.id}",
            headers=headers,
        ).status_code == 403
        sessions_url = f"/api/campaigns/{campaign.id}/sessions"
        assert client.get(sessions_url, headers=headers).status_code == 200
        assert client.get(
            f"{sessions_url}/{campaign_session.id}",
            headers=headers,
        ).status_code == 200
        assert client.get(
            f"{sessions_url}/{campaign_session.id}/gm",
            headers=headers,
        ).status_code == 200

        assert client.patch(
            f"/api/campaigns/{campaign.id}",
            headers=headers,
            json={"name": "Changed by spectator"},
        ).status_code == 403
        assert client.patch(
            f"{sessions_url}/{campaign_session.id}/status",
            headers=headers,
            json={"status": "ACTIVE"},
        ).status_code == 403
        assert client.post(
            f"{sessions_url}",
            headers=headers,
        ).status_code == 403
        assert client.post(
            f"/api/campaigns/{campaign.id}/start",
            headers=headers,
        ).status_code == 403

        with database.transaction_scope() as session:
            link = session.scalar(
                select(CampaignSpectator).where(
                    CampaignSpectator.campaign_id == campaign.id,
                    CampaignSpectator.user_id == spectator.id,
                )
            )
            link.is_active = False

        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=headers,
        ).status_code == 403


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


def test_spectator_http_read_only_write_blocks_isolation_and_deactivation(
    app_database,
    owner,
):
    database = app_database
    campaign = create_campaign(database, owner)
    other_owner = create_user(database, "otherowner")
    other_campaign = create_campaign(database, other_owner)
    player = create_user(database, "activeplayer")
    other_player = create_user(database, "otherplayer")
    spectator = create_user(database, "activespectator")
    deactivated_spectator = create_user(database, "deactivatedspec")
    admin = create_user(database, "httpadmin")

    auth = AuthService(database)
    for user in (
        owner,
        other_owner,
        player,
        other_player,
        spectator,
        deactivated_spectator,
        admin,
    ):
        auth.set_password(user.id, "SenhaSegura123")

    with database.transaction_scope() as session:
        session.get(User, admin.id).is_admin = True
        session.add_all(
            [
                CampaignParticipant(
                    campaign_id=campaign.id,
                    user_id=player.id,
                    is_active=True,
                ),
                CampaignParticipant(
                    campaign_id=other_campaign.id,
                    user_id=other_player.id,
                    is_active=True,
                ),
                CampaignSpectator(
                    campaign_id=campaign.id,
                    user_id=spectator.id,
                    is_active=True,
                ),
                CampaignSpectator(
                    campaign_id=campaign.id,
                    user_id=deactivated_spectator.id,
                    is_active=True,
                ),
            ]
        )

    sessions = CampaignSessionService(database)
    campaign_session = sessions.create(campaign.id)
    sessions.assign_gm(campaign.id, campaign_session.id, player.id)
    other_session = sessions.create(other_campaign.id)
    sessions.assign_gm(other_campaign.id, other_session.id, other_player.id)
    pending_invite = InviteService(database).create_campaign_invite(campaign.id, owner.id)

    with TestClient(app) as client:
        for actor in ("owner", "activeplayer", "activespectator"):
            headers = login(client, actor)
            listed = client.get("/api/campaigns", headers=headers)
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()] == [str(campaign.id)]
            assert client.get(
                f"/api/campaigns/{campaign.id}",
                headers=headers,
            ).status_code == 200
            participants_resp = client.get(
                f"/api/campaigns/{campaign.id}/participants",
                headers=headers,
            )
            assert participants_resp.status_code == 200
            assert [item["user_id"] for item in participants_resp.json()] == [
                str(player.id)
            ]
            assert client.get(
                f"/api/campaigns/{campaign.id}/sessions",
                headers=headers,
            ).status_code == 200
            assert client.get(
                f"/api/campaigns/{campaign.id}/sessions/{campaign_session.id}",
                headers=headers,
            ).status_code == 200
            gm_resp = client.get(
                f"/api/campaigns/{campaign.id}/sessions/{campaign_session.id}/gm",
                headers=headers,
            )
            assert gm_resp.status_code == 200
            assert gm_resp.json()["user_id"] == str(player.id)

        spectator_headers = login(client, "activespectator")
        # Bloqueio de auditoria, convites e escrita na campanha autorizada
        assert client.get(
            f"/api/campaigns/{campaign.id}/audit",
            headers=spectator_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{campaign.id}/invites",
            headers=spectator_headers,
        ).status_code == 403
        assert client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers=spectator_headers,
        ).status_code == 403
        assert client.delete(
            f"/api/campaigns/{campaign.id}/invites/{pending_invite.invite.id}",
            headers=spectator_headers,
        ).status_code == 403
        assert client.delete(
            f"/api/campaigns/{campaign.id}/participants/me",
            headers=spectator_headers,
        ).status_code == 403
        assert client.delete(
            f"/api/campaigns/{campaign.id}/participants/{player.id}",
            headers=spectator_headers,
        ).status_code == 403
        assert client.patch(
            f"/api/campaigns/{campaign.id}",
            headers=spectator_headers,
            json={"name": "Alterado por espectador"},
        ).status_code == 403
        for lifecycle_action in ("start", "pause", "resume", "end", "reopen"):
            assert client.post(
                f"/api/campaigns/{campaign.id}/{lifecycle_action}",
                headers=spectator_headers,
            ).status_code == 403
        assert client.post(
            f"/api/campaigns/{campaign.id}/sessions",
            headers=spectator_headers,
        ).status_code == 403
        assert client.patch(
            f"/api/campaigns/{campaign.id}/sessions/{campaign_session.id}/status",
            headers=spectator_headers,
            json={"status": "ACTIVE"},
        ).status_code == 403
        assert client.put(
            f"/api/campaigns/{campaign.id}/sessions/{campaign_session.id}/gm",
            headers=spectator_headers,
            json={"user_id": str(spectator.id)},
        ).status_code == 403
        assert client.delete(
            f"/api/campaigns/{campaign.id}/sessions/{campaign_session.id}/gm",
            headers=spectator_headers,
        ).status_code == 403

        # Isolamento entre campanhas para o espectador
        assert client.get(
            f"/api/campaigns/{other_campaign.id}",
            headers=spectator_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{other_campaign.id}/participants",
            headers=spectator_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{other_campaign.id}/sessions",
            headers=spectator_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{other_campaign.id}/sessions/{other_session.id}",
            headers=spectator_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{other_campaign.id}/sessions/{other_session.id}/gm",
            headers=spectator_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{campaign.id}/sessions/{other_session.id}",
            headers=spectator_headers,
        ).status_code == 404
        assert client.get(
            f"/api/campaigns/{campaign.id}/sessions/{other_session.id}/gm",
            headers=spectator_headers,
        ).status_code == 404

        # ADM sem vinculo nao recebe acesso implicito as rotas de campanha
        admin_headers = login(client, "httpadmin")
        assert client.get("/api/campaigns", headers=admin_headers).json() == []
        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=admin_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{campaign.id}/participants",
            headers=admin_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{campaign.id}/sessions",
            headers=admin_headers,
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{campaign.id}/audit",
            headers=admin_headers,
        ).status_code == 403
        assert client.post(
            f"/api/campaigns/{campaign.id}/start",
            headers=admin_headers,
        ).status_code == 403
        assert client.post(
            f"/api/campaigns/{campaign.id}/sessions",
            headers=admin_headers,
        ).status_code == 403

        # Usuario desativado com historico de espectador perde acesso e nao recupera na reativacao
        deactivated_headers = login(client, "deactivatedspec")
        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=deactivated_headers,
        ).status_code == 200

        UserService(database).deactivate(deactivated_spectator.id)
        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=deactivated_headers,
        ).status_code == 401
        assert client.get(
            f"/api/campaigns/{campaign.id}/participants",
            headers=deactivated_headers,
        ).status_code == 401
        assert client.get(
            f"/api/campaigns/{campaign.id}/sessions",
            headers=deactivated_headers,
        ).status_code == 401
        assert client.get("/api/auth/me").status_code == 401
        assert client.post(
            "/api/auth/login",
            headers={"Origin": ORIGIN},
            json={
                "username_or_email": "deactivatedspec",
                "password": "SenhaSegura123",
            },
        ).status_code == 401

        UserService(database).reactivate(deactivated_spectator.id)
        reactivated_headers = login(client, "deactivatedspec")
        assert client.get("/api/campaigns", headers=reactivated_headers).json() == []
        assert client.get(
            f"/api/campaigns/{campaign.id}",
            headers=reactivated_headers,
        ).status_code == 403


def test_http_spectator_invite_cannot_be_accepted_through_player_endpoints(
    app_database,
    owner,
):
    database = app_database
    campaign = create_campaign(database, owner)
    recipient = create_user(database, "specrecipient")
    player_user = create_user(database, "existingplayer")
    AuthService(database).set_password(owner.id, "SenhaSegura123")
    AuthService(database).set_password(recipient.id, "SenhaSegura123")
    AuthService(database).set_password(player_user.id, "SenhaSegura123")

    invites = InviteService(database)
    spectator_invite = invites.create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )

    with TestClient(app) as client:
        public_attempt = client.post(
            "/api/invites/accept",
            headers={"Origin": ORIGIN},
            json={
                "token": spectator_invite.token,
                "username": "tentativaspec",
                "email": "tentativaspec@example.com",
                "display_name": "Tentativa Spec",
                "password": "SenhaSegura123",
            },
        )
        assert public_attempt.status_code == 400

        recipient_headers = login(client, "specrecipient")
        campaign_accept_attempt = client.post(
            f"/api/campaigns/{campaign.id}/invites/accept",
            headers=recipient_headers,
            json={"token": spectator_invite.token},
        )
        assert campaign_accept_attempt.status_code == 404

        # Fluxos HTTP normais de convite Player continuam funcionando
        owner_headers = login(client, "owner")
        created_player_invite = client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers=owner_headers,
        )
        assert created_player_invite.status_code == 201
        player_token = created_player_invite.json()["token"]

        player_headers = login(client, "existingplayer")
        accepted_existing = client.post(
            f"/api/campaigns/{campaign.id}/invites/accept",
            headers=player_headers,
            json={"token": player_token},
        )
        assert accepted_existing.status_code == 200
        assert accepted_existing.json()["user_id"] == str(player_user.id)

        owner_headers = login(client, "owner")
        created_new_user_invite = client.post(
            f"/api/campaigns/{campaign.id}/invites",
            headers=owner_headers,
        )
        assert created_new_user_invite.status_code == 201
        accepted_new_user = client.post(
            "/api/invites/accept",
            headers={"Origin": ORIGIN},
            json={
                "token": created_new_user_invite.json()["token"],
                "username": "novojogadorhttp",
                "email": "novojogadorhttp@example.com",
                "display_name": "Novo Jogador HTTP",
                "password": "SenhaSegura123",
            },
        )
        assert accepted_new_user.status_code == 200
        assert accepted_new_user.json()["user"]["username"] == "novojogadorhttp"

    with database.session_scope() as session:
        stored_spec_invite = session.get(UserInvite, spectator_invite.invite.id)
        assert stored_spec_invite.used_at is None
        assert session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign.id,
                CampaignSpectator.user_id == recipient.id,
            )
        ) is None
        assert session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == recipient.id,
            )
        ) is None


def test_http_create_spectator_invite_requires_owner_and_csrf(app_database, owner):
    database = app_database
    campaign = create_campaign(database, owner)
    recipient = create_user(database, "httprecipient")
    outsider = create_user(database, "httpoutsider")
    auth = AuthService(database)
    auth.set_password(owner.id, "SenhaSegura123")
    auth.set_password(outsider.id, "SenhaSegura123")

    url = f"/api/campaigns/{campaign.id}/spectator-invites"
    payload = {"email": recipient.email}
    with TestClient(app) as client:
        assert (
            client.post(
                url,
                headers={"Origin": ORIGIN},
                json=payload,
            ).status_code
            == 401
        )

        outsider_headers = login(client, "httpoutsider")
        assert client.post(
            url,
            headers=outsider_headers,
            json=payload,
        ).status_code == 403

        owner_headers = login(client, "owner")
        without_csrf = {
            key: value
            for key, value in owner_headers.items()
            if key != "X-CSRF-Token"
        }
        assert client.post(
            url,
            headers=without_csrf,
            json=payload,
        ).status_code == 403

        response = client.post(url, headers=owner_headers, json=payload)

    assert response.status_code == 201
    body = response.json()
    assert body["invite"]["purpose"] == "spectator"
    assert body["invite"]["recipient_user_id"] == str(recipient.id)
    assert body["token"]


def test_http_revoke_spectator_invite_uses_generic_route_and_audits(
    app_database,
    owner,
):
    database = app_database
    campaign = create_campaign(database, owner)
    other_owner = create_user(database, "revokehttpotherowner")
    other_campaign = create_campaign(database, other_owner)
    recipient = create_user(database, "revokablehttprecipient")
    used_recipient = create_user(database, "usedhttprecipient")
    auth = AuthService(database)
    auth.set_password(owner.id, "SenhaSegura123")
    auth.set_password(other_owner.id, "SenhaSegura123")

    invites = InviteService(database)
    revokable = invites.create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )
    used = invites.create_spectator_invite(
        campaign.id,
        owner.id,
        used_recipient.email,
    )
    invites.accept_spectator_invite_for_user(
        campaign.id,
        used_recipient.id,
        AcceptCampaignInviteToken(token=used.token),
    )

    with TestClient(app) as client:
        owner_headers = login(client, "owner")
        other_owner_headers = login(client, "revokehttpotherowner")
        url = f"/api/campaigns/{campaign.id}/invites/{revokable.invite.id}"

        without_csrf = {
            key: value
            for key, value in owner_headers.items()
            if key != "X-CSRF-Token"
        }
        assert client.delete(url, headers=without_csrf).status_code == 403
        assert client.delete(
            url,
            headers=other_owner_headers,
        ).status_code == 403
        assert client.delete(
            f"/api/campaigns/{other_campaign.id}/invites/{revokable.invite.id}",
            headers=login(client, "revokehttpotherowner"),
        ).status_code == 404
        owner_headers = login(client, "owner")
        assert client.delete(
            f"/api/campaigns/{campaign.id}/invites/{uuid4()}",
            headers=owner_headers,
        ).status_code == 404
        assert client.delete(
            f"/api/campaigns/{campaign.id}/invites/{used.invite.id}",
            headers=owner_headers,
        ).status_code == 409

        response = client.delete(url, headers=owner_headers)

    assert response.status_code == 200
    assert response.json()["purpose"] == "spectator"
    assert response.json()["state"] == "revoked"
    with database.session_scope() as session:
        event = session.scalar(
            select(CampaignAuditEvent).where(
                CampaignAuditEvent.campaign_id == campaign.id,
                CampaignAuditEvent.action == "invite_revoked",
            )
        )
        assert event.details == {
            "invite_id": str(revokable.invite.id),
            "purpose": "spectator",
            "recipient_user_id": str(recipient.id),
        }


def test_http_accept_spectator_invite_enforces_recipient_csrf_and_state(
    app_database,
    owner,
):
    database = app_database
    campaign = create_campaign(database, owner)
    ended_campaign = create_campaign(database, owner)
    recipient = create_user(database, "accepthttprecipient")
    wrong_user = create_user(database, "accepthttpwronguser")
    player_user = create_user(database, "accepthttpplayer")
    ended_recipient = create_user(database, "accepthttpended")
    expired_recipient = create_user(database, "accepthttpexpired")
    revoked_recipient = create_user(database, "accepthttprevoked")

    auth = AuthService(database)
    for user in (
        owner,
        recipient,
        wrong_user,
        player_user,
        ended_recipient,
        expired_recipient,
        revoked_recipient,
    ):
        auth.set_password(user.id, "SenhaSegura123")

    invites = InviteService(database)
    valid = invites.create_spectator_invite(
        campaign.id,
        owner.id,
        recipient.email,
    )
    ended = invites.create_spectator_invite(
        ended_campaign.id,
        owner.id,
        ended_recipient.email,
    )
    expired = invites.create_spectator_invite(
        campaign.id,
        owner.id,
        expired_recipient.email,
    )
    revoked = invites.create_spectator_invite(
        campaign.id,
        owner.id,
        revoked_recipient.email,
    )
    player_invite = invites.create_campaign_invite(campaign.id, owner.id)
    with database.transaction_scope() as session:
        session.get(UserInvite, expired.invite.id).expires_at = (
            datetime.now(timezone.utc) - timedelta(minutes=1)
        )
    invites.revoke_campaign_invite(campaign.id, revoked.invite.id, owner.id)
    CampaignService(database).transition(owner.id, ended_campaign.id, "end")

    with TestClient(app) as client:
        valid_url = f"/api/campaigns/{campaign.id}/spectator-invites/accept"
        valid_payload = {"token": valid.token}
        assert client.post(
            valid_url,
            headers={"Origin": ORIGIN},
            json=valid_payload,
        ).status_code == 401

        wrong_headers = login(client, "accepthttpwronguser")
        assert client.post(
            valid_url,
            headers=wrong_headers,
            json=valid_payload,
        ).status_code == 403

        recipient_headers = login(client, "accepthttprecipient")
        without_csrf = {
            key: value
            for key, value in recipient_headers.items()
            if key != "X-CSRF-Token"
        }
        assert client.post(
            valid_url,
            headers=without_csrf,
            json=valid_payload,
        ).status_code == 403

        accepted = client.post(
            valid_url,
            headers=recipient_headers,
            json=valid_payload,
        )
        assert accepted.status_code == 200
        assert accepted.json()["user_id"] == str(recipient.id)
        assert accepted.json()["is_active"] is True
        assert client.post(
            valid_url,
            headers=recipient_headers,
            json=valid_payload,
        ).status_code == 409

        player_response = client.post(
            valid_url,
            headers=login(client, "accepthttpplayer"),
            json={"token": player_invite.token},
        )
        assert player_response.status_code == 404

        ended_response = client.post(
            f"/api/campaigns/{ended_campaign.id}/spectator-invites/accept",
            headers=login(client, "accepthttpended"),
            json={"token": ended.token},
        )
        assert ended_response.status_code == 409

        expired_response = client.post(
            valid_url,
            headers=login(client, "accepthttpexpired"),
            json={"token": expired.token},
        )
        assert expired_response.status_code == 400

        revoked_response = client.post(
            valid_url,
            headers=login(client, "accepthttprevoked"),
            json={"token": revoked.token},
        )
        assert revoked_response.status_code == 400

    with database.session_scope() as session:
        assert session.get(UserInvite, valid.invite.id).used_at is not None
        assert session.get(UserInvite, expired.invite.id).used_at is None
        assert session.get(UserInvite, revoked.invite.id).used_at is None
        assert session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign.id,
                CampaignSpectator.user_id == recipient.id,
            )
        ).is_active is True
        assert session.scalar(
            select(CampaignSpectator).where(
                CampaignSpectator.campaign_id == campaign.id,
                CampaignSpectator.user_id == wrong_user.id,
            )
        ) is None


def test_http_list_campaign_spectators_is_active_and_campaign_scoped(
    app_database,
    owner,
):
    database = app_database
    campaign = create_campaign(database, owner)
    other_owner = create_user(database, "listotherowner")
    other_campaign = create_campaign(database, other_owner)
    player = create_user(database, "listspectatorplayer")
    spectator = create_user(database, "listspectator")
    inactive_spectator = create_user(database, "listinactivespectator")
    other_spectator = create_user(database, "listotherspectator")
    outsider = create_user(database, "listspectatoroutsider")
    auth = AuthService(database)
    for user in (
        owner,
        other_owner,
        player,
        spectator,
        other_spectator,
        outsider,
    ):
        auth.set_password(user.id, "SenhaSegura123")

    with database.transaction_scope() as session:
        session.add(
            CampaignParticipant(
                campaign_id=campaign.id,
                user_id=player.id,
                is_active=True,
            )
        )
        session.add_all(
            [
                CampaignSpectator(
                    campaign_id=campaign.id,
                    user_id=spectator.id,
                    is_active=True,
                ),
                CampaignSpectator(
                    campaign_id=campaign.id,
                    user_id=inactive_spectator.id,
                    is_active=False,
                ),
                CampaignSpectator(
                    campaign_id=other_campaign.id,
                    user_id=other_spectator.id,
                    is_active=True,
                ),
            ]
        )

    url = f"/api/campaigns/{campaign.id}/spectators"
    expected_user_ids = [str(spectator.id)]
    with TestClient(app) as client:
        for username in ("owner", "listspectatorplayer", "listspectator"):
            response = client.get(url, headers=login(client, username))
            assert response.status_code == 200
            assert [item["user_id"] for item in response.json()] == expected_user_ids
            assert all(item["is_active"] is True for item in response.json())

        assert client.get(
            url,
            headers=login(client, "listotherspectator"),
        ).status_code == 403
        assert client.get(
            url,
            headers=login(client, "listspectatoroutsider"),
        ).status_code == 403
        assert client.get(
            f"/api/campaigns/{uuid4()}/spectators",
            headers=login(client, "owner"),
        ).status_code == 404
        assert client.get(
            "/api/campaigns/not-a-uuid/spectators",
            headers=login(client, "owner"),
        ).status_code == 422
