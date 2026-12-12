
"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Clock3,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";

import {
  isReviewHistoryDetail,
  isReviewHistoryPage,
  type ReviewHistoryDetail,
  type ReviewHistoryItem,
  type ReviewHistoryPage,
  type ReviewSeverity,
} from "../lib/review-history";

import styles from "./review-history.module.css";

const PAGE_SIZE = 10;

const severityLevels: ReviewSeverity[] = [
  "critical",
  "high",
  "medium",
  "low",
  "info",
];

function getErrorMessage(
  payload: unknown,
  fallback: string,
): string {
  if (
    typeof payload === "object" &&
    payload !== null &&
    "detail" in payload &&
    typeof payload.detail === "string"
  ) {
    return payload.detail;
  }

  return fallback;
}

function formatDate(value: string): string {
  const date = new Date(value);

  if (!Number.isFinite(date.getTime())) {
    return value;
  }

  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function statusLabel(status: string): string {
  return status.replaceAll("_", " ").toUpperCase();
}

export default function ReviewHistory() {
  const [history, setHistory] =
    useState<ReviewHistoryPage | null>(null);

  const [selected, setSelected] =
    useState<ReviewHistoryDetail | null>(null);

  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [detailLoading, setDetailLoading] =
    useState<string | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  const loadHistory = useCallback(
    async (offset = 0, append = false) => {
      if (append) {
        setLoadingMore(true);
      } else {
        setLoading(true);
        setError(null);
      }

      try {
        const response = await fetch(
          `/api/reviews/history?limit=${PAGE_SIZE}&offset=${offset}`,
          {
            method: "GET",
            headers: {
              Accept: "application/json",
            },
            cache: "no-store",
          },
        );

        const payload: unknown = await response
          .json()
          .catch(() => null);

        if (!response.ok) {
          throw new Error(
            getErrorMessage(
              payload,
              "Could not load review history.",
            ),
          );
        }

        if (!isReviewHistoryPage(payload)) {
          throw new Error(
            "The backend returned an invalid history response.",
          );
        }

        setHistory((current) => ({
          ...payload,
          items:
            append && current
              ? [...current.items, ...payload.items]
              : payload.items,
        }));
      } catch (caught) {
        const message =
          caught instanceof Error
            ? caught.message
            : "An unexpected history error occurred.";

        setError(message);
      } finally {
        setLoading(false);
        setLoadingMore(false);
      }
    },
    [],
  );

  useEffect(() => {
  let cancelled = false;

  async function loadInitialHistory() {
    try {
      const response = await fetch(
        `/api/reviews/history?limit=${PAGE_SIZE}&offset=0`,
        {
          method: "GET",
          headers: {
            Accept: "application/json",
          },
          cache: "no-store",
        },
      );

      const payload: unknown = await response
        .json()
        .catch(() => null);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            payload,
            "Could not load review history.",
          ),
        );
      }

      if (!isReviewHistoryPage(payload)) {
        throw new Error(
          "The backend returned an invalid history response.",
        );
      }

      if (!cancelled) {
        setHistory(payload);
      }
    } catch (caught) {
      if (!cancelled) {
        setError(
          caught instanceof Error
            ? caught.message
            : "An unexpected history error occurred.",
        );
      }
    } finally {
      if (!cancelled) {
        setLoading(false);
      }
    }
  }

  void loadInitialHistory();

  return () => {
    cancelled = true;
  };
}, []);

  const openDetail = async (item: ReviewHistoryItem) => {
    setDetailLoading(item.analysis_id);
    setDetailError(null);
    setSelected(null);

    try {
      const response = await fetch(
        `/api/reviews/history/detail?analysis_id=${encodeURIComponent(
          item.analysis_id,
        )}`,
        {
          method: "GET",
          headers: {
            Accept: "application/json",
          },
          cache: "no-store",
        },
      );

      const payload: unknown = await response
        .json()
        .catch(() => null);

      if (!response.ok) {
        throw new Error(
          getErrorMessage(
            payload,
            "Could not load the saved review.",
          ),
        );
      }

      if (!isReviewHistoryDetail(payload)) {
        throw new Error(
          "The backend returned an invalid review detail.",
        );
      }

      setSelected(payload);
    } catch (caught) {
      setDetailError(
        caught instanceof Error
          ? caught.message
          : "An unexpected detail error occurred.",
      );
    } finally {
      setDetailLoading(null);
    }
  };

  const hasMore =
    history !== null &&
    history.items.length < history.total;

  return (
    <article
      className={`panel ${styles.panel}`}
      id="review-history"
    >
      <div className={styles.header}>
        <div>
          <div className={styles.kicker}>
            <Clock3 size={14} />
            REVIEW HISTORY
          </div>

          <h2>Recent analyses</h2>

          <p>
            Previously completed and saved pull request reviews.
          </p>
        </div>

        <button
          type="button"
          className={styles.refreshButton}
          onClick={() => void loadHistory()}
          disabled={loading || loadingMore}
          aria-label="Refresh review history"
        >
          <RefreshCw
            size={16}
            className={loading ? styles.spinning : ""}
          />
        </button>
      </div>

      {loading && !history && (
        <div className={styles.message} role="status">
          Loading saved analyses...
        </div>
      )}

      {error && (
        <div className={styles.error} role="alert">
          <AlertCircle size={17} />
          <span>{error}</span>

          <button
            type="button"
            onClick={() => void loadHistory()}
          >
            Retry
          </button>
        </div>
      )}

      {!loading && !error && history?.items.length === 0 && (
        <div className={styles.emptyState}>
          <div className={styles.emptyIcon}>
            <ShieldCheck size={25} />
          </div>

          <strong>No saved analyses yet</strong>

          <span>
            Reviews will appear here after CodeGuard saves their results.
          </span>

          <a href="#analyze">
            Start a pull request review
            <ArrowUpRight size={15} />
          </a>
        </div>
      )}

      {history && history.items.length > 0 && (
        <>
          <div className={styles.list}>
            {history.items.map((item) => (
              <div
                className={styles.historyItem}
                key={item.analysis_id}
              >
                <button
                  type="button"
                  className={styles.itemButton}
                  onClick={() => void openDetail(item)}
                  disabled={detailLoading !== null}
                >
                  <div className={styles.itemMain}>
                    <strong>
                      {item.owner}/{item.repo} · PR #{item.pull_number}
                    </strong>

                    <span className={styles.itemTitle}>
                      {item.title}
                    </span>

                    <span className={styles.itemMeta}>
                      {formatDate(item.created_at)}
                      {" · "}
                      {item.files_analyzed} files
                      {" · "}
                      {item.total_findings} findings
                    </span>
                  </div>

                  <span
                    className={`${styles.status} ${
                      styles[`status_${item.status}`]
                    }`}
                  >
                    {statusLabel(item.status)}
                  </span>
                </button>

                <a
                  href={item.html_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.githubLink}
                  aria-label={`Open GitHub pull request ${item.pull_number}`}
                >
                  <ArrowUpRight size={15} />
                </a>

                {detailLoading === item.analysis_id && (
                  <span className={styles.itemLoading}>
                    Loading report...
                  </span>
                )}
              </div>
            ))}
          </div>

          <div className={styles.pagination}>
            <span>
              Showing {history.items.length} of {history.total}
            </span>

            {hasMore && (
              <button
                type="button"
                onClick={() =>
                  void loadHistory(history.items.length, true)
                }
                disabled={loadingMore}
              >
                {loadingMore ? "Loading..." : "Load more"}
              </button>
            )}
          </div>
        </>
      )}

      {detailError && (
        <div className={styles.error} role="alert">
          <AlertCircle size={17} />
          <span>{detailError}</span>
        </div>
      )}

      {selected && (
        <section className={styles.detail}>
          <div className={styles.detailHeader}>
            <div>
              <div className={styles.kicker}>
                SAVED REVIEW
              </div>

              <h3>{selected.item.title}</h3>

              <p>
                {selected.item.owner}/{selected.item.repo}
                {" · "}
                PR #{selected.item.pull_number}
              </p>
            </div>

            <button
              type="button"
              onClick={() => setSelected(null)}
              className={styles.closeButton}
              aria-label="Close saved report"
            >
              Close
            </button>
          </div>

          {!selected.report ? (
            <div className={styles.message}>
              This analysis has no completed report available.
              Current status: {statusLabel(selected.item.status)}.
            </div>
          ) : (
            <>
              <div className={styles.summary}>
                <div>
                  <span>Files analyzed</span>
                  <strong>
                    {selected.report.files_analyzed}
                  </strong>
                </div>

                <div>
                  <span>Findings</span>
                  <strong>
                    {selected.report.total_findings}
                  </strong>
                </div>

                <div>
                  <span>Head commit</span>
                  <strong>
                    {selected.report.head_sha.slice(0, 7)}
                  </strong>
                </div>
              </div>

              <div className={styles.severityGrid}>
                {severityLevels.map((severity) => (
                  <div
                    key={severity}
                    className={styles.severityCard}
                  >
                    <span>{severity}</span>

                    <strong>
                      {selected.report?.severity_counts[severity]}
                    </strong>
                  </div>
                ))}
              </div>

              {selected.report.findings.length === 0 ? (
                <div className={styles.message}>
                  No findings were returned by the configured rules.
                  This does not guarantee the absence of vulnerabilities.
                </div>
              ) : (
                <div className={styles.findings}>
                  <h4>Saved findings</h4>

                  {selected.report.findings.map((finding) => (
                    <article
                      className={styles.finding}
                      key={finding.fingerprint}
                    >
                      <div className={styles.findingHeading}>
                        <strong>{finding.title}</strong>

                        <span>
                          {finding.severity.toUpperCase()}
                        </span>
                      </div>

                      <p>{finding.message}</p>

                      <div className={styles.location}>
                        {finding.file_path}:{finding.line_number}
                        {" · "}
                        {finding.cwe}
                      </div>

                      <div className={styles.findingDetail}>
                        <strong>Evidence</strong>
                        <pre>
                          <code>{finding.evidence}</code>
                        </pre>
                      </div>

                      <div className={styles.findingDetail}>
                        <strong>Recommended remediation</strong>
                        <p>{finding.remediation}</p>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </>
          )}
        </section>
      )}
    </article>
  );
}
