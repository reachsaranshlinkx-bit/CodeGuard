from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from codeguard.db.base import Base
from codeguard.db.mixins import (
    CreatedAtMixin,
    UpdatedAtMixin,
    UUIDPrimaryKeyMixin,
)

if TYPE_CHECKING:
    from codeguard.db.models.analysis import Analysis


class WebhookReviewDelivery(
    UUIDPrimaryKeyMixin,
    CreatedAtMixin,
    UpdatedAtMixin,
    Base,
):
    """Associate a GitHub webhook delivery with its persisted analysis."""

    __tablename__ = "webhook_review_deliveries"

    __table_args__ = (
        CheckConstraint(
            "length(delivery_id) BETWEEN 1 AND 255",
            name="delivery_id_length",
        ),
        UniqueConstraint(
            "delivery_id",
            name="uq_webhook_review_deliveries_delivery_id",
        ),
        UniqueConstraint(
            "analysis_id",
            name="uq_webhook_review_deliveries_analysis_id",
        ),
    )

    delivery_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    analysis_id: Mapped[UUID] = mapped_column(
        ForeignKey("analyses.id", ondelete="RESTRICT"),
        nullable=False,
    )

    analysis: Mapped[Analysis] = relationship(
        "Analysis",
        back_populates="webhook_delivery",
    )
