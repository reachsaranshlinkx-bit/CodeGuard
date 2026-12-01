from collections.abc import Mapping, Sequence

from codeguard.review.comment_models import InlineReviewComment


def map_persisted_review_comments(
    records: Sequence[object] | None,
) -> tuple[InlineReviewComment, ...]:
    """Reconstruct validated inline comments from persisted JSON records."""

    if records is None:
        raise ValueError(
            "Prepared review comments are missing; "
            "the persisted review cannot be safely reconstructed."
        )

    expected_keys = {"path", "line", "side", "body"}
    comments: list[InlineReviewComment] = []

    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise ValueError(
                f"Persisted review comment at index {index} must be an object."
            )

        if set(record.keys()) != expected_keys:
            raise ValueError(
                f"Persisted review comment at index {index} "
                "must contain exactly path, line, side and body."
            )

        path = record["path"]
        line = record["line"]
        side = record["side"]
        body = record["body"]

        if not isinstance(path, str):
            raise ValueError("Persisted comment path must be a string.")

        if isinstance(line, bool) or not isinstance(line, int):
            raise ValueError("Persisted comment line must be an integer.")

        if not isinstance(side, str) or side != "RIGHT":
            raise ValueError("Persisted comment side must be RIGHT.")

        if not isinstance(body, str):
            raise ValueError("Persisted comment body must be a string.")

        try:
            comment = InlineReviewComment(
                path=path,
                line=line,
                body=body,
            )
        except ValueError as exc:
            raise ValueError(
                f"Invalid persisted review comment at index {index}: {exc}"
            ) from exc

        comments.append(comment)

    return tuple(comments)
