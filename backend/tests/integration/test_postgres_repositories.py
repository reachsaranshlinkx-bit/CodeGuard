import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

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
    map_review_findings,
)
from codeguard.db.models import AIReviewAssessment, Analysis
from codeguard.db.repositories import (
    AIReviewAssessmentRepository,
    AnalysisRepository,
    FindingRepository,
    PullRequestRepository,
    RepositoryRepository,
)
from codeguard.review.finding_models import ReviewFinding

pytestmark = pytest.mark.postgres


def _new_github_repository_id() -> int:
    return uuid4().int % (2**63 - 1)


def _new_sha() -> str:
    return f"{uuid4().hex}{uuid4().hex[:8]}"


def _new_fingerprint() -> str:
    return f"{uuid4().hex}{uuid4().hex}"


async def _create_repository(session: AsyncSession) -> UUID:
    repository = await RepositoryRepository(session).create(
        github_repository_id=_new_github_repository_id(),
        owner_login=f"owner-{uuid4().hex[:8]}",
        name=f"repo-{uuid4().hex[:8]}",
        private=False,
        html_url=f"https://github.com/example/{uuid4().hex[:8]}",
    )
    return repository.id


async def _create_pull_request(
    session: AsyncSession,
    repository_id: UUID,
    *,
    number: int | None = None,
    state: str = "open",
    github_updated_at: datetime | None = None,
) -> UUID:
    pull_request = await PullRequestRepository(session).create(
        repository_id=repository_id,
        number=number or (uuid4().int % 2_000_000_000 + 1),
        title="Database integration test",
        html_url=f"https://github.com/example/repo/pull/{uuid4().int % 1_000_000}",
        state=state,
        head_ref="feature/test",
        head_sha=_new_sha(),
        base_ref="main",
        base_sha=_new_sha(),
        github_updated_at=github_updated_at,
    )
    return pull_request.id


async def _create_analysis(
    session: AsyncSession,
    pull_request_id: UUID,
) -> Analysis:
    return await AnalysisRepository(session).create(
        pull_request_id=pull_request_id,
        head_sha=_new_sha(),
        base_sha=_new_sha(),
        repository_owner_login=f"owner-{uuid4().hex[:8]}",
        repository_name=f"repo-{uuid4().hex[:8]}",
        pull_request_title="Historical analysis",
        pull_request_html_url=(
            f"https://github.com/example/repo/pull/{uuid4().int % 1_000_000}"
        ),
    )


async def _create_owned_analysis(
    session: AsyncSession,
    pull_request_id: UUID,
    *,
    requester_github_user_id: str,
    requester_github_login: str,
) -> Analysis:
    """Create a manual analysis belonging to a GitHub user."""

    return await AnalysisRepository(session).create(
        pull_request_id=pull_request_id,
        head_sha=_new_sha(),
        base_sha=_new_sha(),
        repository_owner_login="octocat",
        repository_name="CodeGuard",
        pull_request_title="Ownership isolation test",
        pull_request_html_url=(
            f"https://github.com/octocat/CodeGuard/pull/{uuid4().int % 1_000_000}"
        ),
        trigger_source="manual",
        requester_github_user_id=requester_github_user_id,
        requester_github_login=requester_github_login,
    )


def _review_finding(
    *,
    fingerprint: str | None = None,
    severity: str = "high",
    file_path: str = "src/example.py",
    line_number: int = 12,
) -> ReviewFinding:
    return ReviewFinding(
        fingerprint=fingerprint or _new_fingerprint(),
        rule_id="PY001",
        title="Unsafe operation",
        severity=severity,  # type: ignore[arg-type]
        confidence="medium",
        message="An unsafe operation was detected.",
        description="The operation may expose the application to risk.",
        file_path=file_path,
        line_number=line_number,
        cwe="CWE-89",
        evidence="cursor.execute(query)",
        remediation="Use parameterized queries.",
        references=("https://example.com/cwe",),
    )


def _ai_finding_assessment(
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


async def test_repository_repository_persists_updates_and_enforces_identity(
    postgres_session: AsyncSession,
) -> None:
    repository = RepositoryRepository(postgres_session)
    github_repository_id = _new_github_repository_id()
    created = await repository.create(
        github_repository_id=github_repository_id,
        owner_login="original-owner",
        name="original-name",
        private=False,
        html_url="https://github.com/original-owner/original-name",
    )

    assert (await repository.get_by_id(created.id)) is created
    assert (
        await repository.get_by_github_repository_id(github_repository_id)
    ) is created

    updated = await repository.update_by_github_repository_id(
        github_repository_id=github_repository_id,
        owner_login="renamed-owner",
        name="renamed-name",
        private=True,
        html_url="https://github.com/renamed-owner/renamed-name",
        description="Updated metadata",
        default_branch="trunk",
        language="Python",
        github_created_at=None,
        github_updated_at=None,
    )

    assert updated is created
    assert updated.owner_login == "renamed-owner"
    assert updated.name == "renamed-name"
    assert updated.private is True
    assert updated.description == "Updated metadata"

    same_mutable_name = await repository.create(
        github_repository_id=_new_github_repository_id(),
        owner_login="renamed-owner",
        name="renamed-name",
        private=True,
        html_url="https://github.com/another-id/renamed-name",
    )
    assert same_mutable_name.id != created.id

    await postgres_session.commit()
    with pytest.raises(IntegrityError):
        await repository.create(
            github_repository_id=github_repository_id,
            owner_login="duplicate-owner",
            name="duplicate-repository",
            private=False,
            html_url="https://github.com/duplicate-owner/duplicate-repository",
        )
    await postgres_session.rollback()

    assert (
        await repository.get_by_github_repository_id(github_repository_id)
    ).owner_login == "renamed-owner"
    assert (
        await repository.update_by_github_repository_id(
            github_repository_id=_new_github_repository_id(),
            owner_login="missing",
            name="missing",
            private=False,
            html_url="https://github.com/missing/missing",
            description=None,
            default_branch=None,
            language=None,
            github_created_at=None,
            github_updated_at=None,
        )
        is None
    )


async def test_repository_insert_is_removed_by_session_rollback(
    postgres_session: AsyncSession,
) -> None:
    github_repository_id = _new_github_repository_id()
    await RepositoryRepository(postgres_session).create(
        github_repository_id=github_repository_id,
        owner_login="rollback-owner",
        name="rollback-repository",
        private=False,
        html_url="https://github.com/rollback-owner/rollback-repository",
    )

    await postgres_session.rollback()

    assert (
        await RepositoryRepository(postgres_session).get_by_github_repository_id(
            github_repository_id
        )
        is None
    )


async def test_pull_request_repository_persists_updates_and_pages_lists(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_requests = PullRequestRepository(postgres_session)
    base_time = datetime(2026, 1, 1, tzinfo=UTC)
    first = await pull_requests.create(
        repository_id=repository_id,
        number=11,
        title="First",
        html_url="https://github.com/example/repo/pull/11",
        state="open",
        head_ref="feature/11",
        head_sha=_new_sha(),
        base_ref="main",
        base_sha=_new_sha(),
        github_updated_at=base_time,
    )
    second = await pull_requests.create(
        repository_id=repository_id,
        number=12,
        title="Second",
        html_url="https://github.com/example/repo/pull/12",
        state="open",
        head_ref="feature/12",
        head_sha=_new_sha(),
        base_ref="main",
        base_sha=_new_sha(),
        github_updated_at=base_time + timedelta(minutes=1),
    )
    closed = await pull_requests.create(
        repository_id=repository_id,
        number=13,
        title="Closed",
        html_url="https://github.com/example/repo/pull/13",
        state="closed",
        head_ref="feature/13",
        head_sha=_new_sha(),
        base_ref="main",
        base_sha=_new_sha(),
        github_updated_at=base_time + timedelta(minutes=2),
    )

    assert (await pull_requests.get_by_id(first.id)) is first
    assert (
        await pull_requests.get_by_repository_and_number(repository_id, 12)
    ).id == second.id

    updated = await pull_requests.update_by_repository_and_number(
        repository_id=repository_id,
        number=11,
        title="Updated first",
        body="Updated body",
        html_url="https://github.com/example/repo/pull/11",
        state="open",
        is_draft=True,
        is_merged=None,
        head_ref="feature/11-updated",
        head_sha=_new_sha(),
        base_ref="main",
        base_sha=_new_sha(),
        github_created_at=None,
        github_updated_at=base_time + timedelta(minutes=3),
    )
    assert updated is first
    assert updated.title == "Updated first"
    assert updated.is_draft is True

    open_page = await pull_requests.get_by_repository(
        repository_id,
        state="open",
        limit=1,
        offset=1,
    )
    assert [item.number for item in open_page] == [12]

    all_page = await pull_requests.get_by_repository(
        repository_id,
        limit=2,
        offset=1,
    )
    assert [item.number for item in all_page] == [13, 12]
    assert await pull_requests.get_by_repository(repository_id, state="closed") == [
        closed
    ]
    assert (
        await pull_requests.update_by_repository_and_number(
            repository_id=repository_id,
            number=999,
            title="Missing",
            body=None,
            html_url="https://github.com/example/repo/pull/999",
            state="open",
            is_draft=False,
            is_merged=None,
            head_ref="feature/missing",
            head_sha=_new_sha(),
            base_ref="main",
            base_sha=_new_sha(),
            github_created_at=None,
            github_updated_at=None,
        )
        is None
    )

    await postgres_session.commit()
    with pytest.raises(IntegrityError):
        await pull_requests.create(
            repository_id=repository_id,
            number=11,
            title="Duplicate number",
            html_url="https://github.com/example/repo/pull/11",
            state="open",
            head_ref="feature/duplicate",
            head_sha=_new_sha(),
            base_ref="main",
            base_sha=_new_sha(),
        )
    await postgres_session.rollback()
    assert (
        await pull_requests.get_by_repository_and_number(repository_id, 11)
    ).title == "Updated first"


async def test_pull_request_repository_enforces_repository_foreign_key(
    postgres_session: AsyncSession,
) -> None:
    with pytest.raises(IntegrityError):
        await PullRequestRepository(postgres_session).create(
            repository_id=uuid4(),
            number=1,
            title="Orphan pull request",
            html_url="https://github.com/example/repo/pull/1",
            state="open",
            head_ref="feature/orphan",
            head_sha=_new_sha(),
            base_ref="main",
            base_sha=_new_sha(),
        )
    await postgres_session.rollback()


async def test_analysis_repository_claims_queued_analysis(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(postgres_session, pull_request_id)

    lease_token = uuid4()

    claimed = await AnalysisRepository(postgres_session).claim_for_execution(
        analysis.id,
        lease_token=lease_token,
        lease_seconds=300,
    )

    assert claimed is not None
    assert claimed.id == analysis.id
    assert claimed.status == "running"
    assert claimed.lease_token == lease_token
    assert claimed.lease_expires_at is not None
    assert claimed.started_at is not None
    assert claimed.completed_at is None

    lease_is_active = await postgres_session.scalar(
        select(Analysis.lease_expires_at > func.now()).where(Analysis.id == analysis.id)
    )
    assert lease_is_active is True


async def test_analysis_repository_rejects_claim_with_active_lease(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(postgres_session, pull_request_id)

    repository = AnalysisRepository(postgres_session)
    first_token = uuid4()
    second_token = uuid4()

    first_claim = await repository.claim_for_execution(
        analysis.id,
        lease_token=first_token,
        lease_seconds=300,
    )

    assert first_claim is not None
    assert first_claim.lease_token == first_token

    second_claim = await repository.claim_for_execution(
        analysis.id,
        lease_token=second_token,
        lease_seconds=300,
    )

    assert second_claim is None

    persisted = await postgres_session.get(Analysis, analysis.id)
    assert persisted is not None
    assert persisted.lease_token == first_token


async def test_analysis_repository_reclaims_expired_lease(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(postgres_session, pull_request_id)

    old_token = uuid4()
    new_token = uuid4()

    analysis.status = "running"
    analysis.started_at = datetime(2000, 1, 1, tzinfo=UTC)
    analysis.lease_token = old_token
    analysis.lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)

    await postgres_session.flush()

    claimed = await AnalysisRepository(postgres_session).claim_for_execution(
        analysis.id,
        lease_token=new_token,
        lease_seconds=300,
    )

    assert claimed is not None
    assert claimed.status == "running"
    assert claimed.lease_token == new_token
    assert claimed.lease_token != old_token
    assert claimed.lease_expires_at is not None


async def test_analysis_repository_fails_expired_lease(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)

    analysis.lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)

    await postgres_session.flush()

    result = await AnalysisRepository(postgres_session).fail_expired_lease(analysis.id)

    assert result is not None
    assert result.status == "failed"
    assert result.completed_at is not None
    assert result.lease_token is None
    assert result.lease_expires_at is None

    await postgres_session.refresh(analysis)

    assert analysis.status == "failed"
    assert analysis.completed_at is not None
    assert analysis.started_at is not None
    assert analysis.completed_at >= analysis.started_at
    assert analysis.lease_token is None
    assert analysis.lease_expires_at is None


async def test_analysis_repository_does_not_fail_active_lease(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)

    result = await AnalysisRepository(postgres_session).fail_expired_lease(analysis.id)

    assert result is None

    await postgres_session.refresh(analysis)

    assert analysis.status == "running"
    assert analysis.lease_token == lease_token
    assert analysis.lease_expires_at is not None


async def test_analysis_repository_renews_active_lease(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(postgres_session, pull_request_id)

    lease_token = uuid4()
    repository = AnalysisRepository(postgres_session)

    claimed = await repository.claim_for_execution(
        analysis.id,
        lease_token=lease_token,
        lease_seconds=300,
    )

    assert claimed is not None
    assert claimed.lease_expires_at is not None

    original_expiry = claimed.lease_expires_at

    renewed = await repository.renew_lease(
        analysis.id,
        lease_token=lease_token,
        lease_seconds=600,
    )

    assert renewed is not None
    assert renewed.status == "running"
    assert renewed.lease_token == lease_token
    assert renewed.lease_expires_at is not None
    assert renewed.lease_expires_at > original_expiry

    lease_is_active = await postgres_session.scalar(
        select(Analysis.lease_expires_at > func.now()).where(Analysis.id == analysis.id)
    )
    assert lease_is_active is True


async def test_analysis_repository_rejects_renewal_with_wrong_token(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(postgres_session, pull_request_id)

    owner_token = uuid4()
    repository = AnalysisRepository(postgres_session)

    claimed = await repository.claim_for_execution(
        analysis.id,
        lease_token=owner_token,
        lease_seconds=300,
    )

    assert claimed is not None
    original_expiry = claimed.lease_expires_at

    renewed = await repository.renew_lease(
        analysis.id,
        lease_token=uuid4(),
        lease_seconds=600,
    )

    assert renewed is None

    persisted = await postgres_session.get(Analysis, analysis.id)

    assert persisted is not None
    assert persisted.lease_token == owner_token
    assert persisted.lease_expires_at == original_expiry


async def test_analysis_repository_rejects_renewal_of_expired_lease(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(postgres_session, pull_request_id)

    lease_token = uuid4()
    expired_at = datetime(2000, 1, 1, tzinfo=UTC)

    analysis.status = "running"
    analysis.started_at = expired_at
    analysis.lease_token = lease_token
    analysis.lease_expires_at = expired_at

    await postgres_session.flush()

    renewed = await AnalysisRepository(postgres_session).renew_lease(
        analysis.id,
        lease_token=lease_token,
        lease_seconds=300,
    )

    assert renewed is None

    persisted = await postgres_session.get(Analysis, analysis.id)

    assert persisted is not None
    assert persisted.lease_token == lease_token
    assert persisted.lease_expires_at == expired_at


async def test_analysis_repository_rejects_renewal_without_running_lease(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(postgres_session, pull_request_id)

    repository = AnalysisRepository(postgres_session)

    queued_result = await repository.renew_lease(
        analysis.id,
        lease_token=uuid4(),
        lease_seconds=300,
    )

    missing_result = await repository.renew_lease(
        uuid4(),
        lease_token=uuid4(),
        lease_seconds=300,
    )

    assert queued_result is None
    assert missing_result is None


async def test_analysis_repository_persists_lifecycle_and_historical_queries(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(postgres_session, repository_id)
    analyses = AnalysisRepository(postgres_session)
    base_time = datetime(2026, 1, 1, tzinfo=UTC)

    succeeded = await _create_analysis(postgres_session, pull_request_id)
    succeeded.created_at = base_time
    running = await analyses.mark_running(
        succeeded.id,
        started_at=base_time + timedelta(minutes=1),
    )
    assert running.status == "running"
    assert running.completed_at is None
    completed = await analyses.complete(
        succeeded.id,
        status="succeeded",
        completed_at=base_time + timedelta(minutes=2),
        files_analyzed=3,
        files_with_unavailable_mapping=["README.md"],
        ai_review_summary="Review summary",
        ai_execution_telemetry={
            "provider_identity": "test-provider",
            "model_identity": "test-model",
            "provider_usage": {
                "input_tokens": 2,
                "output_tokens": 3,
                "total_tokens": 5,
                "cached_input_tokens": None,
            },
            "provider_request_duration_ms": 10.0,
            "total_ai_execution_duration_ms": 12.0,
            "queue_waiting_duration_ms": None,
            "measurement_source": "synthetic",
        },
    )
    assert completed.status == "succeeded"
    assert completed.files_analyzed == 3
    assert completed.ai_execution_telemetry["provider_usage"]["total_tokens"] == 5

    partial = await _create_analysis(postgres_session, pull_request_id)
    partial.created_at = base_time + timedelta(minutes=3)
    await analyses.mark_running(
        partial.id,
        started_at=base_time + timedelta(minutes=4),
    )
    await analyses.complete(
        partial.id,
        status="partial",
        completed_at=base_time + timedelta(minutes=5),
        files_analyzed=2,
        ai_review_summary=None,
        ai_execution_telemetry=None,
    )

    queued = await _create_analysis(postgres_session, pull_request_id)
    queued.created_at = base_time + timedelta(minutes=6)
    await postgres_session.flush()

    assert (await analyses.get_by_id(succeeded.id)).status == "succeeded"
    assert [
        item.id for item in await analyses.get_by_pull_request(pull_request_id)
    ] == [queued.id, partial.id, succeeded.id]
    assert await analyses.get_by_pull_request(
        pull_request_id,
        status="partial",
    ) == [partial]
    assert await analyses.get_by_pull_request(
        pull_request_id,
        limit=1,
        offset=1,
    ) == [partial]
    assert await analyses.get_latest_by_pull_request(pull_request_id) is queued

    cancelled = await analyses.terminate(
        queued.id,
        status="cancelled",
        completed_at=base_time + timedelta(minutes=7),
    )
    assert cancelled.status == "cancelled"
    assert cancelled.started_at is None
    assert cancelled.completed_at == base_time + timedelta(minutes=7)


async def test_analysis_repository_enforces_foreign_key(
    postgres_session: AsyncSession,
) -> None:
    with pytest.raises(IntegrityError):
        await AnalysisRepository(postgres_session).create(
            pull_request_id=uuid4(),
            head_sha=_new_sha(),
            base_sha=_new_sha(),
            repository_owner_login="orphan-owner",
            repository_name="orphan-repository",
            pull_request_title="Orphan analysis",
            pull_request_html_url="https://github.com/example/repo/pull/1",
        )
    await postgres_session.rollback()


async def test_analysis_repository_enforces_status_and_timestamp_checks(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(postgres_session, repository_id)
    await postgres_session.commit()
    invalid_rows = (
        Analysis(
            pull_request_id=pull_request_id,
            head_sha=_new_sha(),
            base_sha=_new_sha(),
            repository_owner_login="test-owner",
            repository_name="test-repository",
            pull_request_title="Invalid status",
            pull_request_html_url="https://github.com/example/repo/pull/1",
            status="unknown",
            started_at=None,
            completed_at=None,
            files_analyzed=0,
            files_with_unavailable_mapping=[],
        ),
        Analysis(
            pull_request_id=pull_request_id,
            head_sha=_new_sha(),
            base_sha=_new_sha(),
            repository_owner_login="test-owner",
            repository_name="test-repository",
            pull_request_title="Invalid queued timestamps",
            pull_request_html_url="https://github.com/example/repo/pull/2",
            status="queued",
            started_at=datetime.now(UTC),
            completed_at=None,
            files_analyzed=0,
            files_with_unavailable_mapping=[],
        ),
    )

    for analysis in invalid_rows:
        postgres_session.add(analysis)
        with pytest.raises(IntegrityError):
            await postgres_session.flush()
        await postgres_session.rollback()


async def test_finding_repository_persists_mapped_findings_and_queries(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(postgres_session, repository_id)
    analysis = await _create_analysis(postgres_session, pull_request_id)
    findings = FindingRepository(postgres_session)
    domain_findings = (
        _review_finding(severity="high", line_number=10),
        _review_finding(severity="medium", line_number=20),
    )
    mapped_findings = map_review_findings(analysis.id, domain_findings)
    persisted_many = await findings.create_many(mapped_findings)
    created = await findings.create(
        analysis_id=analysis.id,
        fingerprint=_new_fingerprint(),
        rule_id="PY002",
        title="Another unsafe operation",
        severity="high",
        confidence="high",
        message="A second unsafe operation was detected.",
        description="Another potential security issue.",
        file_path="src/example.py",
        line_number=30,
        cwe="CWE-89",
        evidence="cursor.execute(other_query)",
        remediation="Use parameterized queries.",
        references=("https://example.com/cwe/89",),
    )

    assert len(persisted_many) == 2
    assert persisted_many[0].fingerprint == domain_findings[0].fingerprint
    assert persisted_many[0].references == list(domain_findings[0].references)
    assert await findings.get_by_id(persisted_many[0].id) is persisted_many[0]
    assert (
        await findings.get_by_analysis_and_fingerprint(
            analysis.id,
            domain_findings[0].fingerprint,
        )
    ).id == persisted_many[0].id
    assert [
        item.line_number for item in await findings.get_by_analysis(analysis.id)
    ] == [10, 20, 30]
    assert await findings.get_by_severity(
        analysis.id,
        "high",
        limit=1,
        offset=1,
    ) == [created]


async def test_finding_repository_enforces_unique_fingerprint_and_recovers(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)

    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )

    analysis = await _create_analysis(
        postgres_session,
        pull_request_id,
    )
    analysis_id = analysis.id

    findings = FindingRepository(postgres_session)
    fingerprint = _new_fingerprint()

    original = await findings.create(
        analysis_id=analysis_id,
        fingerprint=fingerprint,
        rule_id="PY001",
        title="First finding",
        severity="high",
        confidence="medium",
        message="First message",
        description="First description",
        file_path="src/first.py",
        line_number=1,
        cwe="CWE-89",
        evidence="first()",
        remediation="Fix first.",
        references=("https://example.com/first",),
    )

    original_id = original.id

    await postgres_session.commit()

    with pytest.raises(IntegrityError):
        await findings.create(
            analysis_id=analysis_id,
            fingerprint=fingerprint,
            rule_id="PY002",
            title="Duplicate fingerprint",
            severity="medium",
            confidence="low",
            message="Duplicate message",
            description="Duplicate description",
            file_path="src/second.py",
            line_number=2,
            cwe="CWE-89",
            evidence="second()",
            remediation="Fix second.",
            references=("https://example.com/second",),
        )

    await postgres_session.rollback()

    recovered = await findings.get_by_analysis_and_fingerprint(
        analysis_id,
        fingerprint,
    )

    assert recovered is not None
    assert recovered.id == original_id


async def test_finding_repository_enforces_analysis_foreign_key(
    postgres_session: AsyncSession,
) -> None:
    with pytest.raises(IntegrityError):
        await FindingRepository(postgres_session).create(
            analysis_id=uuid4(),
            fingerprint=_new_fingerprint(),
            rule_id="PY001",
            title="Orphan finding",
            severity="high",
            confidence="medium",
            message="Orphan message",
            description="Orphan description",
            file_path="src/orphan.py",
            line_number=1,
            cwe="CWE-89",
            evidence="orphan()",
            remediation="Fix orphan.",
            references=("https://example.com/orphan",),
        )
    await postgres_session.rollback()


async def test_ai_review_assessment_repository_persists_mapped_candidates(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(postgres_session, repository_id)
    analysis = await _create_analysis(postgres_session, pull_request_id)
    assessments = AIReviewAssessmentRepository(postgres_session)
    domain_assessments = (
        _ai_finding_assessment(
            title="First candidate",
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
        _ai_finding_assessment(
            title="Second candidate",
            status=EvidenceMatchStatus.MISMATCHED,
            reason=EvidenceMatchReason.CONTENT_MISMATCH,
            location_reason=None,
        ),
        _ai_finding_assessment(
            title="Third candidate",
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            location_reason=EvidenceLocationReason.LOCATION_VALID,
        ),
    )
    mapped = map_ai_review_assessments(analysis.id, domain_assessments)
    persisted = await assessments.create_many(mapped)
    direct = await assessments.create(
        analysis_id=analysis.id,
        candidate_index=3,
        title="Fourth candidate",
        severity="low",
        confidence="low",
        file_path="src/fourth.py",
        line_number=4,
        problem="Fourth problem",
        evidence="fourth()",
        why_it_matters="Fourth impact",
        suggested_fix="Fourth fix",
        recommended_validation="Validate the fourth candidate.",
        evidence_match_status="unverifiable",
        evidence_match_reason="location_unverifiable",
        location_reason=None,
    )

    assert len(persisted) == 3
    assert all(isinstance(item, AIReviewAssessment) for item in persisted)
    retrieved = await assessments.get_by_analysis(analysis.id)
    assert [item.candidate_index for item in retrieved] == [0, 1, 2, 3]
    assert [item.title for item in retrieved] == [
        "First candidate",
        "Second candidate",
        "Third candidate",
        "Fourth candidate",
    ]
    assert retrieved[0].recommended_validation == (
        domain_assessments[0].candidate.recommended_validation
    )
    assert retrieved[0].evidence_match_status == "matched"
    assert retrieved[0].evidence_match_reason == "exact_match"
    assert retrieved[0].location_reason == "location_valid"
    assert retrieved[1].evidence_match_status == "mismatched"
    assert retrieved[1].evidence_match_reason == "content_mismatch"
    assert retrieved[1].location_reason is None
    assert retrieved[3].evidence_match_status == "unverifiable"
    assert retrieved[3].evidence_match_reason == "location_unverifiable"
    assert retrieved[3].location_reason is None
    assert (await assessments.get_by_id(persisted[1].id)).candidate_index == 1
    assert (
        await assessments.get_by_analysis_and_candidate_index(analysis.id, 2)
    ).title == "Third candidate"
    matched_page = await assessments.get_by_evidence_status(
        analysis.id,
        "matched",
        limit=1,
        offset=1,
    )
    assert [item.candidate_index for item in matched_page] == [2]
    assert direct.candidate_index == 3


async def test_ai_review_assessment_repository_enforces_evidence_consistency(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(postgres_session, repository_id)
    analysis = await _create_analysis(postgres_session, pull_request_id)

    with pytest.raises(IntegrityError):
        await AIReviewAssessmentRepository(postgres_session).create(
            analysis_id=analysis.id,
            candidate_index=0,
            title="Inconsistent assessment",
            severity="high",
            confidence="medium",
            file_path="src/inconsistent.py",
            line_number=1,
            problem="Inconsistent problem",
            evidence="inconsistent()",
            why_it_matters="Inconsistent impact",
            suggested_fix="Inconsistent fix",
            recommended_validation="Validate the candidate.",
            evidence_match_status="matched",
            evidence_match_reason="content_mismatch",
        )
    await postgres_session.rollback()


async def test_ai_review_assessment_repository_enforces_candidate_uniqueness(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(
        postgres_session,
        pull_request_id,
    )
    analysis_id = analysis.id

    assessments = AIReviewAssessmentRepository(postgres_session)

    original = await assessments.create(
        analysis_id=analysis_id,
        candidate_index=0,
        title="Original candidate",
        severity="high",
        confidence="medium",
        file_path="src/original.py",
        line_number=1,
        problem="Original problem",
        evidence="original()",
        why_it_matters="Original impact",
        suggested_fix="Original fix",
        recommended_validation="Validate original.",
        evidence_match_status="matched",
        evidence_match_reason="exact_match",
        location_reason="location_valid",
    )
    original_id = original.id

    await postgres_session.commit()

    with pytest.raises(IntegrityError):
        await assessments.create(
            analysis_id=analysis_id,
            candidate_index=0,
            title="Duplicate candidate index",
            severity="low",
            confidence="low",
            file_path="src/duplicate.py",
            line_number=2,
            problem="Duplicate problem",
            evidence="duplicate()",
            why_it_matters="Duplicate impact",
            suggested_fix="Duplicate fix",
            recommended_validation="Validate duplicate.",
            evidence_match_status="matched",
            evidence_match_reason="exact_match",
            location_reason="location_valid",
        )

    await postgres_session.rollback()

    recovered = await assessments.get_by_analysis_and_candidate_index(
        analysis_id,
        0,
    )

    assert recovered is not None
    assert recovered.id == original_id


async def test_ai_review_assessment_repository_enforces_analysis_foreign_key(
    postgres_session: AsyncSession,
) -> None:
    with pytest.raises(IntegrityError):
        await AIReviewAssessmentRepository(postgres_session).create(
            analysis_id=uuid4(),
            candidate_index=0,
            title="Orphan assessment",
            severity="high",
            confidence="medium",
            file_path="src/orphan.py",
            line_number=1,
            problem="Orphan problem",
            evidence="orphan()",
            why_it_matters="Orphan impact",
            suggested_fix="Orphan fix",
            recommended_validation="Validate the orphan.",
            evidence_match_status="matched",
            evidence_match_reason="exact_match",
        )
    await postgres_session.rollback()


async def test_analysis_repository_stores_missing_json_context_as_sql_null(
    postgres_session: AsyncSession,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )

    analysis = await _create_analysis(
        postgres_session,
        pull_request_id,
    )

    repository_context_is_null = await postgres_session.scalar(
        select(Analysis.repository_context.is_(None)).where(Analysis.id == analysis.id)
    )

    assert repository_context_is_null is True


@pytest.mark.parametrize(
    ("existing_token", "existing_expiry"),
    [
        (None, None),
        (uuid4(), None),
        (None, datetime(2000, 1, 1, tzinfo=UTC)),
    ],
)
async def test_analysis_repository_does_not_reclaim_incomplete_lease(
    postgres_session: AsyncSession,
    existing_token: UUID | None,
    existing_expiry: datetime | None,
) -> None:
    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )
    analysis = await _create_analysis(postgres_session, pull_request_id)

    analysis.status = "running"
    analysis.started_at = datetime(2000, 1, 1, tzinfo=UTC)
    analysis.lease_token = existing_token
    analysis.lease_expires_at = existing_expiry

    await postgres_session.flush()

    claimed = await AnalysisRepository(postgres_session).claim_for_execution(
        analysis.id,
        lease_token=uuid4(),
        lease_seconds=300,
    )

    assert claimed is None


async def test_analysis_repository_allows_only_one_concurrent_claim(
    postgres_engine: AsyncEngine,
) -> None:
    session_factory = async_sessionmaker(
        postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    start_barrier = asyncio.Barrier(2)

    repository_id: UUID | None = None
    pull_request_id: UUID | None = None
    analysis_id: UUID | None = None

    try:
        async with session_factory.begin() as setup_session:
            repository_id = await _create_repository(setup_session)
            pull_request_id = await _create_pull_request(
                setup_session,
                repository_id,
            )
            analysis = await _create_analysis(
                setup_session,
                pull_request_id,
            )
            analysis_id = analysis.id

        tokens = [uuid4(), uuid4()]

        async def attempt_claim(token: UUID) -> Analysis | None:
            async with session_factory.begin() as session:
                await start_barrier.wait()

                return await AnalysisRepository(session).claim_for_execution(
                    analysis_id,
                    lease_token=token,
                    lease_seconds=300,
                )

        results = await asyncio.gather(
            attempt_claim(tokens[0]),
            attempt_claim(tokens[1]),
        )

        successful_claims = [result for result in results if result is not None]

        assert len(successful_claims) == 1
        assert successful_claims[0].lease_token in tokens

        async with session_factory() as verify_session:
            persisted = await verify_session.get(Analysis, analysis_id)

            assert persisted is not None
            assert persisted.status == "running"
            assert persisted.lease_token == successful_claims[0].lease_token

    finally:
        if analysis_id is not None:
            async with session_factory.begin() as cleanup_session:
                await cleanup_session.execute(
                    text("DELETE FROM analyses WHERE id = :record_id"),
                    {"record_id": analysis_id},
                )
                await cleanup_session.execute(
                    text("DELETE FROM pull_requests WHERE id = :record_id"),
                    {"record_id": pull_request_id},
                )
                await cleanup_session.execute(
                    text("DELETE FROM repositories WHERE id = :record_id"),
                    {"record_id": repository_id},
                )


async def test_analysis_repository_allows_only_one_concurrent_reclaim_of_expired_lease(
    postgres_engine: AsyncEngine,
) -> None:
    """Only one worker can reclaim the same expired analysis lease."""

    session_factory = async_sessionmaker(
        postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    start_barrier = asyncio.Barrier(2)

    repository_id: UUID | None = None
    pull_request_id: UUID | None = None
    analysis_id: UUID | None = None

    expired_token = uuid4()

    try:
        # Create an analysis and commit an already-expired running lease.
        async with session_factory.begin() as setup_session:
            repository_id = await _create_repository(setup_session)

            pull_request_id = await _create_pull_request(
                setup_session,
                repository_id,
            )

            analysis = await _create_analysis(
                setup_session,
                pull_request_id,
            )

            analysis_id = analysis.id

            analysis.status = "running"
            analysis.started_at = datetime.now(UTC) - timedelta(minutes=10)
            analysis.completed_at = None
            analysis.lease_token = expired_token
            analysis.lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)

        tokens = [uuid4(), uuid4()]
        backend_pids: list[int] = []

        async def attempt_reclaim(token: UUID) -> Analysis | None:
            async with session_factory.begin() as session:
                backend_pid = await session.scalar(text("SELECT pg_backend_pid()"))

                assert isinstance(backend_pid, int)
                backend_pids.append(backend_pid)

                # Both workers start their claim attempt together.
                await start_barrier.wait()

                return await AnalysisRepository(session).claim_for_execution(
                    analysis_id,
                    lease_token=token,
                    lease_seconds=300,
                )

        results = await asyncio.wait_for(
            asyncio.gather(
                attempt_reclaim(tokens[0]),
                attempt_reclaim(tokens[1]),
            ),
            timeout=15,
        )

        successful_claims = [result for result in results if result is not None]

        # Verify two genuinely independent PostgreSQL connections.
        assert len(set(backend_pids)) == 2

        # Exactly one worker must own the reclaimed analysis.
        assert len(successful_claims) == 1

        winning_token = successful_claims[0].lease_token

        assert winning_token in tokens

        # The original owner must no longer be able to renew the lease.
        async with session_factory.begin() as stale_session:
            stale_renewal = await AnalysisRepository(stale_session).renew_lease(
                analysis_id,
                lease_token=expired_token,
                lease_seconds=300,
            )

        assert stale_renewal is None

        # Verify the final state from a separate session.
        async with session_factory() as verify_session:
            persisted = await verify_session.get(Analysis, analysis_id)

            assert persisted is not None
            assert persisted.status == "running"
            assert persisted.lease_token == winning_token
            assert persisted.lease_expires_at is not None

    finally:
        # Delete only records successfully created by this test.
        if (
            analysis_id is not None
            or pull_request_id is not None
            or repository_id is not None
        ):
            async with session_factory.begin() as cleanup_session:
                if analysis_id is not None:
                    await cleanup_session.execute(
                        text("DELETE FROM analyses WHERE id = :record_id"),
                        {"record_id": analysis_id},
                    )

                if pull_request_id is not None:
                    await cleanup_session.execute(
                        text("DELETE FROM pull_requests WHERE id = :record_id"),
                        {"record_id": pull_request_id},
                    )

                if repository_id is not None:
                    await cleanup_session.execute(
                        text("DELETE FROM repositories WHERE id = :record_id"),
                        {"record_id": repository_id},
                    )


async def _create_claimed_analysis(
    session: AsyncSession,
) -> tuple[Analysis, UUID]:
    repository_id = await _create_repository(session)
    pull_request_id = await _create_pull_request(session, repository_id)
    analysis = await _create_analysis(session, pull_request_id)

    lease_token = uuid4()

    claimed = await AnalysisRepository(session).claim_for_execution(
        analysis.id,
        lease_token=lease_token,
        lease_seconds=300,
    )

    assert claimed is not None
    assert claimed.started_at is not None

    return claimed, lease_token


async def test_analysis_repository_completes_owned_analysis(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)
    assert analysis.started_at is not None

    completed_at = analysis.started_at + timedelta(minutes=1)
    comments = [
        {
            "path": "src/auth.py",
            "line": 12,
            "side": "RIGHT",
            "body": "Potential security issue.",
        }
    ]
    repository_context = {"commit_sha": "a" * 40}

    completed = await AnalysisRepository(postgres_session).complete_owned(
        analysis.id,
        lease_token=lease_token,
        status="succeeded",
        completed_at=completed_at,
        files_analyzed=6,
        ai_review_summary="Review completed.",
        prepared_review_comments=comments,
        ai_execution_telemetry={"tokens": 1200},
        repository_context=repository_context,
        files_with_unavailable_mapping=["large.bin"],
    )

    assert completed is not None

    await postgres_session.refresh(analysis)

    assert analysis.status == "succeeded"
    assert analysis.completed_at == completed_at
    assert analysis.files_analyzed == 6
    assert analysis.ai_review_summary == "Review completed."
    assert analysis.prepared_review_comments == comments
    assert analysis.ai_execution_telemetry == {"tokens": 1200}
    assert analysis.repository_context == repository_context
    assert analysis.files_with_unavailable_mapping == ["large.bin"]
    assert analysis.lease_token is None
    assert analysis.lease_expires_at is None


async def test_analysis_repository_rejects_completion_with_wrong_token(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)
    assert analysis.started_at is not None

    result = await AnalysisRepository(postgres_session).complete_owned(
        analysis.id,
        lease_token=uuid4(),
        status="succeeded",
        completed_at=analysis.started_at + timedelta(minutes=1),
        files_analyzed=5,
        ai_review_summary=None,
        ai_execution_telemetry=None,
    )

    assert result is None

    await postgres_session.refresh(analysis)

    assert analysis.status == "running"
    assert analysis.lease_token == lease_token
    assert analysis.lease_expires_at is not None


async def test_analysis_repository_rejects_completion_with_expired_lease(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)

    analysis.lease_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await postgres_session.flush()

    result = await AnalysisRepository(postgres_session).complete_owned(
        analysis.id,
        lease_token=lease_token,
        status="succeeded",
        completed_at=datetime.now(UTC),
        files_analyzed=5,
        ai_review_summary=None,
        ai_execution_telemetry=None,
    )

    assert result is None

    await postgres_session.refresh(analysis)

    assert analysis.status == "running"
    assert analysis.lease_token == lease_token
    assert analysis.lease_expires_at is not None
    assert analysis.lease_expires_at <= datetime.now(UTC)


async def test_analysis_repository_rejects_completion_before_started_at(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)
    assert analysis.started_at is not None

    result = await AnalysisRepository(postgres_session).complete_owned(
        analysis.id,
        lease_token=lease_token,
        status="succeeded",
        completed_at=analysis.started_at - timedelta(seconds=1),
        files_analyzed=5,
        ai_review_summary=None,
        ai_execution_telemetry=None,
    )

    assert result is None

    await postgres_session.refresh(analysis)

    assert analysis.status == "running"
    assert analysis.lease_token == lease_token


async def test_analysis_repository_terminates_owned_analysis_as_failed(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)
    assert analysis.started_at is not None

    completed_at = analysis.started_at + timedelta(minutes=1)

    result = await AnalysisRepository(postgres_session).terminate_owned(
        analysis.id,
        lease_token=lease_token,
        status="failed",
        completed_at=completed_at,
    )

    assert result is not None

    await postgres_session.refresh(analysis)

    assert analysis.status == "failed"
    assert analysis.completed_at == completed_at
    assert analysis.lease_token is None
    assert analysis.lease_expires_at is None


async def test_analysis_repository_terminates_owned_analysis_as_cancelled(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)
    assert analysis.started_at is not None

    completed_at = analysis.started_at + timedelta(minutes=1)

    result = await AnalysisRepository(postgres_session).terminate_owned(
        analysis.id,
        lease_token=lease_token,
        status="cancelled",
        completed_at=completed_at,
    )

    assert result is not None

    await postgres_session.refresh(analysis)

    assert analysis.status == "cancelled"
    assert analysis.completed_at == completed_at
    assert analysis.lease_token is None
    assert analysis.lease_expires_at is None


async def test_analysis_repository_rejects_termination_with_wrong_token(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)
    assert analysis.started_at is not None

    result = await AnalysisRepository(postgres_session).terminate_owned(
        analysis.id,
        lease_token=uuid4(),
        status="failed",
        completed_at=analysis.started_at + timedelta(minutes=1),
    )

    assert result is None

    await postgres_session.refresh(analysis)

    assert analysis.status == "running"
    assert analysis.lease_token == lease_token
    assert analysis.lease_expires_at is not None


async def test_analysis_repository_rejects_termination_with_expired_lease(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)

    analysis.lease_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await postgres_session.flush()

    result = await AnalysisRepository(postgres_session).terminate_owned(
        analysis.id,
        lease_token=lease_token,
        status="cancelled",
        completed_at=datetime.now(UTC),
    )

    assert result is None

    await postgres_session.refresh(analysis)

    assert analysis.status == "running"
    assert analysis.lease_token == lease_token
    assert analysis.lease_expires_at is not None


async def test_analysis_repository_rejects_termination_before_started_at(
    postgres_session: AsyncSession,
) -> None:
    analysis, lease_token = await _create_claimed_analysis(postgres_session)
    assert analysis.started_at is not None

    result = await AnalysisRepository(postgres_session).terminate_owned(
        analysis.id,
        lease_token=lease_token,
        status="cancelled",
        completed_at=analysis.started_at - timedelta(seconds=1),
    )

    assert result is None

    await postgres_session.refresh(analysis)

    assert analysis.status == "running"
    assert analysis.lease_token == lease_token


async def test_analysis_repository_scopes_history_and_detail_to_requester(
    postgres_session: AsyncSession,
) -> None:
    user_a_id = "123456789"
    user_b_id = "987654321"

    repository_id = await _create_repository(postgres_session)
    pull_request_id = await _create_pull_request(
        postgres_session,
        repository_id,
    )

    analyses = AnalysisRepository(postgres_session)

    # Create two analyses belonging to User A.
    user_a_analysis_1 = await _create_owned_analysis(
        postgres_session,
        pull_request_id,
        requester_github_user_id=user_a_id,
        requester_github_login="user-a",
    )

    user_a_analysis_2 = await _create_owned_analysis(
        postgres_session,
        pull_request_id,
        requester_github_user_id=user_a_id,
        requester_github_login="user-a",
    )

    # Create one analysis belonging to User B.
    user_b_analysis = await _create_owned_analysis(
        postgres_session,
        pull_request_id,
        requester_github_user_id=user_b_id,
        requester_github_login="user-b",
    )

    # Also create an unowned legacy analysis.
    await _create_analysis(postgres_session, pull_request_id)

    # Check User A's history.
    user_a_records, user_a_total = await analyses.list_recent_for_requester(
        requester_github_user_id=user_a_id,
    )

    assert user_a_total == 2
    assert {record.analysis.id for record in user_a_records} == {
        user_a_analysis_1.id,
        user_a_analysis_2.id,
    }

    # Check User B's history.
    user_b_records, user_b_total = await analyses.list_recent_for_requester(
        requester_github_user_id=user_b_id,
    )

    assert user_b_total == 1
    assert {record.analysis.id for record in user_b_records} == {user_b_analysis.id}

    # User A can access their own analysis.
    user_a_detail = await analyses.get_by_id_for_requester(
        user_a_analysis_1.id,
        requester_github_user_id=user_a_id,
    )

    assert user_a_detail is not None
    assert user_a_detail.id == user_a_analysis_1.id

    # User A must not access User B's analysis.
    foreign_detail = await analyses.get_by_id_for_requester(
        user_b_analysis.id,
        requester_github_user_id=user_a_id,
    )

    assert foreign_detail is None

    # User B can access their own analysis.
    user_b_detail = await analyses.get_by_id_for_requester(
        user_b_analysis.id,
        requester_github_user_id=user_b_id,
    )

    assert user_b_detail is not None
    assert user_b_detail.id == user_b_analysis.id
