from collections.abc import Sequence
from typing import cast
from uuid import UUID

from codeguard.db.models import Finding
from codeguard.review.finding_models import (
    Confidence,
    ReviewFinding,
    Severity,
)


def map_persisted_review_findings(
    records: Sequence[Finding],
) -> tuple[ReviewFinding, ...]:
    """Reconstruct immutable review findings from persisted ORM records."""

    return tuple(
        ReviewFinding(
            fingerprint=record.fingerprint,
            rule_id=record.rule_id,
            title=record.title,
            severity=cast(Severity, record.severity),
            confidence=cast(Confidence, record.confidence),
            message=record.message,
            description=record.description,
            file_path=record.file_path,
            line_number=record.line_number,
            cwe=record.cwe,
            evidence=record.evidence,
            remediation=record.remediation,
            references=tuple(record.references),
        )
        for record in records
    )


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
