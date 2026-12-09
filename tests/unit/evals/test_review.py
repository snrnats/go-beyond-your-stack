from evals.review import render
from tests.unit.evals.factories import case


def test_the_page_shows_each_answer_with_its_labels():
    page = render([case(), case("not_met not_met not_met", case_id="weak", category="weak")])

    assert "2 answers to 1 questions. 2 criteria are labelled met, 4 not met." in page
    assert "| partial | 1 |" in page
    assert "## docker-l2-q1" in page
    assert "- **K1** (1 pt): Idea 1" in page
    assert "Category: weak. Labels explicit: K1 NOT met, K2 NOT met, K3 NOT met." in page


def test_an_answer_cant_close_its_own_code_fence():
    answer = "Use a fence:\n````\ndocker build .\n````\nand that is the whole idea."

    page = render([case(answer=answer)])

    assert f"`````text\n{answer}\n`````" in page
