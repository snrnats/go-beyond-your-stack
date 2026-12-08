import pytest

from go_beyond_your_stack.problems import ProblemError, json_pointer, validation_errors


@pytest.mark.parametrize(
    ("loc", "expected"),
    [
        (("body", 0, "level"), {"pointer": "/0/level"}),
        (("body", "skills", 2, "skill"), {"pointer": "/skills/2/skill"}),
        (("body",), {"pointer": ""}),
        (("path", "userId"), {"parameter": "userId"}),
        (("query", "limit"), {"parameter": "limit"}),
        (("header", "x-request-id"), {"parameter": "x-request-id"}),
    ],
)
def test_validation_error_location(loc, expected):
    errors = [{"type": "x", "loc": loc, "msg": "Invalid"}]

    assert validation_errors(errors) == [{"detail": "Invalid", **expected}]


def test_every_validation_error_is_listed_in_order():
    errors = [
        {"type": "x", "loc": ("body", 0, "skill"), "msg": "Unknown skill"},
        {"type": "y", "loc": ("body", 1, "level"), "msg": "Too high"},
    ]

    assert validation_errors(errors) == [
        {"detail": "Unknown skill", "pointer": "/0/skill"},
        {"detail": "Too high", "pointer": "/1/level"},
    ]


@pytest.mark.parametrize(
    ("path", "pointer"),
    [((), ""), (("a/b",), "/a~1b"), (("m~n", 0), "/m~0n/0")],
)
def test_json_pointer_escapes_reserved_characters(path, pointer):
    assert json_pointer(path) == pointer


def test_problem_error_takes_status_and_title_from_its_code():
    problem = ProblemError(code="not-found", detail="Goal 7 not found", extensions={"goalId": 7})

    assert (problem.code, problem.detail) == ("not-found", "Goal 7 not found")
    assert problem.extensions == {"goalId": 7}


def test_problem_error_rejects_an_unregistered_code():
    with pytest.raises(ValueError, match="no-such-code"):
        ProblemError(code="no-such-code", detail="detail")
