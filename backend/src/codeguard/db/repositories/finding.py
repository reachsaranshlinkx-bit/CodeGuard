from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import Finding


class FindingRepository:
    """Provide asynchronous persistence operations for analysis findings.

    Transaction ownership remains with the application service.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, finding_id: UUID) -> Finding | None:
        """Retrieve a finding by its internal UUID."""

        return await self._session.get(Finding, finding_id)

    async def get_by_analysis_and_fingerprint(
        self,
        analysis_id: UUID,
        fingerprint: str,
    ) -> Finding | None:
        """Retrieve a finding using its analysis and fingerprint."""

        statement = select(Finding).where(
            Finding.analysis_id == analysis_id,
            Finding.fingerprint == fingerprint,
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def get_by_analysis(
        self,
        analysis_id: UUID,
        *,
        severity: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Finding]:
        """List findings for an analysis with optional severity filtering."""

        if limit < 1:
            raise ValueError("limit must be greater than zero.")

        if offset < 0:
            raise ValueError("offset cannot be negative.")

        statement = select(Finding).where(Finding.analysis_id == analysis_id)

        if severity is not None:
            statement = statement.where(Finding.severity == severity)

        statement = (
            statement.order_by(
                Finding.file_path.asc(),
                Finding.line_number.asc(),
                Finding.fingerprint.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        result = await self._session.execute(statement)

        return list(result.scalars().all())

    async def get_by_severity(
        self,
        analysis_id: UUID,
        severity: str,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Finding]:
        """Retrieve findings for an analysis at a specific severity."""

        return await self.get_by_analysis(
            analysis_id,
            severity=severity,
            limit=limit,
            offset=offset,
        )

    async def create(
        self,
        *,
        analysis_id: UUID,
        fingerprint: str,
        rule_id: str,
        title: str,
        severity: str,
        confidence: str,
        message: str,
        description: str,
        file_path: str,
        line_number: int,
        cwe: str,
        evidence: str,
        remediation: str,
        references: Sequence[str],
    ) -> Finding:
        """Create and flush a deterministic finding."""

        finding = Finding(
            analysis_id=analysis_id,
            fingerprint=fingerprint,
            rule_id=rule_id,
            title=title,
            severity=severity,
            confidence=confidence,
            message=message,
            description=description,
            file_path=file_path,
            line_number=line_number,
            cwe=cwe,
            evidence=evidence,
            remediation=remediation,
            references=list(references),
        )

        self._session.add(finding)

        await self._session.flush()

        return finding

    async def create_many(
        self,
        findings: Sequence[Finding],
    ) -> list[Finding]:
        """Add multiple prepared findings and flush them together.

        The caller prepares the Finding entities. This method does not
        commit the transaction.
        """

        if not findings:
            return []

        records = list(findings)

        self._session.add_all(records)

        await self._session.flush()

        return records
