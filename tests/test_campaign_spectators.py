import sqlite3
from datetime import datetime, timedelta, timezone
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
from app.core.database_models import Campaign, CampaignSpectator
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService


SPECTATOR_BASE_REVISION = "e236ac904b7d"


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "campaign_spectators.db"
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


def test_campaign_spectator_persists_active_link_and_timestamps(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Spectator Campaign")

    with database.transaction_scope() as session:
        link = CampaignSpectator(
            campaign_id=campaign.id,
            user_id=spectator.id,
        )
        session.add(link)
        session.flush()
        link_id = link.id

    with database.session_scope() as session:
        stored_link = session.get(CampaignSpectator, link_id)
        stored_values = (
            stored_link.campaign_id,
            stored_link.user_id,
            stored_link.is_active,
            stored_link.joined_at,
            stored_link.ended_at,
        )

    assert stored_values[0] == campaign.id
    assert stored_values[1] == spectator.id
    assert stored_values[2] is True
    assert stored_values[3] is not None
    assert stored_values[4] is None


def test_campaign_spectator_unique_campaign_user_pair(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Unique Link Campaign")

    with database.transaction_scope() as session:
        session.add(
            CampaignSpectator(
                campaign_id=campaign.id,
                user_id=spectator.id,
            )
        )

    with pytest.raises(IntegrityError):
        with database.transaction_scope() as session:
            session.add(
                CampaignSpectator(
                    campaign_id=campaign.id,
                    user_id=spectator.id,
                )
            )


def test_campaign_spectators_allow_other_campaigns_and_users(database):
    owner = create_user(database, "owner")
    second_owner = create_user(database, "secondowner")
    first_spectator = create_user(database, "firstspectator")
    second_spectator = create_user(database, "secondspectator")
    first_campaign = create_campaign(database, owner, "First Campaign")
    second_campaign = create_campaign(database, second_owner, "Second Campaign")

    with database.transaction_scope() as session:
        session.add_all(
            [
                CampaignSpectator(
                    campaign_id=first_campaign.id,
                    user_id=first_spectator.id,
                ),
                CampaignSpectator(
                    campaign_id=second_campaign.id,
                    user_id=first_spectator.id,
                ),
                CampaignSpectator(
                    campaign_id=first_campaign.id,
                    user_id=second_spectator.id,
                ),
            ]
        )

    with database.session_scope() as session:
        rows = list(
            session.scalars(
                select(CampaignSpectator).order_by(
                    CampaignSpectator.campaign_id,
                    CampaignSpectator.user_id,
                )
            )
        )
        pairs = {(row.campaign_id, row.user_id) for row in rows}

    assert len(rows) == 3
    assert pairs == {
        (first_campaign.id, first_spectator.id),
        (second_campaign.id, first_spectator.id),
        (first_campaign.id, second_spectator.id),
    }


def test_revoked_spectator_link_preserves_record_and_timestamps(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Revocation Campaign")
    joined_at = datetime.now(timezone.utc) - timedelta(days=1)

    with database.transaction_scope() as session:
        link = CampaignSpectator(
            campaign_id=campaign.id,
            user_id=spectator.id,
            joined_at=joined_at,
        )
        session.add(link)
        session.flush()
        link_id = link.id

    revoked_at = datetime.now(timezone.utc)
    with database.transaction_scope() as session:
        link = session.get(CampaignSpectator, link_id)
        link.is_active = False
        link.ended_at = revoked_at

    with database.session_scope() as session:
        link = session.get(CampaignSpectator, link_id)
        stored_values = (
            link.id,
            link.is_active,
            link.joined_at,
            link.ended_at,
        )

    assert stored_values[0] == link_id
    assert stored_values[1] is False
    assert stored_values[2] == joined_at.replace(tzinfo=None)
    assert stored_values[3] == revoked_at.replace(tzinfo=None)


def test_reactivation_reuses_spectator_link_without_duplicate(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Reactivation Campaign")
    first_joined_at = datetime.now(timezone.utc) - timedelta(days=1)
    revoked_at = datetime.now(timezone.utc) - timedelta(hours=1)

    with database.transaction_scope() as session:
        link = CampaignSpectator(
            campaign_id=campaign.id,
            user_id=spectator.id,
            is_active=False,
            joined_at=first_joined_at,
            ended_at=revoked_at,
        )
        session.add(link)
        session.flush()
        link_id = link.id

    reactivated_at = datetime.now(timezone.utc)
    with database.transaction_scope() as session:
        link = session.get(CampaignSpectator, link_id)
        link.is_active = True
        link.joined_at = reactivated_at
        link.ended_at = None

    with database.session_scope() as session:
        links = list(
            session.scalars(
                select(CampaignSpectator).where(
                    CampaignSpectator.campaign_id == campaign.id,
                    CampaignSpectator.user_id == spectator.id,
                )
            )
        )
        stored_values = (
            links[0].id,
            links[0].is_active,
            links[0].joined_at,
            links[0].ended_at,
        )

    assert len(links) == 1
    assert stored_values == (
        link_id,
        True,
        reactivated_at.replace(tzinfo=None),
        None,
    )


def test_campaign_spectator_foreign_keys_are_enforced(database):
    owner = create_user(database, "owner")
    spectator = create_user(database, "spectator")
    campaign = create_campaign(database, owner, "Foreign Key Campaign")

    with pytest.raises(IntegrityError):
        with database.transaction_scope() as session:
            session.add(
                CampaignSpectator(
                    campaign_id=uuid4(),
                    user_id=spectator.id,
                )
            )

    with pytest.raises(IntegrityError):
        with database.transaction_scope() as session:
            session.add(
                CampaignSpectator(
                    campaign_id=campaign.id,
                    user_id=uuid4(),
                )
            )


def test_campaign_spectator_migration_upgrade_downgrade_reupgrade(tmp_path):
    database_path = tmp_path / "campaign_spectator_migration.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, SPECTATOR_BASE_REVISION)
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
            "PRAGMA table_info(campaign_spectators)"
        ).fetchall()
    }
    foreign_keys = connection.execute(
        "PRAGMA foreign_key_list(campaign_spectators)"
    ).fetchall()
    index_names = {
        row[1]
        for row in connection.execute(
            "PRAGMA index_list(campaign_spectators)"
        ).fetchall()
    }
    connection.close()

    assert "campaign_spectators" in table_names
    assert {
        "id",
        "campaign_id",
        "user_id",
        "is_active",
        "joined_at",
        "ended_at",
    }.issubset(columns)
    assert any(
        row[2] == "campaigns"
        and row[3] == "campaign_id"
        and row[4] == "id"
        and row[6] == "CASCADE"
        for row in foreign_keys
    )
    assert any(
        row[2] == "users"
        and row[3] == "user_id"
        and row[4] == "id"
        and row[6] == "RESTRICT"
        for row in foreign_keys
    )
    assert "ix_campaign_spectators_campaign_active" in index_names
    assert "ix_campaign_spectators_user_id" in index_names

    command.downgrade(config, SPECTATOR_BASE_REVISION)
    connection = sqlite3.connect(database_path)
    table_names = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    connection.close()
    assert "campaign_spectators" not in table_names

    command.upgrade(config, "head")
    connection = sqlite3.connect(database_path)
    table_names = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    connection.close()
    assert "campaign_spectators" in table_names
