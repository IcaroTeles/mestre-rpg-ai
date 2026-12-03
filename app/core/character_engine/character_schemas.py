"""Schemas de entrada e saida para perfis mecanicos de personagens."""

from datetime import datetime
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class CharacterCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    level: int = Field(strict=True, ge=1, le=20)
    strength: int = Field(strict=True, ge=1, le=30)
    dexterity: int = Field(strict=True, ge=1, le=30)
    constitution: int = Field(strict=True, ge=1, le=30)
    intelligence: int = Field(strict=True, ge=1, le=30)
    wisdom: int = Field(strict=True, ge=1, le=30)
    charisma: int = Field(strict=True, ge=1, le=30)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("O nome do personagem nao pode ser vazio")
        return normalized


class CharacterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    level: int | None = Field(default=None, strict=True, ge=1, le=20)
    strength: int | None = Field(default=None, strict=True, ge=1, le=30)
    dexterity: int | None = Field(default=None, strict=True, ge=1, le=30)
    constitution: int | None = Field(default=None, strict=True, ge=1, le=30)
    intelligence: int | None = Field(default=None, strict=True, ge=1, le=30)
    wisdom: int | None = Field(default=None, strict=True, ge=1, le=30)
    charisma: int | None = Field(default=None, strict=True, ge=1, le=30)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("O nome do personagem nao pode ser vazio")
        return normalized

    @model_validator(mode="after")
    def require_changes(self) -> "CharacterUpdate":
        if not self.model_fields_set:
            raise ValueError("Informe ao menos um campo para atualizar")
        if any(getattr(self, field_name) is None for field_name in self.model_fields_set):
            raise ValueError("Campos enviados para atualizacao nao podem ser nulos")
        return self


class CharacterOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    campaign_id: UUID
    player_user_id: UUID
    name: str
    level: int
    strength: int
    dexterity: int
    constitution: int
    intelligence: int
    wisdom: int
    charisma: int
    created_at: datetime
    updated_at: datetime
