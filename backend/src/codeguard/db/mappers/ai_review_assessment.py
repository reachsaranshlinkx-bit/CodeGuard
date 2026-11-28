from collections.abc import Sequence
from uuid import UUID

from codeguard.ai.engine import AIReviewFindingAssessment
from codeguard.db.models import AIReviewAssessment


def map_ai_review_assessments(
    analysis_id: UUID,
    assessments: Sequence[AIReviewFindingAssessment],
) -> list[AIReviewAssessment]:
    """Map AI candidates and their independent evidence results to ORM records."""

    if len(assessments) > 50:
        raise ValueError("An analysis cannot contain more than 50 AI assessments.")

    records: list[AIReviewAssessment] = []
    for candidate_index, assessment in enumerate(assessments):
        candidate = assessment.candidate
        evidence_match = assessment.evidence_match
        records.append(
            AIReviewAssessment(
                analysis_id=analysis_id,
                candidate_index=candidate_index,
                title=candidate.title,
                severity=candidate.severity,
                confidence=candidate.confidence,
                file_path=candidate.file_path,
                line_number=candidate.line_number,
                problem=candidate.problem,
                evidence=candidate.evidence,
                why_it_matters=candidate.why_it_matters,
                suggested_fix=candidate.suggested_fix,
                recommended_validation=candidate.recommended_validation,
                evidence_match_status=evidence_match.status.value,
                evidence_match_reason=evidence_match.reason.value,
                location_reason=(
                    evidence_match.location_reason.value
                    if evidence_match.location_reason is not None
                    else None
                ),
            )
        )

    return records
