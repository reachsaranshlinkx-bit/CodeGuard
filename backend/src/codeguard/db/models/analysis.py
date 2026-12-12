from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from codeguard.db.base import Base
from codeguard.db.mixins import (
    CreatedAtMixin,
    UpdatedAtMixin,
    UUIDPrimaryKeyMixin,
)

if TYPE_CHECKING:
    from codeguard.db.models.ai_review_assessment import AIReviewAssessment
    from codeguard.db.models.finding import Finding
    from codeguard.db.models.pull_request import PullRequest
    from codeguard.db.models.webhook_review_delivery import WebhookReviewDelivery


class Analysis(
    UUIDPrimaryKeyMixin,
    CreatedAtMixin,
    UpdatedAtMixin,
    Base,
):
    """One historical execution of a pull-request analysis."""

    __tablename__ = "analyses"

    __table_args__ = (
        CheckConstraint(
            "status IN "
            "('queued', 'running', 'succeeded', 'partial', 'failed', 'cancelled')",
            name="status",
        ),
        CheckConstraint(
            "trigger_source IN ('manual', 'webhook', 'system', 'legacy')",
            name="trigger_source",
        ),
        CheckConstraint(
            """
            (
                requester_github_user_id IS NULL
                AND requester_github_login IS NULL
            )
            OR (
                requester_github_user_id IS NOT NULL
                AND requester_github_login IS NOT NULL
            )
            """,
            name="requester_identity_pair",
        ),
        CheckConstraint(
            """
            (
                trigger_source = 'manual'
                AND requester_github_user_id IS NOT NULL
                AND requester_github_login IS NOT NULL
            )
            OR (
                trigger_source IN ('webhook', 'system', 'legacy')
                AND requester_github_user_id IS NULL
                AND requester_github_login IS NULL
            )
            """,
            name="trigger_source_identity",
        ),
        CheckConstraint(
            """
            prepared_review_comments IS NULL
            OR jsonb_typeof(prepared_review_comments) = 'array'
            """,
            name="prepared_review_comments_array",
        ),
        CheckConstraint(
            "files_analyzed >= 0",
            name="files_analyzed_nonnegative",
        ),
        CheckConstraint(
            "length(head_sha) BETWEEN 1 AND 64",
            name="head_sha_length",
        ),
        CheckConstraint(
            "length(base_sha) BETWEEN 1 AND 64",
            name="base_sha_length",
        ),
        CheckConstraint(
            """
            (
                status = 'queued'
                AND started_at IS NULL
                AND completed_at IS NULL
            )
            OR (
                status = 'running'
                AND started_at IS NOT NULL
                AND completed_at IS NULL
            )
            OR (
                status IN ('succeeded', 'partial')
                AND started_at IS NOT NULL
                AND completed_at IS NOT NULL
            )
            OR (
                status IN ('failed', 'cancelled')
                AND completed_at IS NOT NULL
            )
            """,
            name="lifecycle_timestamps",
        ),
        CheckConstraint(
            """
            started_at IS NULL
            OR completed_at IS NULL
            OR completed_at >= started_at
            """,
            name="completed_after_started",
        ),
        CheckConstraint(
            "jsonb_typeof(files_with_unavailable_mapping) = 'array'",
            name="unavailable_mapping_array",
        ),
        CheckConstraint(
            """
            repository_context IS NULL
            OR jsonb_typeof(repository_context) = 'object'
            """,
            name="repository_context_object",
        ),
        CheckConstraint(
            """
            ai_execution_telemetry IS NULL
            OR jsonb_typeof(ai_execution_telemetry) = 'object'
            """,
            name="ai_execution_telemetry_object",
        ),
        Index(
            "ix_analyses_pull_request_id_created_at",
            "pull_request_id",
            text("created_at DESC"),
        ),
        Index(
            "ix_analyses_pull_request_id_head_sha",
            "pull_request_id",
            "head_sha",
        ),
        Index(
            "ix_analyses_requester_created_at",
            "requester_github_user_id",
            text("created_at DESC"),
            postgresql_where=text("requester_github_user_id IS NOT NULL"),
        ),
    )

    prepared_review_comments: Mapped[list[dict[str, object]] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    webhook_delivery: Mapped[WebhookReviewDelivery | None] = relationship(
        "WebhookReviewDelivery",
        back_populates="analysis",
        uselist=False,
    )

    pull_request_id: Mapped[UUID] = mapped_column(
        ForeignKey("pull_requests.id", ondelete="RESTRICT"),
        nullable=False,
    )

    findings: Mapped[list[Finding]] = relationship(
        "Finding",
        back_populates="analysis",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    head_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    base_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    repository_owner_login: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    repository_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    pull_request_title: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    ai_review_assessments: Mapped[list[AIReviewAssessment]] = relationship(
        "AIReviewAssessment",
        back_populates="analysis",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    pull_request_html_url: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    lease_token: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=True,
    )

    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    files_analyzed: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    files_with_unavailable_mapping: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )

    repository_context: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    ai_review_summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    ai_execution_telemetry: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    pull_request: Mapped[PullRequest] = relationship(
        "PullRequest",
        back_populates="analyses",
    )

    requester_github_user_id: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    requester_github_login: Mapped[str | None] = mapped_column(
        String(39),
        nullable=True,
    )

    trigger_source: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="legacy",
    )
