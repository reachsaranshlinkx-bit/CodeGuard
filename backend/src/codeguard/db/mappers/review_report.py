from collections.abc import Sequence

from codeguard.db.mappers.ai_review_assessment import (
    map_persisted_ai_review_assessments,
)
from codeguard.db.mappers.finding import map_persisted_review_findings
from codeguard.db.models import (
    AIReviewAssessment,
    Analysis,
    Finding,
    PullRequest,
)
from codeguard.review.finding_models import ReviewReport


def map_persisted_review_report(
    *,
    analysis: Analysis,
    pull_request: PullRequest,
    findings: Sequence[Finding],
    ai_assessments: Sequence[AIReviewAssessment],
) -> ReviewReport:
    """Reconstruct a complete review report from persisted database records."""

    if analysis.pull_request_id != pull_request.id:
        raise ValueError("Analysis does not belong to the supplied pull request.")

    if analysis.status not in {"succeeded", "partial"}:
        raise ValueError("Only successfully completed analyses can be reconstructed.")

    if any(record.analysis_id != analysis.id for record in findings):
        raise ValueError("Finding records do not all belong to the supplied analysis.")

    if any(record.analysis_id != analysis.id for record in ai_assessments):
        raise ValueError(
            "AI assessment records do not all belong to the supplied analysis."
        )

    return ReviewReport(
        owner=analysis.repository_owner_login,
        repo=analysis.repository_name,
        pull_number=pull_request.number,
        title=analysis.pull_request_title,
        html_url=analysis.pull_request_html_url,
        head_sha=analysis.head_sha,
        findings=map_persisted_review_findings(findings),
        files_analyzed=analysis.files_analyzed,
        files_with_unavailable_mapping=tuple(analysis.files_with_unavailable_mapping),
        ai_review_summary=analysis.ai_review_summary,
        ai_assessments=map_persisted_ai_review_assessments(ai_assessments),
    )
