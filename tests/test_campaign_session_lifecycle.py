import sqlite3
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.auth_engine.auth_service import AuthService
from app.core.campaign_engine.campaign_service import CampaignService
from app.core.campaign_engine.campaign_types import (
    CampaignDuration,
    CampaignFrequency,
)
from app.core.database import DatabaseManager
from app.core.database_models import CampaignParticipant, CampaignSession, User
from app.core.session_engine.session_service import (
    CampaignSessionService,
    CampaignSessionTransitionError,
)
from app.core.session_engine.session_types import (
    ALLOWED_SESSION_TRANSITIONS,
    CampaignSessionStatus,
)
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService
from app.main import app


ORIGIN = "http://127.0.0.1:8000"
SESSION_BASE_REVISION = "cc26e10a71bd"


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "campaign_session_lifecycle.db"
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
            get_trusted_origins=lambda: (ORIGIN,),
        ),
    )
    return database


@pytest.fixture
def owner(database):
    return create_user(database, "owner")


@pytest.fixture
def campaign(database, owner):
    return create_campaign(database, owner)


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
            "name": f"{owner.username}'s campaign",
            "duration_category": CampaignDuration.MEDIUM,
            "frequency": CampaignFrequency.WEEKLY,
        },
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


def test_campaign_session_transition_matrix(database, campaign):
    service = CampaignSessionService(database)
    for current_status in CampaignSessionStatus:
        for target_status in CampaignSessionStatus:
            with database.transaction_scope() as session:
                campaign_session = CampaignSession(
                    id=uuid4(),
                    campaign_id=campaign.id,
                    status=current_status,
                )
                session.add(campaign_session)
                session_id = campaign_session.id

            if target_status in ALLOWED_SESSION_TRANSITIONS[current_status]:
                result = service.transition(
                    campaign.id,
                    session_id,
                    target_status,
                )
                assert result.status == target_status
            else:
                with pytest.raises(CampaignSessionTransitionError):
                    service.transition(
                        campaign.id,
                        session_id,
                        target_status,
                    )
                assert service.get(campaign.id, session_id).status == current_status


def test_campaign_session_timestamps_preserve_lifecycle_milestones(
    database,
    campaign,
):
    service = CampaignSessionService(database)
    scheduled = service.create(campaign.id)
    assert scheduled.status == CampaignSessionStatus.SCHEDULED
    assert scheduled.started_at is None

    started = service.transition(
        campaign.id,
        scheduled.id,
        CampaignSessionStatus.ACTIVE,
    )
    assert started.started_at is not None

    paused = service.transition(
        campaign.id,
        scheduled.id,
        CampaignSessionStatus.PAUSED,
    )
    first_pause = paused.paused_at
    assert first_pause is not None

    resumed = service.transition(
        campaign.id,
        scheduled.id,
        CampaignSessionStatus.ACTIVE,
    )
    assert resumed.started_at == started.started_at.replace(tzinfo=None)
    assert resumed.updated_at >= paused.updated_at

    paused_again = service.transition(
        campaign.id,
        scheduled.id,
        CampaignSessionStatus.PAUSED,
    )
    assert paused_again.paused_at >= first_pause

    completed = service.transition(
        campaign.id,
        scheduled.id,
        CampaignSessionStatus.COMPLETED,
    )
    assert completed.completed_at is not None
    assert completed.cancelled_at is None
    assert completed.started_at == started.started_at.replace(tzinfo=None)
    assert completed.paused_at == paused_again.paused_at.replace(tzinfo=None)
    assert completed.updated_at >= paused_again.updated_at


def test_cancelling_session_records_terminal_timestamp(database, campaign):
    service = CampaignSessionService(database)
    scheduled = service.create(campaign.id)

    cancelled = service.transition(
        campaign.id,
        scheduled.id,
        CampaignSessionStatus.CANCELLED,
    )

    assert cancelled.status == CampaignSessionStatus.CANCELLED
    assert cancelled.cancelled_at is not None
    assert cancelled.completed_at is None
    with pytest.raises(CampaignSessionTransitionError):
        service.transition(
            campaign.id,
            scheduled.id,
            CampaignSessionStatus.ACTIVE,
        )


def test_session_routes_enforce_roles_and_campaign_isolation(
    app_database,
    campaign,
    owner,
):
    database = app_database
    player = create_user(database, "player")
    second_player = create_user(database, "secondplayer")
    inactive_player = create_user(database, "inactiveplayer")
    outsider = create_user(database, "outsider")
    admin = create_user(database, "admin")
    other_campaign = create_campaign(database, owner)

    auth = AuthService(database)
    for user in (owner, player, second_player, inactive_player, outsider, admin):
        auth.set_password(user.id, "SenhaSegura123")
    with database.transaction_scope() as session:
        session.get(User, admin.id).is_admin = True
        session.add(
            CampaignParticipant(
                campaign_id=campaign.id,
                user_id=player.id,
            )
        )
        session.add(
            CampaignParticipant(
                campaign_id=campaign.id,
                user_id=second_player.id,
            )
        )
        session.add(
            CampaignParticipant(
                campaign_id=campaign.id,
                user_id=inactive_player.id,
                is_active=False,
            )
        )

    with TestClient(app) as client:
        owner_headers = login(client, "owner")
        base_url = f"/api/campaigns/{campaign.id}/sessions"
        created = client.post(base_url, headers=owner_headers)
        assert created.status_code == 201
        assert created.json()["status"] == CampaignSessionStatus.SCHEDULED
        session_id = created.json()["id"]

        assert client.get(base_url, headers=owner_headers).json()[0]["id"] == session_id
        assert (
            client.get(f"{base_url}/{session_id}", headers=owner_headers).status_code
            == 200
        )
        assert client.get(
            f"/api/campaigns/{other_campaign.id}/sessions/{session_id}",
            headers=owner_headers,
        ).status_code == 404
        assert (
            client.get(
                f"/api/campaigns/{other_campaign.id}/sessions/{session_id}",
                headers=login(client, "player"),
            ).status_code
            == 403
        )

        player_headers = login(client, "player")
        assert client.get(base_url, headers=player_headers).status_code == 200
        assert (
            client.get(f"{base_url}/{session_id}", headers=player_headers).status_code
            == 200
        )
        assert client.post(base_url, headers=player_headers).status_code == 403
        assert client.patch(
            f"{base_url}/{session_id}/status",
            headers=player_headers,
            json={"status": CampaignSessionStatus.ACTIVE},
        ).status_code == 403
        second_player_headers = login(client, "secondplayer")
        assert client.get(base_url, headers=second_player_headers).status_code == 200
        assert (
            client.get(
                f"{base_url}/{session_id}",
                headers=second_player_headers,
            ).status_code
            == 200
        )

        outsider_headers = login(client, "outsider")
        assert client.get(base_url, headers=outsider_headers).status_code == 403

        inactive_headers = login(client, "inactiveplayer")
        assert client.get(base_url, headers=inactive_headers).status_code == 403

        admin_headers = login(client, "admin")
        assert client.get(base_url, headers=admin_headers).status_code == 403
        assert client.post(base_url, headers=admin_headers).status_code == 403

        owner_headers = login(client, "owner")
        spoofed = client.patch(
            f"{base_url}/{session_id}/status",
            headers=owner_headers,
            json={
                "status": CampaignSessionStatus.ACTIVE,
                "user_id": str(player.id),
                "role": "owner",
            },
        )
        assert spoofed.status_code == 422

        started = client.patch(
            f"{base_url}/{session_id}/status",
            headers=owner_headers,
            json={"status": CampaignSessionStatus.ACTIVE},
        )
        assert started.status_code == 200
        assert started.json()["status"] == CampaignSessionStatus.ACTIVE
        invalid_transition = client.patch(
            f"{base_url}/{session_id}/status",
            headers=owner_headers,
            json={"status": CampaignSessionStatus.SCHEDULED},
        )
        assert invalid_transition.status_code == 409


def test_removed_and_leaving_players_lose_session_access_immediately(
    app_database,
    campaign,
    owner,
):
    database = app_database
    removed_player = create_user(database, "removedplayer")
    leaving_player = create_user(database, "leavingplayer")
    auth = AuthService(database)
    for user in (owner, removed_player, leaving_player):
        auth.set_password(user.id, "SenhaSegura123")
    with database.transaction_scope() as session:
        session.add_all(
            [
                CampaignParticipant(
                    campaign_id=campaign.id,
                    user_id=removed_player.id,
                ),
                CampaignParticipant(
                    campaign_id=campaign.id,
                    user_id=leaving_player.id,
                ),
            ]
        )

    campaign_session = CampaignSessionService(database).create(campaign.id)
    sessions_url = f"/api/campaigns/{campaign.id}/sessions"
    session_url = f"{sessions_url}/{campaign_session.id}"

    with TestClient(app) as client:
        removed_headers = login(client, "removedplayer")
        assert client.get(sessions_url, headers=removed_headers).status_code == 200
        assert client.get(session_url, headers=removed_headers).status_code == 200

        owner_headers = login(client, "owner")
        removed = client.delete(
            f"/api/campaigns/{campaign.id}/participants/{removed_player.id}",
            headers=owner_headers,
        )
        assert removed.status_code == 204

        removed_headers = login(client, "removedplayer")
        assert client.get(sessions_url, headers=removed_headers).status_code == 403
        assert client.get(session_url, headers=removed_headers).status_code == 403

        leaving_headers = login(client, "leavingplayer")
        assert client.get(sessions_url, headers=leaving_headers).status_code == 200
        assert client.get(session_url, headers=leaving_headers).status_code == 200
        left = client.delete(
            f"/api/campaigns/{campaign.id}/participants/me",
            headers=leaving_headers,
        )
        assert left.status_code == 204
        assert client.get(sessions_url, headers=leaving_headers).status_code == 403
        assert client.get(session_url, headers=leaving_headers).status_code == 403


def test_lifecycle_migration_preserves_existing_sessions_and_downgrades(tmp_path):
    database_path = tmp_path / "campaign_session_migration.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, SESSION_BASE_REVISION)

    database = DatabaseManager(database_url)
    owner = create_user(database, "migrationowner")
    campaign = create_campaign(database, owner)
    session_id = uuid4()
    with database.transaction_scope() as session:
        session.execute(
            text(
                "INSERT INTO campaign_sessions "
                "(id, campaign_id, created_at, updated_at) "
                "VALUES (:id, :campaign_id, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": session_id.hex, "campaign_id": campaign.id.hex},
        )
    database.dispose()

    command.upgrade(config, "head")
    connection = sqlite3.connect(database_path)
    row = connection.execute(
        "SELECT status, started_at, paused_at, completed_at, cancelled_at "
        "FROM campaign_sessions WHERE id = ?",
        (session_id.hex,),
    ).fetchone()
    connection.close()

    assert row == ("SCHEDULED", None, None, None, None)

    command.downgrade(config, SESSION_BASE_REVISION)
    connection = sqlite3.connect(database_path)
    row = connection.execute(
        "SELECT id, campaign_id FROM campaign_sessions WHERE id = ?",
        (session_id.hex,),
    ).fetchone()
    columns = {
        result[1]
        for result in connection.execute(
            "PRAGMA table_info(campaign_sessions)"
        ).fetchall()
    }
    connection.close()
    assert row is not None
    assert "status" not in columns

    command.upgrade(config, "head")
