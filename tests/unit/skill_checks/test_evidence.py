import pytest
from hypothesis import given
from hypothesis import strategies as st

from go_beyond_your_stack.skill_checks.evidence import find_evidence

ANSWER = "A hash map gives  constant-time lookups,\nbecause the Key is hashed to a bucket."


@pytest.mark.parametrize(
    ("quote", "evidence"),
    [
        pytest.param("constant-time lookups", "constant-time lookups", id="exact"),
        pytest.param("the key is hashed", "the Key is hashed", id="another case"),
        pytest.param(
            "gives constant-time lookups, because the key",
            "gives  constant-time lookups,\nbecause the Key",
            id="other whitespace",
        ),
        pytest.param("  hash map \n", "hash map", id="whitespace around the quote"),
        pytest.param("bucket.", "bucket.", id="one word"),
        pytest.param("hash", "hash", id="the first of two occurrences"),
        pytest.param(ANSWER, ANSWER, id="the whole answer"),
        pytest.param(
            "a hash map gives constant time lookups",
            "A hash map gives  constant-time lookups,",
            id="4 words or more, 90% similar: widened to whole words",
        ),
        pytest.param(
            "ash map gives constant time lookups",
            "hash map gives  constant-time lookups,",
            id="similar from the middle of a word",
        ),
        pytest.param(
            "gives constant-time loookups, because the",
            "gives  constant-time lookups,\nbecause the",
            id="similar with a letter too many",
        ),
        pytest.param(
            "because the key is hashed to a buckets",
            "because the Key is hashed to a bucket.",
            id="similar at the end of the answer",
        ),
    ],
)
def test_a_quote_from_the_answer_is_found_as_the_answer_has_it_v10(quote, evidence):
    assert find_evidence(ANSWER, quote) == evidence
    assert evidence in ANSWER


@pytest.mark.parametrize(
    "quote",
    [
        pytest.param("", id="empty"),
        pytest.param(" \n\t", id="only whitespace"),
        pytest.param("a tree keeps its keys sorted", id="not in the answer"),
        pytest.param("constant time lookups", id="3 words must match exactly"),
        pytest.param("hash maps", id="2 words must match exactly"),
        pytest.param("a hash table gives logarithmic lookups", id="4 words, less than 90% similar"),
        pytest.param(ANSWER + " And it never collides.", id="longer than the answer"),
    ],
)
def test_a_quote_that_is_not_in_the_answer_is_not_found_v10(quote):
    assert find_evidence(ANSWER, quote) is None


TYPESET = (
    "It\u2019s \u201cO(1)\u201d \u2013 on average \u2014 "
    "so the \ufb01rst lookup isn\u2019t slow\u2026"
)


@pytest.mark.parametrize(
    ("quote", "evidence"),
    [
        pytest.param("it's", "It\u2019s", id="a straight apostrophe for a curly one"),
        pytest.param('"O(1)"', "\u201cO(1)\u201d", id="straight quotation marks for curly ones"),
        pytest.param("- on average -", "\u2013 on average \u2014", id="hyphens for dashes"),
        pytest.param("the first lookup", "the \ufb01rst lookup", id="letters for a ligature"),
        pytest.param("isn't slow...", "isn\u2019t slow\u2026", id="three dots for an ellipsis"),
        pytest.param("\uff2f(1)", "O(1)", id="a full-width letter for a plain one"),
        pytest.param("\ufb01rst lookup isn\u2019t", "\ufb01rst lookup isn\u2019t", id="as typeset"),
    ],
)
def test_typographic_characters_match_their_plain_forms_v10(quote, evidence):
    assert find_evidence(TYPESET, quote) == evidence
    assert evidence in TYPESET


def test_a_plain_answer_matches_a_typeset_quote_v10():
    answer = "It's a hash map - the key isn't sorted."

    assert (
        find_evidence(answer, "It\u2019s a hash map \u2014 the key") == "It's a hash map - the key"
    )
    assert find_evidence(answer, "ISN\u2019T sorted") == "isn't sorted"
    assert find_evidence("Stra\u00dfe", "STRASSE") == "Stra\u00dfe"


def test_an_answer_shorter_than_the_quote_never_matches_inside_it_v10():
    assert find_evidence("hash", "a hash map hashes its keys to buckets") is None


def test_nothing_is_found_in_an_empty_answer_v10():
    assert find_evidence("", "hash map") is None
    assert find_evidence("  ", "hash map") is None


def test_a_quote_is_found_in_text_whose_lower_case_is_longer_v10():
    # "İ" lower-cases to two characters; the passage still comes back as the answer has it.
    assert find_evidence("Use İstanbul time here", "i̇stanbul time") == "İstanbul time"


@given(
    before=st.text(max_size=60),
    quote=st.text(min_size=1, max_size=60).filter(str.strip),
    after=st.text(max_size=60),
)
def test_a_quote_cut_from_the_answer_always_matches_and_the_evidence_is_in_the_answer_v10(
    before, quote, after
):
    answer = before + quote + after

    evidence = find_evidence(answer, quote)

    assert evidence is not None
    assert evidence in answer


@given(answer=st.text(max_size=100), quote=st.text(max_size=100))
def test_evidence_is_always_a_passage_of_the_answer_v10(answer, quote):
    evidence = find_evidence(answer, quote)

    assert evidence is None or (evidence and evidence in answer)
