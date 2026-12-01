from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import WebhookReviewDelivery
from codeguard.db.repositories import WebhookReviewDeliveryRepository


@pytest.fixture
def session() -> AsyncSession:
    return create_autospec(AsyncSession, instance=True)


@pytest.fixture
def delivery_record() -> WebhookReviewDelivery:
    return WebhookReviewDelivery(
        delivery_id="github-delivery-123",
        analysis_id=uuid4(),
    )


async def test_get_by_delivery_id_returns_association(
    session: AsyncSession,
    delivery_record: WebhookReviewDelivery,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = delivery_record
    session.execute.return_value = query_result

    repository = WebhookReviewDeliveryRepository(session)

    result = await repository.get_by_delivery_id("github-delivery-123")

    assert result is delivery_record
    session.execute.assert_awaited_once()


async def test_get_by_delivery_id_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = WebhookReviewDeliveryRepository(session)

    result = await repository.get_by_delivery_id("missing-delivery")

    assert result is None


async def test_associate_creates_or_updates_mapping(
    session: AsyncSession,
    delivery_record: WebhookReviewDelivery,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one.return_value = delivery_record
    session.execute.return_value = query_result

    repository = WebhookReviewDeliveryRepository(session)

    result = await repository.associate(
        delivery_id="github-delivery-123",
        analysis_id=delivery_record.analysis_id,
    )

    assert result is delivery_record

    session.execute.assert_awaited_once()

    statement = session.execute.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())

    assert "ON CONFLICT (delivery_id) DO UPDATE" in compiled.string
    assert "analysis_id" in compiled.string
    assert "updated_at" in compiled.string

    session.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "delivery_id",
    [
        "",
        " ",
        " github-delivery ",
        "x" * 256,
    ],
)
async def test_repository_rejects_invalid_delivery_id(
    session: AsyncSession,
    delivery_id: str,
) -> None:
    repository = WebhookReviewDeliveryRepository(session)

    with pytest.raises(ValueError):
        await repository.get_by_delivery_id(delivery_id)

    session.execute.assert_not_awaited()


async def test_associate_rejects_invalid_analysis_id(
    session: AsyncSession,
) -> None:
    repository = WebhookReviewDeliveryRepository(session)

    with pytest.raises(TypeError, match="analysis_id"):
        await repository.associate(
            delivery_id="github-delivery-123",
            analysis_id="not-a-uuid",  # type: ignore[arg-type]
        )

    session.execute.assert_not_awaited()
