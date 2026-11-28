from uuid import uuid4

from codeguard.db.mappers import map_review_findings
from codeguard.db.models import Finding
from codeguard.review.finding_models import ReviewFinding


def make_review_finding() -> ReviewFinding:
    return ReviewFinding(
        fingerprint="a" * 64,
        rule_id="PY001",
        title="Unsafe operation",
        severity="high",
        confidence="medium",
        message="Potentially unsafe operation.",
        description="The operation may expose the application to risk.",
        file_path="src/example.py",
        line_number=42,
        cwe="CWE-89",
        evidence="cursor.execute(query)",
        remediation="Use parameterized queries.",
        references=("https://example.com/first", "https://example.com/second"),
    )


def test_map_review_findings_returns_empty_list_for_empty_input() -> None:
    assert map_review_findings(uuid4(), ()) == []


def test_map_review_findings_preserves_all_fields_and_fingerprint() -> None:
    analysis_id = uuid4()
    review_finding = make_review_finding()

    result = map_review_findings(analysis_id, (review_finding,))

    assert len(result) == 1
    finding = result[0]
    assert isinstance(finding, Finding)
    assert finding.analysis_id == analysis_id
    assert finding.fingerprint == review_finding.fingerprint
    assert finding.rule_id == review_finding.rule_id
    assert finding.title == review_finding.title
    assert finding.severity == review_finding.severity
    assert finding.confidence == review_finding.confidence
    assert finding.message == review_finding.message
    assert finding.description == review_finding.description
    assert finding.file_path == review_finding.file_path
    assert finding.line_number == review_finding.line_number
    assert finding.cwe == review_finding.cwe
    assert finding.evidence == review_finding.evidence
    assert finding.remediation == review_finding.remediation
    assert finding.references == list(review_finding.references)
    assert isinstance(finding.references, list)
