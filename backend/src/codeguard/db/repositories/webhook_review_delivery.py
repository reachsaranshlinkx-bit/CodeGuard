from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import WebhookReviewDelivery


class WebhookReviewDeliveryRepository:
    """Persist webhook delivery-to-analysis associations.

    Transaction ownership remains with the application service.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _validate_delivery_id(delivery_id: str) -> None:
        """Validate a GitHub webhook delivery identifier."""

        if not isinstance(delivery_id, str):
            raise TypeError("delivery_id must be a string.")

        if not delivery_id or not delivery_id.strip():
            raise ValueError("delivery_id must not be empty.")

        if delivery_id != delivery_id.strip():
            raise ValueError("delivery_id must not contain surrounding whitespace.")

        if len(delivery_id) > 255:
            raise ValueError("delivery_id must not exceed 255 characters.")

    async def get_by_delivery_id(
        self,
        delivery_id: str,
    ) -> WebhookReviewDelivery | None:
        """Retrieve an analysis association by GitHub delivery ID."""

        self._validate_delivery_id(delivery_id)

        statement = select(WebhookReviewDelivery).where(
            WebhookReviewDelivery.delivery_id == delivery_id
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def associate(
        self,
        *,
        delivery_id: str,
        analysis_id: UUID,
    ) -> WebhookReviewDelivery:
        """Atomically create or update a delivery-to-analysis association.

        Repeated calls for the same delivery ID update its analysis attempt.
        The caller owns the surrounding transaction.
        """

        self._validate_delivery_id(delivery_id)

        if not isinstance(analysis_id, UUID):
            raise TypeError("analysis_id must be a UUID.")

        statement = (
            insert(WebhookReviewDelivery)
            .values(
                delivery_id=delivery_id,
                analysis_id=analysis_id,
            )
            .on_conflict_do_update(
                index_elements=[WebhookReviewDelivery.delivery_id],
                set_={
                    "analysis_id": analysis_id,
                    "updated_at": func.now(),
                },
            )
            .returning(WebhookReviewDelivery)
        )

        result = await self._session.execute(statement)

        return result.scalar_one()
