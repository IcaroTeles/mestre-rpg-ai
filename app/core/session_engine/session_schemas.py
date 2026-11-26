"""Schemas de entrada e saida do ciclo de vida das sessoes."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.core.session_engine.session_types import CampaignSessionStatus


class CampaignSessionTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: CampaignSessionStatus


class CampaignSessionOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    campaign_id: UUID
    gm_user_id: UUID | None
    status: CampaignSessionStatus
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    paused_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None


class CampaignSessionGMSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID


class CampaignSessionGMOutput(BaseModel):
    user_id: UUID
    display_name: str
