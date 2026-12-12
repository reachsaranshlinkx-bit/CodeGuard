from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from codeguard.api.dependencies import (
    get_review_history_service,
    require_api_key,
)
from codeguard.api.identity import (
    GitHubPrincipal,
    require_github_identity,
)
from codeguard.review.finding_models import ReviewReport
from codeguard.schemas.history import (
    ReviewHistoryDetailResponse,
    ReviewHistoryItemResponse,
    ReviewHistoryPageResponse,
    ReviewHistoryStatus,
)
from codeguard.schemas.review import (
    AIFindingCandidateResponse,
    AIReviewAssessmentResponse,
    EvidenceMatchResponse,
    ReviewFindingResponse,
    ReviewResponse,
    SeverityCountsResponse,
)
from codeguard.services.review_history import ReviewHistoryService

router = APIRouter(
    prefix="/api/v1",
    tags=["review-history"],
)


def build_review_response(report: ReviewReport) -> ReviewResponse:
    """Convert a persisted domain report into its API representation."""

    return ReviewResponse(
        owner=report.owner,
        repo=report.repo,
        pull_number=report.pull_number,
        title=report.title,
        html_url=report.html_url,
        head_sha=report.head_sha,
        findings=tuple(
            ReviewFindingResponse.model_validate(asdict(finding))
            for finding in report.findings
        ),
        files_analyzed=report.files_analyzed,
        files_with_unavailable_mapping=(report.files_with_unavailable_mapping),
        total_findings=report.total_findings,
        severity_counts=SeverityCountsResponse.model_validate(report.severity_counts),
        repository_context=None,
        ai_review_summary=report.ai_review_summary,
        ai_assessments=tuple(
            AIReviewAssessmentResponse(
                candidate=AIFindingCandidateResponse.model_validate(
                    assessment.candidate.model_dump(mode="python")
                ),
                evidence_match=EvidenceMatchResponse(
                    status=assessment.evidence_match.status,
                    reason=assessment.evidence_match.reason,
                    file_path=assessment.evidence_match.file_path,
                    line_number=assessment.evidence_match.line_number,
                    location_reason=(assessment.evidence_match.location_reason),
                ),
            )
            for assessment in report.ai_assessments
        ),
    )


@router.get(
    "/reviews/history",
    response_model=ReviewHistoryPageResponse,
    dependencies=[Depends(require_api_key)],
)
async def get_review_history(
    principal: Annotated[
        GitHubPrincipal,
        Depends(require_github_identity),
    ],
    history_service: Annotated[
        ReviewHistoryService,
        Depends(get_review_history_service),
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    status_filter: Annotated[
        ReviewHistoryStatus | None,
        Query(alias="status"),
    ] = None,
) -> ReviewHistoryPageResponse:
    """Return paginated historical review analyses."""

    page = await history_service.list_recent(
        requester_github_user_id=principal.github_user_id,
        limit=limit,
        offset=offset,
        status=status_filter,
    )

    return ReviewHistoryPageResponse(
        items=tuple(
            ReviewHistoryItemResponse.model_validate(item) for item in page.items
        ),
        total=page.total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/reviews/history/{analysis_id}",
    response_model=ReviewHistoryDetailResponse,
    dependencies=[Depends(require_api_key)],
)
async def get_review_history_detail(
    analysis_id: UUID,
    principal: Annotated[
        GitHubPrincipal,
        Depends(require_github_identity),
    ],
    history_service: Annotated[
        ReviewHistoryService,
        Depends(get_review_history_service),
    ],
) -> ReviewHistoryDetailResponse:
    """Return one historical analysis and its reconstructed report."""

    detail = await history_service.get_detail(
        analysis_id,
        requester_github_user_id=principal.github_user_id,
    )

    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review history entry not found.",
        )

    return ReviewHistoryDetailResponse(
        item=ReviewHistoryItemResponse.model_validate(detail.item),
        report=(
            None if detail.report is None else build_review_response(detail.report)
        ),
    )
