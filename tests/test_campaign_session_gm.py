import sqlite3
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.core.auth_engine.auth_service import AuthService
from app.core.campaign_engine.campaign_service import CampaignService
from app.core.campaign_engine.campaign_types import (
    CampaignDuration,
    CampaignFrequency,
)
from app.core.database import DatabaseManager
from app.core.database_models import CampaignParticipant, User
from app.core.session_engine.session_service import CampaignSessionService
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService
from app.main import app


ORIGIN = "http://127.0.0.1:8000"
GM_MIGRATION_BASE_REVISION = "f48e2d903a6c"


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "campaign_session_gm.db"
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


def test_owner_manages_session_gm_with_campaign_scoped_access(
    app_database,
    campaign,
    owner,
):
    database = app_database
    player = create_user(database, "player")
    replacement = create_user(database, "replacement")
    outsider = create_user(database, "outsider")
    inactive_player = create_user(database, "inactiveplayer")
    admin = create_user(database, "admin")
    other_campaign = create_campaign(database, owner)

    auth = AuthService(database)
    for user in (owner, player, replacement, outsider, inactive_player, admin):
        auth.set_password(user.id, "SenhaSegura123")
    with database.transaction_scope() as session:
        session.get(User, admin.id).is_admin = True
        session.add_all(
            [
                CampaignParticipant(
                    campaign_id=campaign.id,
                    user_id=player.id,
                ),
                CampaignParticipant(
                    campaign_id=campaign.id,
                    user_id=replacement.id,
                ),
                CampaignParticipant(
                    campaign_id=campaign.id,
                    user_id=inactive_player.id,
                    is_active=False,
                ),
            ]
        )

    service = CampaignSessionService(database)
    campaign_session = service.create(campaign.id)
    other_session = service.create(other_campaign.id)
    initial_player_count = active_player_count(database, campaign.id)

    with TestClient(app) as client:
        owner_headers = login(client, "owner")
        base_url = (
            f"/api/campaigns/{campaign.id}/sessions/{campaign_session.id}/gm"
        )
        assert client.get(base_url, headers=owner_headers).json() is None

        designated_owner = client.put(
            base_url,
            headers=owner_headers,
            json={"user_id": str(owner.id)},
        )
        assert designated_owner.status_code == 200
        assert designated_owner.json()["user_id"] == str(owner.id)
        assert active_player_count(database, campaign.id) == initial_player_count

        designated_player = client.put(
            base_url,
            headers=owner_headers,
            json={"user_id": str(player.id)},
        )
        assert designated_player.status_code == 200
        assert designated_player.json()["user_id"] == str(player.id)
        assert active_player_count(database, campaign.id) == initial_player_count

        assert client.put(
            base_url,
            headers=owner_headers,
            json={"user_id": str(outsider.id)},
        ).status_code == 422
        assert client.put(
            base_url,
            headers=owner_headers,
            json={"user_id": str(inactive_player.id)},
        ).status_code == 422
        assert client.put(
            base_url,
            headers=owner_headers,
            json={"user_id": str(admin.id)},
        ).status_code == 422

        player_headers = login(client, "player")
        assert client.get(base_url, headers=player_headers).json()["user_id"] == str(
            player.id
        )
        assert client.put(
            base_url,
            headers=player_headers,
            json={"user_id": str(replacement.id)},
        ).status_code == 403
        assert client.delete(base_url, headers=player_headers).status_code == 403
        assert client.get(
            f"/api/campaigns/{other_campaign.id}/sessions/{campaign_session.id}/gm",
            headers=player_headers,
        ).status_code == 403

        outsider_headers = login(client, "outsider")
        assert client.get(base_url, headers=outsider_headers).status_code == 403

        admin_headers = login(client, "admin")
        assert client.get(base_url, headers=admin_headers).status_code == 403
        assert client.put(
            base_url,
            headers=admin_headers,
            json={"user_id": str(admin.id)},
        ).status_code == 403

        owner_headers = login(client, "owner")
        assert client.get(
            f"/api/campaigns/{other_campaign.id}/sessions/"
            f"{campaign_session.id}/gm",
            headers=owner_headers,
        ).status_code == 404

        replaced = client.put(
            base_url,
            headers=owner_headers,
            json={"user_id": str(replacement.id)},
        )
        assert replaced.status_code == 200
        assert replaced.json()["user_id"] == str(replacement.id)

        removed = client.delete(base_url, headers=owner_headers)
        assert removed.status_code == 204
        assert client.get(base_url, headers=owner_headers).json() is None
        assert service.get(campaign.id, campaign_session.id).gm_user_id is None
        assert service.get(other_campaign.id, other_session.id).gm_user_id is None


def test_player_gm_assignment_clears_on_owner_removal_and_player_exit(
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

    service = CampaignSessionService(database)
    removed_session = service.create(campaign.id)
    leaving_session = service.create(campaign.id)
    owner_session = service.create(campaign.id)
    service.assign_gm(campaign.id, removed_session.id, removed_player.id)
    service.assign_gm(campaign.id, leaving_session.id, leaving_player.id)
    service.assign_gm(campaign.id, owner_session.id, owner.id)

    with TestClient(app) as client:
        owner_headers = login(client, "owner")
        removed = client.delete(
            f"/api/campaigns/{campaign.id}/participants/{removed_player.id}",
            headers=owner_headers,
        )
        assert removed.status_code == 204

        leaving_headers = login(client, "leavingplayer")
        left = client.delete(
            f"/api/campaigns/{campaign.id}/participants/me",
            headers=leaving_headers,
        )
        assert left.status_code == 204

    assert service.get(campaign.id, removed_session.id).gm_user_id is None
    assert service.get(campaign.id, leaving_session.id).gm_user_id is None
    assert service.get(campaign.id, owner_session.id).gm_user_id == owner.id


def test_gm_migration_is_nullable_and_reversible(tmp_path):
    database_path = tmp_path / "session_gm_migration.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, GM_MIGRATION_BASE_REVISION)

    database = DatabaseManager(database_url)
    owner = create_user(database, "migrationowner")
    campaign = create_campaign(database, owner)
    session_id = uuid4()
    with database.transaction_scope() as session:
        session.execute(
            text(
                "INSERT INTO campaign_sessions "
                "(id, campaign_id, status, created_at, updated_at) "
                "VALUES (:id, :campaign_id, 'SCHEDULED', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": session_id.hex, "campaign_id": campaign.id.hex},
        )
    database.dispose()

    command.upgrade(config, "head")
    connection = sqlite3.connect(database_path)
    gm_user_id = connection.execute(
        "SELECT gm_user_id FROM campaign_sessions WHERE id = ?",
        (session_id.hex,),
    ).fetchone()
    foreign_keys = connection.execute(
        "PRAGMA foreign_key_list(campaign_sessions)"
    ).fetchall()
    connection.close()

    assert gm_user_id == (None,)
    assert any(
        row[2] == "users"
        and row[3] == "gm_user_id"
        and row[4] == "id"
        and row[6] == "RESTRICT"
        for row in foreign_keys
    )

    command.downgrade(config, GM_MIGRATION_BASE_REVISION)
    connection = sqlite3.connect(database_path)
    columns = {
        row[1]
        for row in connection.execute(
            "PRAGMA table_info(campaign_sessions)"
        ).fetchall()
    }
    session_exists = connection.execute(
        "SELECT 1 FROM campaign_sessions WHERE id = ?",
        (session_id.hex,),
    ).fetchone()
    connection.close()

    assert "gm_user_id" not in columns
    assert session_exists is not None
    command.upgrade(config, "head")
