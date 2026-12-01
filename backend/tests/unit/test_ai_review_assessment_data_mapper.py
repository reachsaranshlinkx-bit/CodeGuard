from uuid import uuid4

import pytest

from codeguard.ai.contracts import AIFindingCandidate
from codeguard.ai.engine import AIReviewFindingAssessment
from codeguard.ai.evidence_matching import (
    EvidenceMatchReason,
    EvidenceMatchResult,
    EvidenceMatchStatus,
)
from codeguard.ai.evidence_validation import EvidenceLocationReason
from codeguard.db.mappers import (
    map_ai_review_assessments,
    map_persisted_ai_review_assessments,
)
from codeguard.db.models import AIReviewAssessment


def make_assessment(
    *,
    title: str,
    status: EvidenceMatchStatus,
    reason: EvidenceMatchReason,
    location_reason: EvidenceLocationReason | None,
) -> AIReviewFindingAssessment:
    candidate = AIFindingCandidate(
        title=title,
        severity="high",
        confidence="medium",
        file_path=f"src/{title.lower().replace(' ', '_')}.py",
        line_number=12,
        problem=f"{title} problem",
        evidence="dangerous_call(value)",
        why_it_matters=f"{title} impact",
        suggested_fix=f"{title} fix",
        recommended_validation=f"Validate {title.lower()}",
    )
    return AIReviewFindingAssessment(
        candidate=candidate,
        evidence_match=EvidenceMatchResult(
            status=status,
            reason=reason,
            file_path=candidate.file_path,
            line_number=candidate.line_number,
            location_reason=location_reason,
        ),
    )


def test_map_ai_review_assessments_returns_empty_list_for_empty_input() -> None:
    assert map_ai_review_assessments(uuid4(), ()) == []


def test_map_persisted_ai_review_assessments_returns_empty_tuple() -> None:
    assert map_persisted_ai_review_assessments(()) == ()


def test_map_persisted_ai_review_assessments_preserves_all_fields() -> None:
    original = (
        make_assessment(
            title="Matched candidate",
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
        make_assessment(
            title="Mismatched candidate",
            status=EvidenceMatchStatus.MISMATCHED,
            reason=EvidenceMatchReason.CONTENT_MISMATCH,
            location_reason=None,
        ),
        make_assessment(
            title="Unverifiable candidate",
            status=EvidenceMatchStatus.UNVERIFIABLE,
            reason=EvidenceMatchReason.LOCATION_UNVERIFIABLE,
            location_reason=EvidenceLocationReason.COMMIT_MISMATCH,
        ),
    )

    persisted = map_ai_review_assessments(uuid4(), original)

    result = map_persisted_ai_review_assessments(tuple(reversed(persisted)))

    assert len(result) == 3

    for restored, expected in zip(result, original, strict=True):
        assert restored.candidate == expected.candidate
        assert restored.evidence_match == expected.evidence_match

    assert [item.candidate.title for item in result] == [
        "Matched candidate",
        "Mismatched candidate",
        "Unverifiable candidate",
    ]


def test_map_persisted_ai_review_assessments_rejects_duplicate_indices() -> None:
    assessments = (
        make_assessment(
            title="First candidate",
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
        make_assessment(
            title="Second candidate",
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
    )

    persisted = map_ai_review_assessments(uuid4(), assessments)
    persisted[1].candidate_index = 0

    with pytest.raises(ValueError, match="Duplicate"):
        map_persisted_ai_review_assessments(persisted)


def test_map_persisted_ai_review_assessments_rejects_missing_indices() -> None:
    assessments = (
        make_assessment(
            title="First candidate",
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
        make_assessment(
            title="Second candidate",
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
    )

    persisted = map_ai_review_assessments(uuid4(), assessments)
    persisted[1].candidate_index = 2

    with pytest.raises(ValueError, match="contiguous"):
        map_persisted_ai_review_assessments(persisted)


def test_map_ai_review_assessments_preserves_order_and_maps_fields() -> None:
    analysis_id = uuid4()
    assessments = (
        make_assessment(
            title="First candidate",
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
        make_assessment(
            title="Second candidate",
            status=EvidenceMatchStatus.MISMATCHED,
            reason=EvidenceMatchReason.CONTENT_MISMATCH,
            location_reason=None,
        ),
    )

    result = map_ai_review_assessments(analysis_id, assessments)

    assert [item.candidate_index for item in result] == [0, 1]
    assert [item.title for item in result] == ["First candidate", "Second candidate"]
    assert all(isinstance(item, AIReviewAssessment) for item in result)

    first, second = result
    first_candidate = assessments[0].candidate
    assert first.analysis_id == analysis_id
    assert first.severity == first_candidate.severity
    assert first.confidence == first_candidate.confidence
    assert first.file_path == first_candidate.file_path
    assert first.line_number == first_candidate.line_number
    assert first.problem == first_candidate.problem
    assert first.evidence == first_candidate.evidence
    assert first.why_it_matters == first_candidate.why_it_matters
    assert first.suggested_fix == first_candidate.suggested_fix
    assert first.recommended_validation == first_candidate.recommended_validation
    assert first.evidence_match_status == "matched"
    assert first.evidence_match_reason == "exact_match"
    assert first.location_reason == "location_valid"
    assert second.evidence_match_status == "mismatched"
    assert second.evidence_match_reason == "content_mismatch"
    assert second.location_reason is None


def test_map_ai_review_assessments_rejects_more_than_50_before_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assessment = make_assessment(
        title="Candidate",
        status=EvidenceMatchStatus.MATCHED,
        reason=EvidenceMatchReason.EXACT_MATCH,
        location_reason=EvidenceLocationReason.LOCATION_VALID,
    )

    def fail_if_constructed(**kwargs: object) -> AIReviewAssessment:
        raise AssertionError("ORM assessment was constructed before the size check.")

    monkeypatch.setattr(
        "codeguard.db.mappers.ai_review_assessment.AIReviewAssessment",
        fail_if_constructed,
    )

    with pytest.raises(ValueError, match="50"):
        map_ai_review_assessments(uuid4(), (assessment,) * 51)
