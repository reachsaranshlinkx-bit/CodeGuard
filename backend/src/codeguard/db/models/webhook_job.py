from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from codeguard.db.base import Base
from codeguard.db.mixins import (
    CreatedAtMixin,
    UpdatedAtMixin,
    UUIDPrimaryKeyMixin,
)


class WebhookJobRecord(
    UUIDPrimaryKeyMixin,
    CreatedAtMixin,
    UpdatedAtMixin,
    Base,
):
    """Persisted PostgreSQL webhook review job."""

    __tablename__ = "webhook_jobs"

    __table_args__ = (
        CheckConstraint(
            "length(delivery_id) BETWEEN 1 AND 255",
            name="delivery_id_length",
        ),
        CheckConstraint(
            "length(event) > 0",
            name="event_nonempty",
        ),
        CheckConstraint(
            "length(action) > 0",
            name="action_nonempty",
        ),
        CheckConstraint(
            "length(owner) > 0",
            name="owner_nonempty",
        ),
        CheckConstraint(
            "length(repo) > 0",
            name="repo_nonempty",
        ),
        CheckConstraint(
            "pull_number >= 1",
            name="pull_number_positive",
        ),
        CheckConstraint(
            "status IN ('queued', 'processing', 'completed', 'failed')",
            name="status",
        ),
        CheckConstraint(
            "attempts >= 0",
            name="attempts_nonnegative",
        ),
        CheckConstraint(
            """
            (
                status = 'processing'
                AND lease_expires_at IS NOT NULL
            )
            OR (
                status <> 'processing'
                AND lease_expires_at IS NULL
            )
            """,
            name="lease_state",
        ),
        UniqueConstraint(
            "delivery_id",
            name="uq_webhook_jobs_delivery_id",
        ),
        Index(
            "ix_webhook_jobs_queued_available",
            "available_at",
            "created_at",
            postgresql_where=text("status = 'queued'"),
        ),
        Index(
            "ix_webhook_jobs_expired_lease",
            "lease_expires_at",
            "created_at",
            postgresql_where=text("status = 'processing'"),
        ),
    )

    delivery_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    event: Mapped[str] = mapped_column(
        String(),
        nullable=False,
    )

    action: Mapped[str] = mapped_column(
        String(),
        nullable=False,
    )

    owner: Mapped[str] = mapped_column(
        String(),
        nullable=False,
    )

    repo: Mapped[str] = mapped_column(
        String(),
        nullable=False,
    )

    pull_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=text("'queued'"),
    )

    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )

    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    last_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
