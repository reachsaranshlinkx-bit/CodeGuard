"""add analysis ownership and trigger source

Revision ID: dca463238940
Revises: 7b204988907e
Create Date: 2026-12-11 12:27:24.597322

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "dca463238940"
down_revision: str | Sequence[str] | None = "7b204988907e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "analyses",
        sa.Column(
            "requester_github_user_id",
            sa.String(length=20),
            nullable=True,
        ),
    )

    op.add_column(
        "analyses",
        sa.Column(
            "requester_github_login",
            sa.String(length=39),
            nullable=True,
        ),
    )

    op.add_column(
        "analyses",
        sa.Column(
            "trigger_source",
            sa.String(length=16),
            server_default=sa.text("'legacy'"),
            nullable=False,
        ),
    )

    op.create_check_constraint(
        op.f("ck_analyses_trigger_source"),
        "analyses",
        "trigger_source IN ('manual', 'webhook', 'system', 'legacy')",
    )

    op.create_check_constraint(
        op.f("ck_analyses_requester_identity_pair"),
        "analyses",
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
    )

    op.create_check_constraint(
        op.f("ck_analyses_trigger_source_identity"),
        "analyses",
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
    )

    op.create_index(
        "ix_analyses_requester_created_at",
        "analyses",
        [
            "requester_github_user_id",
            sa.text("created_at DESC"),
        ],
        unique=False,
        postgresql_where=sa.text("requester_github_user_id IS NOT NULL"),
    )

    op.alter_column(
        "analyses",
        "trigger_source",
        server_default=None,
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_index(
        "ix_analyses_requester_created_at",
        table_name="analyses",
    )

    op.drop_constraint(
        op.f("ck_analyses_trigger_source_identity"),
        "analyses",
        type_="check",
    )

    op.drop_constraint(
        op.f("ck_analyses_requester_identity_pair"),
        "analyses",
        type_="check",
    )

    op.drop_constraint(
        op.f("ck_analyses_trigger_source"),
        "analyses",
        type_="check",
    )

    op.drop_column("analyses", "trigger_source")
    op.drop_column("analyses", "requester_github_login")
    op.drop_column("analyses", "requester_github_user_id")
