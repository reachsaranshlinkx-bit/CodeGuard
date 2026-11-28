from collections.abc import Sequence
from uuid import UUID

from codeguard.db.models import Finding
from codeguard.review.finding_models import ReviewFinding


def map_review_findings(
    analysis_id: UUID,
    findings: Sequence[ReviewFinding],
) -> list[Finding]:
    """Map deterministic review findings to ORM records without persisting them."""

    return [
        Finding(
            analysis_id=analysis_id,
            fingerprint=finding.fingerprint,
            rule_id=finding.rule_id,
            title=finding.title,
            severity=finding.severity,
            confidence=finding.confidence,
            message=finding.message,
            description=finding.description,
            file_path=finding.file_path,
            line_number=finding.line_number,
            cwe=finding.cwe,
            evidence=finding.evidence,
            remediation=finding.remediation,
            references=list(finding.references),
        )
        for finding in findings
    ]
