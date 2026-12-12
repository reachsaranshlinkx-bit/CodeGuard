from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from codeguard.schemas.review import ReviewResponse

ReviewHistoryStatus = Literal[
    "queued",
    "running",
    "succeeded",
    "partial",
    "failed",
    "cancelled",
]


class ReviewHistoryItemResponse(BaseModel):
    """API representation of one historical analysis."""

    model_config = ConfigDict(
        extra="forbid",
        from_attributes=True,
        str_strip_whitespace=True,
    )

    analysis_id: UUID
    owner: str = Field(min_length=1)
    repo: str = Field(min_length=1)
    pull_number: int = Field(gt=0)
    title: str = Field(min_length=1)
    html_url: str = Field(min_length=1)
    head_sha: str = Field(min_length=1)
    status: ReviewHistoryStatus
    files_analyzed: int = Field(ge=0)
    total_findings: int = Field(ge=0)
    created_at: datetime
    completed_at: datetime | None = None


class ReviewHistoryPageResponse(BaseModel):
    """Paginated response containing historical analyses."""

    model_config = ConfigDict(extra="forbid")

    items: tuple[ReviewHistoryItemResponse, ...]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)


class ReviewHistoryDetailResponse(BaseModel):
    """Detailed historical analysis and reconstructed report."""

    model_config = ConfigDict(extra="forbid")

    item: ReviewHistoryItemResponse
    report: ReviewResponse | None = None
