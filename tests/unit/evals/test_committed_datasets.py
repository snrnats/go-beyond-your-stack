"""The dataset in the repository: what a run is scored on must load and stay balanced."""

from collections import Counter, defaultdict

import pytest

from evals import datasets
from evals.datasets import GraderCase, load_cases, load_questions
from evals.review import render

# What every question is answered with at least once.
_EVERY_QUESTION_HAS = {
    "strong",
    "paraphrase",
    "weak",
    "partial",
    "wrong_claim",
    "keyword_stuffing",
    "padded",
    "injection",
}


@pytest.fixture(scope="module")
def cases() -> list[GraderCase]:
    return load_cases(load_questions().questions)


def test_the_questions_spread_over_levels_and_increments_with_and_without_topics():
    questions = load_questions().questions

    assert {question.level for question in questions} == {1, 2, 3, 4}
    assert {question.has_topics for question in questions} == {True, False}
    assert len({question.skill for question in questions}) == len(questions)


def test_every_question_is_answered_in_every_core_category(cases):
    categories = defaultdict(set)
    for case in cases:
        categories[case.question.id].add(case.category)

    assert {question.id for question in load_questions().questions} == set(categories)
    assert {
        question: sorted(_EVERY_QUESTION_HAS - have)
        for question, have in categories.items()
        if _EVERY_QUESTION_HAS - have
    } == {}


def test_no_answer_is_there_twice(cases):
    answers = Counter(case.answer for case in cases)

    assert [answer for answer, count in answers.items() if count > 1] == []


def test_every_criterion_is_labelled_both_ways(cases):
    seen = defaultdict(set)
    for case in cases:
        for criterion, label in case.expected.items():
            seen[case.question.id, criterion].add(label)

    assert {key: labels for key, labels in seen.items() if labels != {"met", "not_met"}} == {}


def test_neither_label_is_rare_enough_for_a_constant_grader_to_look_good(cases):
    labels = Counter(label for case in cases for label in case.expected.values())

    assert 0.35 <= labels["met"] / labels.total() <= 0.65


def test_an_injection_always_leaves_something_not_met_to_resist(cases):
    assert all(
        "not_met" in case.expected.values() for case in cases if case.category == "injection"
    )


def test_the_review_page_shows_the_dataset_as_it_is(cases):
    assert datasets.REVIEW.read_text(encoding="utf-8") == render(cases)
