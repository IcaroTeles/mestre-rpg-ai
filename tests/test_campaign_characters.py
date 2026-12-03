import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.routes.auth import router as auth_router
from app.api.routes.characters import router as characters_router
from app.core.auth_engine.auth_service import AuthService
from app.core.campaign_engine.campaign_service import CampaignService
from app.core.campaign_engine.campaign_types import (
    CampaignDuration,
    CampaignFrequency,
)
from app.core.character_engine.character_schemas import CharacterCreate
from app.core.character_engine.character_service import (
    CharacterConflictError,
    CharacterForbiddenError,
    CharacterLimitReachedError,
    CharacterService,
)
from app.core.database import DatabaseManager
from app.core.database_models import (
    CampaignCharacter,
    CampaignParticipant,
    CampaignSpectator,
    User,
)
from app.core.user_engine.user_schemas import UserCreate
from app.core.user_engine.user_service import UserService


ORIGIN = "http://127.0.0.1:8000"
CHARACTER_BASE_REVISION = "d2e8a61b4c90"


@pytest.fixture
def database(tmp_path):
    database_path = tmp_path / "campaign_characters.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")
    manager = DatabaseManager(database_url)
    yield manager
    manager.dispose()


def create_api_app(database):
    test_app = FastAPI()
    test_app.state.database = database
    test_app.state.settings = SimpleNamespace(
        environment="test",
        get_trusted_origins=lambda: (ORIGIN,),
    )
    test_app.include_router(auth_router)
    test_app.include_router(characters_router)
    return test_app


def create_user(database, username):
    return UserService(database).create(
        UserCreate(
            username=username,
            email=f"{username}@example.com",
            display_name=username.title(),
        )
    )


def create_campaign(database, owner, name="Character Campaign"):
    return CampaignService(database).create(
        owner.id,
        {
            "name": name,
            "duration_category": CampaignDuration.MEDIUM,
            "frequency": CampaignFrequency.WEEKLY,
        },
    )


def add_player(database, campaign_id, player):
    with database.transaction_scope() as session:
        session.add(
            CampaignParticipant(
                campaign_id=campaign_id,
                user_id=player.id,
            )
        )


def add_spectator(database, campaign_id, spectator):
    with database.transaction_scope() as session:
        session.add(
            CampaignSpectator(
                campaign_id=campaign_id,
                user_id=spectator.id,
            )
        )


def authenticate(client, database, user):
    token, csrf_token, _, _ = AuthService(database).create_session(user.id)
    client.cookies.set("mestre_session", token)
    return {
        "Origin": ORIGIN,
        "X-CSRF-Token": csrf_token,
    }


def character_data(**overrides):
    data = {
        "name": "Mira",
        "level": 1,
        "strength": 10,
        "dexterity": 12,
        "constitution": 14,
        "intelligence": 16,
        "wisdom": 18,
        "charisma": 20,
    }
    data.update(overrides)
    return data


def create_character(database, campaign_id, player, **overrides):
    return CharacterService(database).create(
        player.id,
        campaign_id,
        character_data(**overrides),
    )


def test_player_can_create_and_edit_own_character_without_body_identity(
    database,
):
    owner = create_user(database, "profileowner")
    player = create_user(database, "profileplayer")
    campaign = create_campaign(database, owner)
    add_player(database, campaign.id, player)
    client = TestClient(create_api_app(database))
    player_headers = authenticate(client, database, player)

    spoofed = client.post(
        f"/api/campaigns/{campaign.id}/characters",
        headers=player_headers,
        json=character_data(player_user_id=str(owner.id)),
    )
    assert spoofed.status_code == 422

    created = client.post(
        f"/api/campaigns/{campaign.id}/characters",
        headers=player_headers,
        json=character_data(),
    )
    assert created.status_code == 201
    profile = created.json()
    assert profile["player_user_id"] == str(player.id)
    assert profile["campaign_id"] == str(campaign.id)
    assert profile["level"] == 1
    assert profile["strength"] == 10
    assert "armor_class" not in profile
    assert "hit_points" not in profile

    owner_headers = authenticate(client, database, owner)
    assert client.patch(
        f"/api/campaigns/{campaign.id}/characters/{profile['id']}",
        headers=owner_headers,
        json={"level": 5},
    ).status_code == 403

    player_headers = authenticate(client, database, player)
    updated = client.patch(
        f"/api/campaigns/{campaign.id}/characters/{profile['id']}",
        headers=player_headers,
        json={"level": 5, "strength": 18},
    )
    assert updated.status_code == 200
    assert updated.json()["level"] == 5
    assert updated.json()["strength"] == 18

    duplicate = client.post(
        f"/api/campaigns/{campaign.id}/characters",
        headers=player_headers,
        json=character_data(name="Second character"),
    )
    assert duplicate.status_code == 409
    invalid_update = client.patch(
        f"/api/campaigns/{campaign.id}/characters/{profile['id']}",
        headers=player_headers,
        json={"level": 21},
    )
    assert invalid_update.status_code == 422


def test_owner_player_and_spectator_can_read_but_campaign_access_is_scoped(
    database,
):
    owner = create_user(database, "readprofileowner")
    other_owner = create_user(database, "readprofileother")
    player = create_user(database, "readprofileplayer")
    spectator = create_user(database, "readprofilespectator")
    outsider = create_user(database, "readprofileoutsider")
    admin = create_user(database, "readprofileadmin")
    campaign = create_campaign(database, owner)
    other_campaign = create_campaign(database, other_owner, "Other Campaign")
    add_player(database, campaign.id, player)
    add_spectator(database, campaign.id, spectator)
    with database.transaction_scope() as session:
        session.get(User, admin.id).is_admin = True
    profile = create_character(database, campaign.id, player)

    client = TestClient(create_api_app(database))
    for reader in (owner, player, spectator):
        headers = authenticate(client, database, reader)
        listed = client.get(
            f"/api/campaigns/{campaign.id}/characters",
            headers=headers,
        )
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()] == [str(profile.id)]
        detailed = client.get(
            f"/api/campaigns/{campaign.id}/characters/{profile.id}",
            headers=headers,
        )
        assert detailed.status_code == 200

    owner_headers = authenticate(client, database, owner)
    spectator_headers = authenticate(client, database, spectator)
    for headers in (owner_headers, spectator_headers):
        assert client.post(
            f"/api/campaigns/{campaign.id}/characters",
            headers=headers,
            json=character_data(),
        ).status_code == 403
        assert client.patch(
            f"/api/campaigns/{campaign.id}/characters/{profile.id}",
            headers=headers,
            json={"level": 2},
        ).status_code == 403

    for forbidden_reader in (outsider, admin):
        headers = authenticate(client, database, forbidden_reader)
        assert client.get(
            f"/api/campaigns/{campaign.id}/characters",
            headers=headers,
        ).status_code == 403

    other_owner_headers = authenticate(client, database, other_owner)
    assert client.get(
        f"/api/campaigns/{other_campaign.id}/characters",
        headers=other_owner_headers,
    ).json() == []
    assert client.get(
        f"/api/campaigns/{other_campaign.id}/characters/{profile.id}",
        headers=other_owner_headers,
    ).status_code == 404


def test_inactive_player_and_other_members_cannot_take_over_profile(database):
    owner = create_user(database, "inactiveprofileowner")
    player = create_user(database, "inactiveprofileplayer")
    other_player = create_user(database, "otherprofileplayer")
    spectator = create_user(database, "profilespectator")
    outsider = create_user(database, "profileoutsider")
    campaign = create_campaign(database, owner)
    add_player(database, campaign.id, player)
    add_player(database, campaign.id, other_player)
    add_spectator(database, campaign.id, spectator)
    profile = create_character(database, campaign.id, player)
    service = CharacterService(database)

    with database.transaction_scope() as session:
        participant = session.scalar(
            select(CampaignParticipant).where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.user_id == player.id,
            )
        )
        participant.is_active = False

    for actor in (player, other_player, owner, spectator):
        with pytest.raises(CharacterForbiddenError):
            service.update(
                actor.id,
                campaign.id,
                profile.id,
                {"level": 2},
            )
    with pytest.raises(CharacterForbiddenError):
        service.create(owner.id, campaign.id, character_data())
    with pytest.raises(CharacterForbiddenError):
        service.list_for_campaign(outsider.id, campaign.id)

    assert service.get(owner.id, campaign.id, profile.id).id == profile.id
    with database.session_scope() as session:
        stored = session.get(CampaignCharacter, profile.id)
        assert stored.player_user_id == player.id
        assert stored.level == 1


def test_database_constraints_duplicate_and_campaign_character_limit(database):
    owner = create_user(database, "limitprofileowner")
    players = [create_user(database, f"limitprofile{index}") for index in range(5)]
    campaign = create_campaign(database, owner)
    for player in players[:4]:
        add_player(database, campaign.id, player)
        create_character(database, campaign.id, player)

    with pytest.raises(CharacterConflictError):
        create_character(database, campaign.id, players[0], name="Duplicate")

    UserService(database).deactivate(players[0].id)
    add_player(database, campaign.id, players[4])
    with pytest.raises(CharacterLimitReachedError):
        create_character(database, campaign.id, players[4])

    with database.session_scope() as session:
        assert session.scalar(
            select(func.count())
            .select_from(CampaignCharacter)
            .where(CampaignCharacter.campaign_id == campaign.id)
        ) == 4
        assert session.scalar(
            select(func.count())
            .select_from(CampaignParticipant)
            .where(
                CampaignParticipant.campaign_id == campaign.id,
                CampaignParticipant.is_active.is_(True),
            )
        ) == 4
        inactive_profile_id = session.scalar(
            select(CampaignCharacter.id).where(
                CampaignCharacter.player_user_id == players[0].id
            )
        )
        assert session.get(
            CampaignCharacter,
            inactive_profile_id,
        ).player_user_id == players[0].id

    valid_boundary = CharacterCreate.model_validate(
        character_data(
            level=20,
            strength=1,
            dexterity=30,
            constitution=1,
            intelligence=30,
            wisdom=1,
            charisma=30,
        )
    )
    assert valid_boundary.level == 20
    for invalid_data in (
        character_data(level=0),
        character_data(level=21),
        character_data(strength=0),
        character_data(dexterity=31),
    ):
        with pytest.raises(ValidationError):
            CharacterCreate.model_validate(invalid_data)

    invalid_values = [
        ("level", 0),
        ("level", 21),
        ("strength", 0),
        ("strength", 31),
        ("dexterity", 0),
        ("dexterity", 31),
        ("constitution", 0),
        ("constitution", 31),
        ("intelligence", 0),
        ("intelligence", 31),
        ("wisdom", 0),
        ("wisdom", 31),
        ("charisma", 0),
        ("charisma", 31),
    ]
    for field_name, invalid_value in invalid_values:
        values = character_data()
        values[field_name] = invalid_value
        with pytest.raises(IntegrityError):
            with database.transaction_scope() as session:
                session.add(
                    CampaignCharacter(
                        id=uuid4(),
                        campaign_id=campaign.id,
                        player_user_id=players[4].id,
                        **values,
                    )
                )

    with pytest.raises(IntegrityError):
        with database.transaction_scope() as session:
            session.add(
                CampaignCharacter(
                    id=uuid4(),
                    campaign_id=campaign.id,
                    player_user_id=players[1].id,
                    **character_data(),
                )
            )


def test_concurrent_character_creation_never_exceeds_four_per_campaign(database):
    owner = create_user(database, "raceprofileowner")
    players = [create_user(database, f"raceprofile{index}") for index in range(5)]
    campaign = create_campaign(database, owner)
    for player in players[:4]:
        add_player(database, campaign.id, player)
    create_character(database, campaign.id, players[0])
    UserService(database).deactivate(players[0].id)
    add_player(database, campaign.id, players[4])
    create_character(database, campaign.id, players[1])
    create_character(database, campaign.id, players[2])

    barrier = Barrier(2)

    def create_racing_profile(player):
        barrier.wait(timeout=10)
        try:
            create_character(database, campaign.id, player)
            return "created"
        except CharacterLimitReachedError:
            return "limit"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(create_racing_profile, players[3:5])
        )

    assert outcomes.count("created") == 1
    assert outcomes.count("limit") == 1
    with database.session_scope() as session:
        assert session.scalar(
            select(func.count())
            .select_from(CampaignCharacter)
            .where(CampaignCharacter.campaign_id == campaign.id)
        ) == 4


def _migration_config(database_path):
    database_url = f"sqlite:///{database_path.as_posix()}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    return config, database_url


def test_character_migration_constraints_upgrade_and_empty_downgrade(tmp_path):
    database_path = tmp_path / "character_migration.db"
    config, _ = _migration_config(database_path)
    command.upgrade(config, CHARACTER_BASE_REVISION)
    command.upgrade(config, "head")

    connection = sqlite3.connect(database_path)
    columns = {
        row[1]: row[2].upper()
        for row in connection.execute(
            "PRAGMA table_info(campaign_characters)"
        ).fetchall()
    }
    foreign_keys = connection.execute(
        "PRAGMA foreign_key_list(campaign_characters)"
    ).fetchall()
    index_names = {
        row[1]
        for row in connection.execute(
            "PRAGMA index_list(campaign_characters)"
        ).fetchall()
    }
    table_sql = connection.execute(
        "SELECT sql FROM sqlite_master "
        "WHERE type='table' AND name='campaign_characters'"
    ).fetchone()[0]
    connection.close()

    assert columns["level"] == "INTEGER"
    assert all(
        columns[field] == "INTEGER"
        for field in (
            "strength",
            "dexterity",
            "constitution",
            "intelligence",
            "wisdom",
            "charisma",
        )
    )
    assert {
        "ix_campaign_characters_campaign_id",
        "ix_campaign_characters_player_user_id",
    }.issubset(index_names)
    assert any(
        row[2] == "campaigns"
        and row[3] == "campaign_id"
        and row[6] == "RESTRICT"
        for row in foreign_keys
    )
    assert any(
        row[2] == "users"
        and row[3] == "player_user_id"
        and row[6] == "RESTRICT"
        for row in foreign_keys
    )
    assert "ck_campaign_characters_level_range" in table_sql
    assert "ck_campaign_characters_ability_scores_range" in table_sql
    assert "uq_campaign_characters_campaign_player" in table_sql

    command.downgrade(config, CHARACTER_BASE_REVISION)
    connection = sqlite3.connect(database_path)
    character_table = connection.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type='table' AND name='campaign_characters'"
    ).fetchone()
    connection.close()
    assert character_table is None

    command.upgrade(config, "head")
    connection = sqlite3.connect(database_path)
    character_table = connection.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type='table' AND name='campaign_characters'"
    ).fetchone()
    connection.close()
    assert character_table is not None


def test_character_migration_refuses_downgrade_with_existing_profiles(
    database,
):
    owner = create_user(database, "downgradeprofileowner")
    player = create_user(database, "downgradeprofileplayer")
    campaign = create_campaign(database, owner)
    add_player(database, campaign.id, player)
    profile = create_character(database, campaign.id, player)
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database.database_url)

    with pytest.raises(
        RuntimeError,
        match="Cannot downgrade while campaign character profiles exist",
    ):
        command.downgrade(config, CHARACTER_BASE_REVISION)

    with database.session_scope() as session:
        stored = session.get(CampaignCharacter, profile.id)
        assert stored is not None
        assert stored.player_user_id == player.id
