import pytest

from codeguard.db.mappers import map_persisted_review_comments
from codeguard.review.comment_models import InlineReviewComment


def make_payload() -> dict[str, object]:
    return {
        "path": "src/auth.py",
        "line": 12,
        "side": "RIGHT",
        "body": "Potentially unsafe dynamic execution.",
    }


def test_mapper_returns_empty_tuple_for_empty_list() -> None:
    assert map_persisted_review_comments([]) == ()


def test_mapper_reconstructs_valid_comment() -> None:
    result = map_persisted_review_comments([make_payload()])

    assert len(result) == 1
    assert isinstance(result[0], InlineReviewComment)
    assert result[0] == InlineReviewComment(
        path="src/auth.py",
        line=12,
        body="Potentially unsafe dynamic execution.",
    )


def test_mapper_preserves_comment_order() -> None:
    first = make_payload()
    second = {
        "path": "src/database.py",
        "line": 25,
        "side": "RIGHT",
        "body": "Use parameterized queries.",
    }

    result = map_persisted_review_comments([first, second])

    assert [comment.path for comment in result] == [
        "src/auth.py",
        "src/database.py",
    ]


def test_mapper_rejects_missing_prepared_comments() -> None:
    with pytest.raises(ValueError, match="missing"):
        map_persisted_review_comments(None)


@pytest.mark.parametrize(
    "record",
    [
        None,
        "invalid",
        123,
        [],
    ],
)
def test_mapper_rejects_non_object_records(record: object) -> None:
    with pytest.raises(ValueError, match="must be an object"):
        map_persisted_review_comments([record])


@pytest.mark.parametrize(
    "record",
    [
        {"path": "src/auth.py", "line": 12, "side": "RIGHT"},
        {
            "path": "src/auth.py",
            "line": 12,
            "side": "RIGHT",
            "body": "comment",
            "unexpected": "field",
        },
    ],
)
def test_mapper_rejects_missing_or_extra_fields(
    record: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match="exactly"):
        map_persisted_review_comments([record])


@pytest.mark.parametrize(
    "line",
    [
        True,
        False,
        1.5,
        "12",
    ],
)
def test_mapper_rejects_invalid_line_types(line: object) -> None:
    payload = make_payload()
    payload["line"] = line

    with pytest.raises(ValueError, match="integer"):
        map_persisted_review_comments([payload])


def test_mapper_rejects_unsupported_side() -> None:
    payload = make_payload()
    payload["side"] = "LEFT"

    with pytest.raises(ValueError, match="RIGHT"):
        map_persisted_review_comments([payload])


def test_mapper_rejects_invalid_comment_path() -> None:
    payload = make_payload()
    payload["path"] = "../outside.py"

    with pytest.raises(ValueError, match="Invalid persisted"):
        map_persisted_review_comments([payload])


def test_mapper_rejects_empty_comment_body() -> None:
    payload = make_payload()
    payload["body"] = " "

    with pytest.raises(ValueError, match="Invalid persisted"):
        map_persisted_review_comments([payload])
