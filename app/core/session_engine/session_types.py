"""Tipos compartilhados pelo ciclo de vida das sessoes."""

from enum import StrEnum


class CampaignSessionStatus(StrEnum):
    SCHEDULED = "SCHEDULED"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


ALLOWED_SESSION_TRANSITIONS = {
    CampaignSessionStatus.SCHEDULED: frozenset(
        {
            CampaignSessionStatus.ACTIVE,
            CampaignSessionStatus.CANCELLED,
        }
    ),
    CampaignSessionStatus.ACTIVE: frozenset(
        {
            CampaignSessionStatus.PAUSED,
            CampaignSessionStatus.COMPLETED,
            CampaignSessionStatus.CANCELLED,
        }
    ),
    CampaignSessionStatus.PAUSED: frozenset(
        {
            CampaignSessionStatus.ACTIVE,
            CampaignSessionStatus.COMPLETED,
            CampaignSessionStatus.CANCELLED,
        }
    ),
    CampaignSessionStatus.COMPLETED: frozenset(),
    CampaignSessionStatus.CANCELLED: frozenset(),
}
