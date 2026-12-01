from collections.abc import Sequence
from uuid import UUID

from codeguard.ai.contracts import AIFindingCandidate
from codeguard.ai.engine import AIReviewFindingAssessment
from codeguard.ai.evidence_matching import (
    EvidenceMatchReason,
    EvidenceMatchResult,
    EvidenceMatchStatus,
)
from codeguard.ai.evidence_validation import EvidenceLocationReason
from codeguard.db.models import AIReviewAssessment


def map_persisted_ai_review_assessments(
    records: Sequence[AIReviewAssessment],
) -> tuple[AIReviewFindingAssessment, ...]:
    """Reconstruct AI candidates and their original evidence assessments."""

    ordered_records = sorted(
        records,
        key=lambda record: record.candidate_index,
    )

    candidate_indices = [record.candidate_index for record in ordered_records]

    if len(candidate_indices) != len(set(candidate_indices)):
        raise ValueError("Duplicate AI assessment candidate indices.")
    if len(ordered_records) > 50:
        raise ValueError("An analysis cannot contain more than 50 AI assessments.")

    expected_indices = list(range(len(ordered_records)))

    if candidate_indices != expected_indices:
        raise ValueError(
            "AI assessment candidate indices must be contiguous starting at zero."
        )

    assessments: list[AIReviewFindingAssessment] = []

    for record in ordered_records:
        candidate = AIFindingCandidate.model_validate(
            {
                "title": record.title,
                "severity": record.severity,
                "confidence": record.confidence,
                "file_path": record.file_path,
                "line_number": record.line_number,
                "problem": record.problem,
                "evidence": record.evidence,
                "why_it_matters": record.why_it_matters,
                "suggested_fix": record.suggested_fix,
                "recommended_validation": record.recommended_validation,
            }
        )

        evidence_match = EvidenceMatchResult(
            status=EvidenceMatchStatus(record.evidence_match_status),
            reason=EvidenceMatchReason(record.evidence_match_reason),
            file_path=record.file_path,
            line_number=record.line_number,
            location_reason=(
                EvidenceLocationReason(record.location_reason)
                if record.location_reason is not None
                else None
            ),
        )

        assessments.append(
            AIReviewFindingAssessment(
                candidate=candidate,
                evidence_match=evidence_match,
            )
        )

    return tuple(assessments)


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
