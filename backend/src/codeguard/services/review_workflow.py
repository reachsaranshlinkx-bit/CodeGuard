from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from codeguard.context.symbols import RepositorySymbolIndex
from codeguard.db.mappers import (
    map_ai_review_assessments,
    map_review_findings,
)
from codeguard.db.repositories import (
    AIReviewAssessmentRepository,
    AnalysisRepository,
    FindingRepository,
    PullRequestRepository,
    RepositoryRepository,
    WebhookReviewDeliveryRepository,
)
from codeguard.github.schemas import GitHubPullRequest, GitHubRepository
from codeguard.review.comment_mapper import build_inline_review_comments
from codeguard.review.finding_models import ReviewReport
from codeguard.review.report_builder import build_review_report
from codeguard.services.analysis_lease_heartbeat import (
    AnalysisLeaseHeartbeat,
)
from codeguard.services.pull_request_analyzer import (
    PullRequestAnalysisResult,
    PullRequestAnalyzer,
)

logger = logging.getLogger(__name__)


class GitHubMetadataClient(Protocol):
    """GitHub metadata operations required by the review workflow."""

    async def get_repository(
        self,
        owner: str,
        repo: str,
    ) -> GitHubRepository: ...

    async def get_pull_request(
        self,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> GitHubPullRequest: ...


@dataclass(frozen=True, slots=True)
class ReviewWorkflowResult:
    """Analysis result and identifiers for its persisted database records."""

    repository_id: UUID
    pull_request_id: UUID
    analysis_id: UUID
    analysis: PullRequestAnalysisResult
    report: ReviewReport


class ReviewWorkflowService:
    """Coordinate GitHub analysis and PostgreSQL persistence.

    Database transactions are short and owned by this application service.
    GitHub calls, static analysis and AI execution run outside transactions.
    Review publishing remains the responsibility of the calling application
    workflow.
    """

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        github_client: GitHubMetadataClient,
        analyzer: PullRequestAnalyzer,
        lease_seconds: int = 300,
    ) -> None:
        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, int)
            or lease_seconds <= 0
        ):
            raise ValueError("lease_seconds must be a positive integer.")

        self._session_factory = session_factory
        self._github_client = github_client
        self._analyzer = analyzer
        self._lease_seconds = lease_seconds

    async def execute(
        self,
        *,
        owner: str,
        repo: str,
        pull_number: int,
        trigger_source: Literal["manual", "webhook", "system"],
        requester_github_user_id: str | None = None,
        requester_github_login: str | None = None,
        delivery_id: str | None = None,
    ) -> ReviewWorkflowResult:
        """Execute a pull request review and persist its complete result."""

        owner = owner.strip()
        repo = repo.strip()
        lease_token = uuid4()

        if not owner or not repo:
            raise ValueError("Repository owner and name must not be empty.")

        if (
            isinstance(pull_number, bool)
            or not isinstance(pull_number, int)
            or pull_number < 1
        ):
            raise ValueError("Pull request number must be positive.")

        # Retrieve GitHub metadata before opening a database transaction.
        github_repository = await self._github_client.get_repository(
            owner,
            repo,
        )
        github_pull_request = await self._github_client.get_pull_request(
            owner,
            repo,
            pull_number,
        )

        if github_pull_request.number != pull_number:
            raise ValueError("GitHub returned a different pull request number.")

        # Phase 1: Synchronize repository and PR metadata, create the
        # analysis record and atomically claim it for execution.
        async with self._session_factory() as session:
            async with session.begin():
                repository_repository = RepositoryRepository(session)
                pull_request_repository = PullRequestRepository(session)
                analysis_repository = AnalysisRepository(session)
                delivery_repository = WebhookReviewDeliveryRepository(session)

                repository = await repository_repository.get_by_github_repository_id(
                    github_repository.id
                )

                if repository is None:
                    repository = await repository_repository.create(
                        github_repository_id=github_repository.id,
                        owner_login=github_repository.owner.login,
                        name=github_repository.name,
                        private=github_repository.private,
                        html_url=str(github_repository.html_url),
                        description=github_repository.description,
                        default_branch=github_repository.default_branch,
                        language=github_repository.language,
                        github_created_at=github_repository.created_at,
                        github_updated_at=github_repository.updated_at,
                    )
                else:
                    repository = (
                        await repository_repository.update_by_github_repository_id(
                            github_repository_id=github_repository.id,
                            owner_login=github_repository.owner.login,
                            name=github_repository.name,
                            private=github_repository.private,
                            html_url=str(github_repository.html_url),
                            description=github_repository.description,
                            default_branch=github_repository.default_branch,
                            language=github_repository.language,
                            github_created_at=github_repository.created_at,
                            github_updated_at=github_repository.updated_at,
                        )
                    )

                    if repository is None:
                        raise RuntimeError(
                            "Repository disappeared during synchronization."
                        )

                pull_request = (
                    await pull_request_repository.get_by_repository_and_number(
                        repository.id,
                        github_pull_request.number,
                    )
                )

                if pull_request is None:
                    pull_request = await pull_request_repository.create(
                        repository_id=repository.id,
                        number=github_pull_request.number,
                        title=github_pull_request.title,
                        body=github_pull_request.body,
                        html_url=str(github_pull_request.html_url),
                        state=github_pull_request.state,
                        is_draft=github_pull_request.draft,
                        is_merged=github_pull_request.merged,
                        head_ref=github_pull_request.head.ref,
                        head_sha=github_pull_request.head.sha,
                        base_ref=github_pull_request.base.ref,
                        base_sha=github_pull_request.base.sha,
                        github_created_at=github_pull_request.created_at,
                        github_updated_at=github_pull_request.updated_at,
                    )
                else:
                    pull_request = (
                        await pull_request_repository.update_by_repository_and_number(
                            repository_id=repository.id,
                            number=github_pull_request.number,
                            title=github_pull_request.title,
                            body=github_pull_request.body,
                            html_url=str(github_pull_request.html_url),
                            state=github_pull_request.state,
                            is_draft=github_pull_request.draft,
                            is_merged=github_pull_request.merged,
                            head_ref=github_pull_request.head.ref,
                            head_sha=github_pull_request.head.sha,
                            base_ref=github_pull_request.base.ref,
                            base_sha=github_pull_request.base.sha,
                            github_created_at=github_pull_request.created_at,
                            github_updated_at=github_pull_request.updated_at,
                        )
                    )

                    if pull_request is None:
                        raise RuntimeError(
                            "Pull request disappeared during synchronization."
                        )

                analysis_record = await analysis_repository.create(
                    pull_request_id=pull_request.id,
                    head_sha=github_pull_request.head.sha,
                    base_sha=github_pull_request.base.sha,
                    repository_owner_login=github_repository.owner.login,
                    repository_name=github_repository.name,
                    pull_request_title=github_pull_request.title,
                    pull_request_html_url=str(github_pull_request.html_url),
                    requester_github_user_id=requester_github_user_id,
                    requester_github_login=requester_github_login,
                    trigger_source=trigger_source,
                )
                claimed_analysis = await analysis_repository.claim_for_execution(
                    analysis_record.id,
                    lease_token=lease_token,
                    lease_seconds=self._lease_seconds,
                )

                if claimed_analysis is None:
                    raise RuntimeError(
                        f"Analysis {analysis_record.id} could not be claimed."
                    )
                if delivery_id is not None:
                    await delivery_repository.associate(
                        delivery_id=delivery_id,
                        analysis_id=analysis_record.id,
                    )

                repository_id = repository.id
                pull_request_id = pull_request.id
                analysis_id = analysis_record.id

        try:
            # Phase 2: Execute GitHub retrieval, static analysis and AI
            # review while periodically renewing the PostgreSQL lease.
            analysis = await AnalysisLeaseHeartbeat(
                session_factory=self._session_factory,
                analysis_id=analysis_id,
                lease_token=lease_token,
                lease_seconds=self._lease_seconds,
            ).run(
                self._analyzer.analyze(
                    owner=owner,
                    repo=repo,
                    pull_number=pull_number,
                    pull_request=github_pull_request,
                )
            )

            # Phase 3: Build the review report and prepare GitHub comments.
            report = build_review_report(analysis)
            prepared_comments = build_inline_review_comments(
                report,
                analysis,
            )

            prepared_review_comments: list[dict[str, object]] = [
                cast(dict[str, object], comment.to_github_payload())
                for comment in prepared_comments
            ]

            # Prepare JSON-compatible context and telemetry.
            repository_context = self._serialize_repository_context(
                analysis.repository_context
            )

            ai_result = analysis.ai_review_result

            ai_execution_telemetry = (
                ai_result.telemetry.model_dump(mode="json")
                if ai_result is not None and ai_result.telemetry is not None
                else None
            )

            ai_assessments = ai_result.assessments if ai_result is not None else ()

            completion_status: Literal["succeeded", "partial"] = (
                "partial" if self._is_partial(analysis, report) else "succeeded"
            )

            # Phase 4: Persist all review results and complete the analysis
            # atomically in one transaction.
            async with self._session_factory() as session:
                async with session.begin():
                    await FindingRepository(session).create_many(
                        map_review_findings(
                            analysis_id,
                            report.findings,
                        )
                    )

                    await AIReviewAssessmentRepository(session).create_many(
                        map_ai_review_assessments(
                            analysis_id,
                            ai_assessments,
                        )
                    )

                    completed_analysis = await AnalysisRepository(
                        session
                    ).complete_owned(
                        analysis_id,
                        lease_token=lease_token,
                        status=completion_status,
                        completed_at=datetime.now(UTC),
                        prepared_review_comments=prepared_review_comments,
                        files_analyzed=report.files_analyzed,
                        files_with_unavailable_mapping=list(
                            report.files_with_unavailable_mapping
                        ),
                        ai_review_summary=report.ai_review_summary,
                        ai_execution_telemetry=ai_execution_telemetry,
                        repository_context=repository_context,
                    )

                    if completed_analysis is None:
                        raise RuntimeError(
                            f"Analysis {analysis_id} could not be completed."
                        )

            return ReviewWorkflowResult(
                repository_id=repository_id,
                pull_request_id=pull_request_id,
                analysis_id=analysis_id,
                analysis=analysis,
                report=report,
            )

        except asyncio.CancelledError:
            await self._terminate_analysis(
                analysis_id,
                lease_token=lease_token,
                status="cancelled",
            )
            raise

        except Exception:
            await self._terminate_analysis(
                analysis_id,
                lease_token=lease_token,
                status="failed",
            )
            raise

    @staticmethod
    def _serialize_repository_context(
        context: RepositorySymbolIndex | None,
    ) -> dict[str, object] | None:
        """Build a bounded, JSON-compatible repository context summary."""

        if context is None:
            return None

        files = context.files
        failures = context.failures

        return {
            "commit_sha": context.commit_sha,
            "is_complete": context.is_complete,
            "indexed_file_count": len(files),
            "tree_truncated": context.tree_truncated,
            "file_limit_reached": context.file_limit_reached,
            "failures": [
                {
                    "file_path": failure.file_path,
                    "stage": failure.stage,
                    "error_type": failure.error_type,
                }
                for failure in failures
            ],
        }

    @staticmethod
    def _is_partial(
        analysis: PullRequestAnalysisResult,
        report: ReviewReport,
    ) -> bool:
        """Determine whether the review contains incomplete analysis results."""

        if report.files_with_unavailable_mapping:
            return True

        if any(item.error is not None for item in analysis.files):
            return True

        if (
            analysis.repository_context is not None
            and not analysis.repository_context.is_complete
        ):
            return True

        return False

    async def _terminate_analysis(
        self,
        analysis_id: UUID,
        *,
        lease_token: UUID,
        status: Literal["failed", "cancelled"],
    ) -> None:
        """Persist a terminal lifecycle state without masking the original error."""

        try:
            async with self._session_factory() as session:
                async with session.begin():
                    await AnalysisRepository(session).terminate_owned(
                        analysis_id,
                        lease_token=lease_token,
                        status=status,
                        completed_at=datetime.now(UTC),
                    )
        except Exception:
            logger.exception(
                "analysis_terminal_state_persistence_failed",
                extra={
                    "analysis_id": str(analysis_id),
                    "target_status": status,
                },
            )
