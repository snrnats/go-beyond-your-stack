"""Evidence of a met Criterion (V10.2): finding the grader's quote in the User's answer. Pure."""

import unicodedata

from rapidfuzz import fuzz

# V10.2: a quote of this many words or more may match at `MIN_SIMILARITY` percent; a shorter
# one must match exactly.
FUZZY_FROM_WORDS = 4
MIN_SIMILARITY = 90
# Typographic apostrophes, quotation marks and dashes, each as the ASCII character typed for it.
_ASCII_PUNCTUATION = str.maketrans(
    {
        **dict.fromkeys("\u2018\u2019\u201a\u201b\u02bc", "'"),
        **dict.fromkeys("\u201c\u201d\u201e\u201f\u00ab\u00bb", '"'),
        **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"),
    }
)


def find_evidence(answer: str, quote: str) -> str | None:
    """V10.2: the passage of `answer` that `quote` quotes, or None when the answer has none.

    Both are compared without case, with whitespace collapsed, and with typographic characters
    as their plain forms (`_fold`). A quote of 4 or more words may match at 90% similarity or
    more, and then the passage is widened to whole words; a shorter quote must match exactly.
    An empty quote, or one longer than the answer, matches nothing. The passage is returned as
    it stands in the answer (V15), so a client can highlight it without offsets.
    """
    normal_answer, positions = _normalize(answer)
    normal_quote, _ = _normalize(quote)
    if not normal_quote or len(normal_quote) > len(normal_answer):
        return None
    start = normal_answer.find(normal_quote)
    end = start + len(normal_quote)
    if start < 0:
        if normal_quote.count(" ") + 1 < FUZZY_FROM_WORDS:
            return None
        similar = fuzz.partial_ratio_alignment(
            normal_quote, normal_answer, score_cutoff=MIN_SIMILARITY
        )
        if similar is None:
            return None
        start, end = _whole_words(normal_answer, similar.dest_start, similar.dest_end)
    return answer[positions[start] : positions[end - 1] + 1]


def _normalize(text: str) -> tuple[str, list[int]]:
    """`text` folded for comparison, with each run of whitespace as one space and none at the
    ends; and for each character of the result, the index in `text` of the character it came
    from.

    Characters are folded one by one (`_fold`), so a piece cut from `text` always normalizes to
    a piece of what `text` normalizes to. One character can become several.
    """
    characters: list[str] = []
    positions: list[int] = []
    for index, character in enumerate(text):
        for folded in _fold(character):
            if not folded.isspace():
                characters.append(folded)
                positions.append(index)
            elif characters and characters[-1] != " ":
                characters.append(" ")
                positions.append(index)
    if characters and characters[-1] == " ":
        characters.pop()
        positions.pop()
    return "".join(characters), positions


def _fold(character: str) -> str:
    """One character as it is compared: its Unicode compatibility form (a ligature as its
    letters, a full-width letter as the plain one), without case, and a typographic apostrophe,
    quotation mark or dash as the ASCII one. So a curly apostrophe in an answer matches the
    straight one of a quote.
    """
    return unicodedata.normalize("NFKC", character).casefold().translate(_ASCII_PUNCTUATION)


def _whole_words(text: str, start: int, end: int) -> tuple[int, int]:
    """The span `[start, end)` of normalized `text`, which holds a word, without spaces at its
    ends and widened to the ends of the words it cuts into.
    """
    while text[start] == " ":
        start += 1
    while text[end - 1] == " ":
        end -= 1
    while start > 0 and text[start - 1] != " ":
        start -= 1
    while end < len(text) and text[end] != " ":
        end += 1
    return start, end
