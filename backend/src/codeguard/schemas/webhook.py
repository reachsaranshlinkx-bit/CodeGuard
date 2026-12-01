from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class WebhookQueueStatsResponse(BaseModel):
    """API response containing aggregate webhook queue statistics."""

    model_config = ConfigDict(extra="forbid")

    queued: int = Field(ge=0, strict=True)
    processing: int = Field(ge=0, strict=True)
    completed: int = Field(ge=0, strict=True)
    failed: int = Field(ge=0, strict=True)
    expired_processing: int = Field(ge=0, strict=True)
    total: int = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def validate_queue_counts(self) -> Self:
        """Ensure aggregate counts are internally consistent."""

        if self.expired_processing > self.processing:
            raise ValueError("expired_processing cannot exceed processing.")

        expected_total = self.queued + self.processing + self.completed + self.failed

        if self.total != expected_total:
            raise ValueError("total must equal the sum of job statuses.")

        return self
