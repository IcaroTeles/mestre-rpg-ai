import sqlite3
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.campaign_engine.campaign_service import CampaignService
from app.core.campaign_engine.campaign_types import (
    CampaignDuration,
    CampaignFrequency,
)
from app.core.database import DatabaseManager
from app.core.database_models import Campaign, CampaignSession
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService


SESSION_BASE_REVISION = "a4c921f07b31"


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "campaign_sessions.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, "head")
    manager = DatabaseManager(f"sqlite:///{database_path.as_posix()}")
    yield manager
    manager.dispose()


@pytest.fixture
def campaign(database):
    owner = UserService(database).create(
        UserCreate(
            username="sessionowner",
            email="sessionowner@example.com",
            display_name="Session Owner",
        )
    )
    return CampaignService(database).create(
        owner.id,
        {
            "name": "Session Campaign",
            "duration_category": CampaignDuration.MEDIUM,
            "frequency": CampaignFrequency.WEEKLY,
        },
    )


def test_campaign_sessions_persist_many_to_one_with_audit_timestamps(
    database,
    campaign,
):
    with database.transaction_scope() as session:
        session.add_all(
            [
                CampaignSession(campaign_id=campaign.id),
                CampaignSession(campaign_id=campaign.id),
            ]
        )

    with database.session_scope() as session:
        campaign_sessions = [
            (
                campaign_session.id,
                campaign_session.campaign_id,
                campaign_session.created_at,
                campaign_session.updated_at,
            )
            for campaign_session in session.scalars(
                select(CampaignSession).where(
                    CampaignSession.campaign_id == campaign.id
                )
            )
        ]

    assert len(campaign_sessions) == 2
    assert len({campaign_session[0] for campaign_session in campaign_sessions}) == 2
    assert all(campaign_session[1] == campaign.id for campaign_session in campaign_sessions)
    assert all(campaign_session[2] is not None for campaign_session in campaign_sessions)
    assert all(campaign_session[3] is not None for campaign_session in campaign_sessions)


def test_campaign_session_foreign_key_and_campaign_delete_restriction(
    database,
    campaign,
):
    with pytest.raises(IntegrityError):
        with database.transaction_scope() as session:
            session.add(CampaignSession(campaign_id=uuid4()))

    with database.transaction_scope() as session:
        session.add(CampaignSession(campaign_id=campaign.id))

    with pytest.raises(IntegrityError):
        with database.transaction_scope() as session:
            session.delete(session.get(Campaign, campaign.id))

    with database.session_scope() as session:
        assert session.get(Campaign, campaign.id) is not None
        assert session.scalar(
            select(CampaignSession.id).where(
                CampaignSession.campaign_id == campaign.id
            )
        ) is not None


def test_campaign_session_migration_upgrade_downgrade_reupgrade(tmp_path):
    database_path = tmp_path / "campaign_sessions_migration.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path.as_posix()}")
    command.upgrade(config, SESSION_BASE_REVISION)
    command.upgrade(config, "head")

    connection = sqlite3.connect(database_path)
    table_names = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    columns = {
        row[1]
        for row in connection.execute(
            "PRAGMA table_info(campaign_sessions)"
        ).fetchall()
    }
    foreign_keys = connection.execute(
        "PRAGMA foreign_key_list(campaign_sessions)"
    ).fetchall()
    connection.close()

    assert "campaign_sessions" in table_names
    assert {"id", "campaign_id", "created_at", "updated_at"}.issubset(columns)
    assert any(
        row[2] == "campaigns"
        and row[3] == "campaign_id"
        and row[4] == "id"
        and row[6] == "RESTRICT"
        for row in foreign_keys
    )

    command.downgrade(config, SESSION_BASE_REVISION)
    connection = sqlite3.connect(database_path)
    table_names = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    connection.close()
    assert "campaign_sessions" not in table_names

    command.upgrade(config, "head")
    connection = sqlite3.connect(database_path)
    table_names = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    connection.close()
    assert "campaign_sessions" in table_names
