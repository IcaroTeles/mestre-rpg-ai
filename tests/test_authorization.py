import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.auth_engine.auth_service import AuthService
from app.core.authorization_engine.authorization_dependencies import (
    require_adm,
    require_campaign_roles,
)
from app.core.authorization_engine.authorization_service import AuthorizationService
from app.core.authorization_engine.authorization_types import (
    AuthorizationContext,
    AuthorizationDeniedError,
    AuthorizationIdentityError,
    AuthorizationResourceNotFoundError,
    AuthorizationRole,
)
from app.core.campaign_engine.campaign_service import CampaignService
from app.core.campaign_engine.campaign_types import (
    CampaignDuration,
    CampaignFrequency,
)
from app.core.database import DatabaseManager
from app.core.database_models import CampaignParticipant, User, UserSession
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService


ORIGIN = "http://127.0.0.1:8000"
AUTH_BASE_REVISION = "7c2d1f6a930b"


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "authorization.db"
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


def create_campaign(database, owner):
    return CampaignService(database).create(
        owner.id,
        {
            "name": f"{owner.username} campaign",
            "duration_category": CampaignDuration.MEDIUM,
            "frequency": CampaignFrequency.WEEKLY,
        },
    )


def set_admin(database, user_id):
    with database.transaction_scope() as session:
        user = session.get(User, user_id)
        user.is_admin = True


def test_authorization_roles_come_from_persisted_user_and_campaign_links(database):
    owner = create_user(database, "owner")
    player = create_user(database, "player")
    former_player = create_user(database, "former")
    admin = create_user(database, "admin")
    dual_owner = create_user(database, "dualowner")
    campaign = create_campaign(database, owner)
    dual_campaign = create_campaign(database, dual_owner)
    with database.transaction_scope() as session:
        session.add_all(
            [
                CampaignParticipant(
                    campaign_id=campaign.id,
                    user_id=player.id,
                    is_active=True,
                ),
                CampaignParticipant(
                    campaign_id=campaign.id,
                    user_id=former_player.id,
                    is_active=False,
                ),
            ]
        )
    set_admin(database, admin.id)
    set_admin(database, dual_owner.id)

    authorization = AuthorizationService(database)
    assert authorization.resolve(owner.id, campaign.id).roles == frozenset(
        {AuthorizationRole.OWNER}
    )
    assert authorization.resolve(player.id, campaign.id).roles == frozenset(
        {AuthorizationRole.PLAYER}
    )
    assert authorization.resolve(former_player.id, campaign.id).roles == frozenset()
    assert authorization.resolve(admin.id, campaign.id).roles == frozenset(
        {AuthorizationRole.ADM}
    )
    assert authorization.resolve(dual_owner.id, dual_campaign.id).roles == frozenset(
        {AuthorizationRole.ADM, AuthorizationRole.OWNER}
    )

    with pytest.raises(AuthorizationDeniedError):
        authorization.resolve(admin.id, campaign.id).require_any(
            AuthorizationRole.OWNER,
            AuthorizationRole.PLAYER,
        )
    with pytest.raises(AuthorizationDeniedError):
        authorization.resolve(owner.id).require_any(AuthorizationRole.ADM)
    with pytest.raises(ValueError):
        require_campaign_roles()
    with pytest.raises(ValueError):
        require_campaign_roles(AuthorizationRole.ADM)


def test_authorization_denies_missing_inactive_and_unknown_campaigns(database):
    user = create_user(database, "inactive")
    service = AuthorizationService(database)

    with pytest.raises(AuthorizationIdentityError):
        service.resolve(uuid4())

    UserService(database).deactivate(user.id)
    with pytest.raises(AuthorizationIdentityError):
        service.resolve(user.id)

    active_user = create_user(database, "active")
    with pytest.raises(AuthorizationResourceNotFoundError):
        service.resolve(active_user.id, uuid4())


def build_authorization_app(database):
    test_app = FastAPI()
    test_app.state.database = database
    test_app.state.settings = SimpleNamespace(
        get_trusted_origins=lambda: (ORIGIN,),
    )

    @test_app.get("/campaigns/{campaign_id}/owner")
    def owner_only(
        campaign_id: UUID,
        context: AuthorizationContext = Depends(
            require_campaign_roles(AuthorizationRole.OWNER)
        ),
    ):
        del campaign_id
        return {"roles": sorted(role.value for role in context.roles)}

    @test_app.get("/campaigns/{campaign_id}/member")
    def campaign_member(
        campaign_id: UUID,
        context: AuthorizationContext = Depends(
            require_campaign_roles(
                AuthorizationRole.OWNER,
                AuthorizationRole.PLAYER,
            )
        ),
    ):
        del campaign_id
        return {"roles": sorted(role.value for role in context.roles)}

    @test_app.get("/admin")
    def admin_only(context: AuthorizationContext = Depends(require_adm)):
        return {"roles": sorted(role.value for role in context.roles)}

    return test_app


def set_session_cookie(client, tokens, user_id):
    client.cookies.set("mestre_session", tokens[user_id])


def test_fastapi_dependencies_require_authenticated_persisted_roles(database):
    owner = create_user(database, "httpowner")
    player = create_user(database, "httpplayer")
    outsider = create_user(database, "httpoutsider")
    admin = create_user(database, "httpadmin")
    campaign = create_campaign(database, owner)
    with database.transaction_scope() as session:
        session.add(
            CampaignParticipant(
                campaign_id=campaign.id,
                user_id=player.id,
                is_active=True,
            )
        )
    set_admin(database, admin.id)

    auth = AuthService(database)
    tokens = {
        user.id: auth.create_session(user.id)[0]
        for user in (owner, player, outsider, admin)
    }

    with TestClient(build_authorization_app(database)) as client:
        campaign_path = f"/campaigns/{campaign.id}"
        assert client.get(f"{campaign_path}/owner").status_code == 401

        set_session_cookie(client, tokens, player.id)
        assert client.get(f"{campaign_path}/member").status_code == 200
        spoofed = client.get(
            f"{campaign_path}/owner?role=owner&user_id={owner.id}"
        )
        assert spoofed.status_code == 403

        set_session_cookie(client, tokens, outsider.id)
        assert client.get(f"{campaign_path}/member").status_code == 403

        set_session_cookie(client, tokens, admin.id)
        assert client.get("/admin").status_code == 200
        assert client.get(f"{campaign_path}/member").status_code == 403

        set_session_cookie(client, tokens, owner.id)
        assert client.get(f"{campaign_path}/owner").status_code == 200
        assert client.get("/admin").status_code == 403


def test_fastapi_campaign_guard_rejects_invalid_and_expired_sessions(database):
    owner = create_user(database, "sessionowner")
    campaign = create_campaign(database, owner)
    auth = AuthService(database)
    expired_token = auth.create_session(owner.id)[0]

    with database.transaction_scope() as session:
        session_record = session.scalar(
            select(UserSession).where(
                UserSession.token_hash == auth._hash_token(expired_token)
            )
        )
        session_record.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    with TestClient(build_authorization_app(database)) as client:
        campaign_path = f"/campaigns/{campaign.id}/member"
        client.cookies.set("mestre_session", "invalid-session-token")
        assert client.get(campaign_path).status_code == 401

        client.cookies.set("mestre_session", expired_token)
        assert client.get(campaign_path).status_code == 401


def test_admin_migration_defaults_existing_users_to_non_admin(tmp_path):
    database_path = tmp_path / "admin_migration.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, AUTH_BASE_REVISION)

    connection = sqlite3.connect(database_path)
    connection.execute(
        "INSERT INTO users "
        "(id, username, email, display_name, is_active, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(uuid4()), "legacy", "legacy@example.com", "Legacy"),
    )
    connection.commit()
    connection.close()

    command.upgrade(config, "head")
    connection = sqlite3.connect(database_path)
    is_admin = connection.execute(
        "SELECT is_admin FROM users WHERE username='legacy'"
    ).fetchone()[0]
    connection.close()
    assert is_admin == 0

    command.downgrade(config, AUTH_BASE_REVISION)
    connection = sqlite3.connect(database_path)
    columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(users)").fetchall()
    }
    connection.close()
    assert "is_admin" not in columns
