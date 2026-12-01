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
    map_persisted_review_report,
    map_review_findings,
)
from codeguard.db.models import Analysis, PullRequest
from codeguard.review.finding_models import ReviewFinding


def make_analysis(
    *,
    status: str = "succeeded",
    pull_request_id=None,
) -> Analysis:
    return Analysis(
        id=uuid4(),
        pull_request_id=pull_request_id or uuid4(),
        repository_owner_login="octocat",
        repository_name="CodeGuard",
        pull_request_title="Historical PR title",
        pull_request_html_url="https://github.com/octocat/CodeGuard/pull/42",
        head_sha="a" * 40,
        status=status,
        files_analyzed=2,
        files_with_unavailable_mapping=["src/missing.py"],
        ai_review_summary="AI review summary.",
    )


def make_finding() -> ReviewFinding:
    return ReviewFinding(
        fingerprint="a" * 64,
        rule_id="PY001",
        title="Unsafe operation",
        severity="high",
        confidence="medium",
        message="Potentially unsafe operation.",
        description="The operation may expose the application to risk.",
        file_path="src/auth.py",
        line_number=12,
        cwe="CWE-95",
        evidence="eval(value)",
        remediation="Use a constrained parser.",
        references=("https://example.com/security",),
    )


def make_ai_assessment() -> AIReviewFindingAssessment:
    candidate = AIFindingCandidate(
        title="Potential unsafe execution",
        severity="high",
        confidence="high",
        file_path="src/auth.py",
        line_number=12,
        problem="Dynamic execution of input.",
        evidence="eval(value)",
        why_it_matters="Untrusted input may execute code.",
        suggested_fix="Use a constrained parser.",
        recommended_validation="Test rejection of executable input.",
    )

    return AIReviewFindingAssessment(
        candidate=candidate,
        evidence_match=EvidenceMatchResult(
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            file_path=candidate.file_path,
            line_number=candidate.line_number,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
    )


def test_map_persisted_review_report_reconstructs_all_fields() -> None:
    analysis = make_analysis()
    pull_request = PullRequest(
        id=analysis.pull_request_id,
        number=42,
    )

    findings = map_review_findings(
        analysis.id,
        (make_finding(),),
    )

    assessments = map_ai_review_assessments(
        analysis.id,
        (make_ai_assessment(),),
    )

    report = map_persisted_review_report(
        analysis=analysis,
        pull_request=pull_request,
        findings=findings,
        ai_assessments=assessments,
    )

    assert report.owner == "octocat"
    assert report.repo == "CodeGuard"
    assert report.pull_number == 42
    assert report.title == "Historical PR title"
    assert report.html_url == ("https://github.com/octocat/CodeGuard/pull/42")
    assert report.head_sha == "a" * 40
    assert report.files_analyzed == 2
    assert report.files_with_unavailable_mapping == ("src/missing.py",)
    assert report.ai_review_summary == "AI review summary."

    assert len(report.findings) == 1
    assert report.findings[0] == make_finding()

    assert len(report.ai_assessments) == 1
    assert report.ai_assessments[0].candidate.title == ("Potential unsafe execution")
    assert report.ai_assessments[0].evidence_match.status is (
        EvidenceMatchStatus.MATCHED
    )


def test_map_persisted_review_report_uses_historical_head_sha() -> None:
    analysis = make_analysis()
    pull_request = PullRequest(
        id=analysis.pull_request_id,
        number=42,
        head_sha="b" * 40,
    )

    report = map_persisted_review_report(
        analysis=analysis,
        pull_request=pull_request,
        findings=(),
        ai_assessments=(),
    )

    assert report.head_sha == analysis.head_sha
    assert report.head_sha != pull_request.head_sha


def test_map_persisted_review_report_accepts_partial_analysis() -> None:
    analysis = make_analysis(status="partial")
    pull_request = PullRequest(
        id=analysis.pull_request_id,
        number=42,
    )

    report = map_persisted_review_report(
        analysis=analysis,
        pull_request=pull_request,
        findings=(),
        ai_assessments=(),
    )

    assert report.pull_number == 42


def test_map_persisted_review_report_rejects_wrong_pull_request() -> None:
    analysis = make_analysis()
    pull_request = PullRequest(
        id=uuid4(),
        number=42,
    )

    with pytest.raises(ValueError, match="does not belong"):
        map_persisted_review_report(
            analysis=analysis,
            pull_request=pull_request,
            findings=(),
            ai_assessments=(),
        )


@pytest.mark.parametrize(
    "status",
    ["queued", "running", "failed", "cancelled"],
)
def test_map_persisted_review_report_rejects_incomplete_analysis(
    status: str,
) -> None:
    analysis = make_analysis(status=status)
    pull_request = PullRequest(
        id=analysis.pull_request_id,
        number=42,
    )

    with pytest.raises(ValueError, match="completed analyses"):
        map_persisted_review_report(
            analysis=analysis,
            pull_request=pull_request,
            findings=(),
            ai_assessments=(),
        )


def test_map_persisted_review_report_rejects_wrong_finding_owner() -> None:
    analysis = make_analysis()
    pull_request = PullRequest(
        id=analysis.pull_request_id,
        number=42,
    )

    findings = map_review_findings(
        uuid4(),
        (make_finding(),),
    )

    with pytest.raises(ValueError, match="Finding records"):
        map_persisted_review_report(
            analysis=analysis,
            pull_request=pull_request,
            findings=findings,
            ai_assessments=(),
        )


def test_map_persisted_review_report_rejects_wrong_assessment_owner() -> None:
    analysis = make_analysis()
    pull_request = PullRequest(
        id=analysis.pull_request_id,
        number=42,
    )

    assessments = map_ai_review_assessments(
        uuid4(),
        (make_ai_assessment(),),
    )

    with pytest.raises(ValueError, match="AI assessment records"):
        map_persisted_review_report(
            analysis=analysis,
            pull_request=pull_request,
            findings=(),
            ai_assessments=assessments,
        )
